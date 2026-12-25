"""Telephony bridges for real Indian/Global phone calls (Plivo, Twilio, Exotel).

Includes pure-Python G.711 µ-law <-> PCM16 codec and linear resampling
(works on Python 3.12, 3.13, 3.14+ with zero C-extension/audioop dependencies).
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import struct
from xml.sax.saxutils import escape as xml_escape

from fastapi import APIRouter, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import Response

from .database import get_settings
from .voice_agent import GeminiLiveCallSession

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/telephony", tags=["telephony"])


# =====================================================================
# PURE-PYTHON G.711 µ-LAW <-> PCM16 & RESAMPLER
# =====================================================================

def _build_ulaw_decode_table() -> list[int]:
    table = []
    for u_byte in range(256):
        u = ~u_byte & 0xFF
        sign = u & 0x80
        exponent = (u >> 4) & 0x07
        mantissa = u & 0x0F
        sample = ((mantissa << 3) + 0x84) << exponent
        sample -= 0x84
        table.append(-sample if sign else sample)
    return table


_ULAW_DEC = _build_ulaw_decode_table()
_BIAS = 0x84
_CLIP = 32635


def _encode_ulaw_sample(sample: int) -> int:
    sign = 0x80 if sample < 0 else 0
    if sample < 0:
        sample = -sample
    if sample > _CLIP:
        sample = _CLIP
    sample += _BIAS
    exponent = 7
    mask = 0x4000
    while (sample & mask) == 0 and exponent > 0:
        exponent -= 1
        mask >>= 1
    mantissa = (sample >> (exponent + 3)) & 0x0F
    return ~(sign | (exponent << 4) | mantissa) & 0xFF


def ulaw_to_pcm16(ulaw_bytes: bytes) -> list[int]:
    return [_ULAW_DEC[b] for b in ulaw_bytes]


def pcm16_to_ulaw(samples: list[int]) -> bytes:
    return bytes(_encode_ulaw_sample(s) for s in samples)


def resample_linear(samples: list[int], src_rate: int, dst_rate: int) -> list[int]:
    if not samples or src_rate == dst_rate:
        return samples
    ratio = src_rate / dst_rate
    out_len = max(1, int(len(samples) / ratio))
    max_idx = len(samples) - 1
    out: list[int] = []
    for i in range(out_len):
        pos = i * ratio
        idx = int(pos)
        frac = pos - idx
        s0 = samples[idx]
        s1 = samples[idx + 1] if idx < max_idx else s0
        out.append(int(s0 + (s1 - s0) * frac))
    return out


def ulaw8k_to_pcm16k_bytes(ulaw_bytes: bytes) -> bytes:
    s8 = ulaw_to_pcm16(ulaw_bytes)
    s16 = resample_linear(s8, 8000, 16000)
    return struct.pack(f"<{len(s16)}h", *s16)


def pcm24k_bytes_to_ulaw8k(pcm_bytes: bytes) -> bytes:
    count = len(pcm_bytes) // 2
    if count == 0:
        return b""
    s24 = list(struct.unpack(f"<{count}h", pcm_bytes[: count * 2]))
    s8 = resample_linear(s24, 24000, 8000)
    return pcm16_to_ulaw(s8)


def _ws_base_url(request: Request) -> str:
    cfg = get_settings().get("public_base_url", "").strip().rstrip("/")
    if cfg:
        return cfg.replace("https://", "wss://").replace("http://", "ws://")
    scheme = "wss" if request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https" else "ws"
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc
    return f"{scheme}://{host}"


# =====================================================================
# TWILIO VOICE WEBHOOK + BIDIRECTIONAL MEDIA STREAM
# =====================================================================

@router.api_route("/twilio/voice", methods=["GET", "POST"])
async def twilio_voice_webhook(request: Request) -> Response:
    ws_url = f"{_ws_base_url(request)}/api/telephony/twilio/ws"
    twiml = f"""<?xml version="1.0" encoding="UTF-8"?>
<Response>
  <Connect>
    <Stream url="{xml_escape(ws_url)}" />
  </Connect>
</Response>"""
    return Response(content=twiml, media_type="application/xml")


@router.websocket("/twilio/ws")
async def twilio_media_ws(ws: WebSocket) -> None:
    await ws.accept()
    input_q: asyncio.Queue[dict | None] = asyncio.Queue()
    stream_sid = ""
    caller_ref = ""
    stream_ready = asyncio.Event()

    async def send_audio(pcm24k: bytes) -> None:
        if not stream_sid:
            try:
                await asyncio.wait_for(stream_ready.wait(), timeout=2.0)
            except asyncio.TimeoutError:
                return
        if not stream_sid:
            return
        ulaw = pcm24k_bytes_to_ulaw8k(pcm24k)
        payload = base64.b64encode(ulaw).decode("ascii")
        await ws.send_json({"event": "media", "streamSid": stream_sid, "media": {"payload": payload}})

    async def send_event(evt: dict) -> None:
        if evt.get("type") == "interrupted" and stream_sid:
            try:
                await ws.send_json({"event": "clear", "streamSid": stream_sid})
            except Exception:
                pass

    session = GeminiLiveCallSession(
        channel="twilio_phone",
        caller_ref=caller_ref,
        send_audio=send_audio,
        send_event=send_event,
    )
    agent_task = asyncio.create_task(session.run(input_q))

    try:
        while True:
            raw = await ws.receive_text()
            msg = json.loads(raw)
            ev = msg.get("event")
            if ev == "start":
                start = msg.get("start", {})
                stream_sid = start.get("streamSid", "")
                custom = start.get("customParameters", {}) or {}
                session.caller_ref = custom.get("from", start.get("callSid", ""))
                stream_ready.set()
            elif ev == "media":
                b64 = msg.get("media", {}).get("payload", "")
                if b64:
                    ulaw = base64.b64decode(b64)
                    pcm16k = ulaw8k_to_pcm16k_bytes(ulaw)
                    await input_q.put({"kind": "audio", "data": pcm16k})
            elif ev == "stop":
                break
    except WebSocketDisconnect:
        pass
    except Exception as exc:
        logger.warning("Twilio WS error: %s", exc)
    finally:
        stream_ready.set()
        await input_q.put(None)
        agent_task.cancel()


# =====================================================================
# PLIVO ANSWER XML + BIDIRECTIONAL AUDIO STREAM (Recommended for India)
# =====================================================================

@router.api_route("/plivo/answer", methods=["GET", "POST"])
async def plivo_answer_webhook(request: Request) -> Response:
    ws_url = f"{_ws_base_url(request)}/api/telephony/plivo/ws"
    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<Response>
  <Stream bidirectional="true" keepCallAlive="true" contentType="audio/x-mulaw;rate=8000">{xml_escape(ws_url)}</Stream>
</Response>"""
    return Response(content=xml, media_type="application/xml")


@router.websocket("/plivo/ws")
async def plivo_media_ws(ws: WebSocket) -> None:
    await ws.accept()
    input_q: asyncio.Queue[dict | None] = asyncio.Queue()

    async def send_audio(pcm24k: bytes) -> None:
        ulaw = pcm24k_bytes_to_ulaw8k(pcm24k)
        await ws.send_json(
            {
                "event": "playAudio",
                "media": {
                    "contentType": "audio/x-mulaw",
                    "sampleRate": 8000,
                    "payload": base64.b64encode(ulaw).decode("ascii"),
                },
            }
        )

    async def send_event(evt: dict) -> None:
        if evt.get("type") == "interrupted":
            try:
                await ws.send_json({"event": "clearAudio"})
            except Exception:
                pass

    session = GeminiLiveCallSession(channel="plivo_phone", send_audio=send_audio, send_event=send_event)
    agent_task = asyncio.create_task(session.run(input_q))

    try:
        while True:
            raw = await ws.receive_text()
            msg = json.loads(raw)
            ev = msg.get("event")
            if ev == "start":
                start = msg.get("start", {})
                session.caller_ref = str(start.get("callId") or start.get("streamId") or "")
            elif ev == "media":
                b64 = msg.get("media", {}).get("payload", "")
                if b64:
                    ulaw = base64.b64decode(b64)
                    pcm16k = ulaw8k_to_pcm16k_bytes(ulaw)
                    await input_q.put({"kind": "audio", "data": pcm16k})
            elif ev == "stop":
                break
    except WebSocketDisconnect:
        pass
    except Exception as exc:
        logger.warning("Plivo WS error: %s", exc)
    finally:
        await input_q.put(None)
        agent_task.cancel()


# =====================================================================
# EXOTEL AGENTSTREAM WEBSOCKET BRIDGE (India Virtual Numbers)
# Supports default 8kHz or ?sample-rate=16000 (recommended for HD voice!)
# Enforces Exotel's exact 320-byte PCM chunk alignment & clean buffering.
# =====================================================================

@router.websocket("/exotel/ws")
async def exotel_media_ws(ws: WebSocket) -> None:
    await ws.accept()
    input_q: asyncio.Queue[dict | None] = asyncio.Queue()
    stream_sid = ""
    stream_ready = asyncio.Event()
    # Read optional ?sample-rate=16000 or ?sample_rate=16000 (default 8000 Hz)
    raw_rate = ws.query_params.get("sample-rate") or ws.query_params.get("sample_rate") or "8000"
    try:
        exo_rate = int(raw_rate)
        if exo_rate not in (8000, 16000, 24000):
            exo_rate = 8000
    except ValueError:
        exo_rate = 8000

    # Exotel requires outgoing chunks to be exact multiples of 320 bytes (>= 3200 bytes preferred)
    min_chunk_bytes = 3200 if exo_rate == 8000 else (6400 if exo_rate == 16000 else 9600)
    out_buf = bytearray()

    async def flush_out(force_pad: bool = False) -> None:
        if not stream_sid or not out_buf:
            return
        if force_pad:
            rem = len(out_buf) % 320
            if rem != 0:
                out_buf.extend(b"\x00" * (320 - rem))
            chunk = bytes(out_buf)
            out_buf.clear()
        else:
            usable = (len(out_buf) // 320) * 320
            if usable < min_chunk_bytes:
                return
            chunk = bytes(out_buf[:usable])
            del out_buf[:usable]
        await ws.send_json(
            {
                "event": "media",
                "stream_sid": stream_sid,
                "media": {"payload": base64.b64encode(chunk).decode("ascii")},
            }
        )

    async def send_audio(pcm24k: bytes) -> None:
        if not stream_sid:
            try:
                await asyncio.wait_for(stream_ready.wait(), timeout=2.0)
            except asyncio.TimeoutError:
                return
        if not stream_sid:
            return
        count = len(pcm24k) // 2
        if count == 0:
            return
        if exo_rate == 24000:
            out_bytes = pcm24k[: count * 2]
        else:
            s24 = list(struct.unpack(f"<{count}h", pcm24k[: count * 2]))
            s_out = resample_linear(s24, 24000, exo_rate)
            out_bytes = struct.pack(f"<{len(s_out)}h", *s_out)
        out_buf.extend(out_bytes)
        if len(out_buf) >= min_chunk_bytes:
            await flush_out(force_pad=False)

    async def send_event(evt: dict) -> None:
        etype = evt.get("type")
        if etype == "turn_complete":
            await flush_out(force_pad=True)
        elif etype == "interrupted" and stream_sid:
            out_buf.clear()
            try:
                await ws.send_json({"event": "clear", "stream_sid": stream_sid})
            except Exception:
                pass

    session = GeminiLiveCallSession(channel="exotel_phone", send_audio=send_audio, send_event=send_event)
    agent_task = asyncio.create_task(session.run(input_q))

    try:
        while True:
            raw = await ws.receive_text()
            msg = json.loads(raw)
            ev = msg.get("event")
            if ev == "start":
                start = msg.get("start", {}) or {}
                stream_sid = str(start.get("stream_sid") or msg.get("stream_sid") or "")
                session.caller_ref = str(start.get("from") or start.get("call_sid") or "")
                stream_ready.set()
            elif ev == "media":
                b64 = msg.get("media", {}).get("payload", "")
                if b64:
                    raw_pcm = base64.b64decode(b64)
                    cnt = len(raw_pcm) // 2
                    if cnt > 0:
                        if exo_rate == 16000:
                            await input_q.put({"kind": "audio", "data": raw_pcm[: cnt * 2]})
                        else:
                            s_in = list(struct.unpack(f"<{cnt}h", raw_pcm[: cnt * 2]))
                            s16 = resample_linear(s_in, exo_rate, 16000)
                            await input_q.put({"kind": "audio", "data": struct.pack(f"<{len(s16)}h", *s16)})
            elif ev == "stop":
                break
    except WebSocketDisconnect:
        pass
    except Exception as exc:
        logger.warning("Exotel WS error: %s", exc)
    finally:
        stream_ready.set()
        await input_q.put(None)
        agent_task.cancel()
