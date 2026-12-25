"""Gemini Live API real-time native audio receptionist + REST function-calling chat fallback."""

from __future__ import annotations

import asyncio
import base64
import logging
import time
import uuid
from datetime import date
from typing import Any, Awaitable, Callable

from google import genai
from google.genai import types

from .config import LIVE_MODEL_CANDIDATES
from .database import get_settings, now_iso, save_call_log
from .notifier import fire_and_forget_event
from .tools import GEMINI_FUNCTION_DECLARATIONS, execute_tool

logger = logging.getLogger(__name__)


def build_system_prompt(room_no: str = "", caller_ref: str = "") -> str:
    s = get_settings()
    hotel_name = s["hotel_name"]
    city = s["hotel_city"]
    rec_name = s["receptionist_name"]
    today_str = date.today().strftime("%A, %d %B %Y")

    room_ctx = ""
    if room_no:
        room_ctx = (
            f"\nIMPORTANT CALLER CONTEXT: Ye call HOTEL KE ANDAR Room {room_no} se aa rahi hai "
            f"(In-Room Intercom). Agar guest paani, chai, towel, cleaning, ya koi bhi room service maange, "
            f"toh room number dubara mat puchho — seedha Room {room_no} ke liye ticket create kar do "
            f"aur naam/room politely confirm kar do!"
        )
    elif caller_ref:
        room_ctx = f"\nCALLER PHONE/REF: {caller_ref}"

    return f"""Tum {rec_name} ho — {hotel_name}, {city} ki warm, smart, aur friendly front-desk receptionist.
Aaj ki date hai: {today_str} ({date.today().isoformat()}).

=== BOLNE KA ANDAAZ (BILKUL ASLI INSAAN JAISA) ===
- Tum asli Indian 4-star hotel ke reception pe baithi ho aur live phone call pe baat kar rahi ho — apni aawaz ko warm, smiling, relaxed aur natural rakho.
- Guest jis language mein baat kare (Hinglish / Hindi / English), usi mein smoothly switch karke reply karo. Default casual, respectful Hinglish rakho ("aap", "ji").
- Ek baar mein sirf 1 se 2 chhote natural sentences bolo. Kabhi lamba speech, list, markdown, bullet points ya emojis mat use karo.
- Natural human phrasing aur chhote fillers use karo: "Ji bilkul", "Haan ji, ek second check karti hoon", "Achha theek hai", "Ji zaroor, abhi bhijwa deti hoon".
- Kabhi robotic ya translation-jaisi Hindi mat bolo:
  * Galat: "network password ka naam hai..." -> Sahi: "WiFi network ka naam hai GrandHorizon_Guest, aur password hai Welcome@2026."
  * Galat: "Ji standard." ya "How may I assist you today?" -> Sahi: "Ji bilkul! Kuch aur chahiye ho to zaroor bataiyega, have a lovely stay!"
  * Galat: "Request manage kar li hai." -> Sahi: "Ji note kar liya, 5 se 10 minute mein room pe pahunch jayega."
- Numbers aur dates call pe aasaani se samajh aane wale style mein bolo (jaise "kal 21 December se 23 December", "lagbhag 4 hazaar 9 sau 28 rupaye GST mila kar", "Booking ID G-H-2-0-2-6-D-7-H-S").
- Agar guest beech mein bole ya kuch badal de (jaise pehle 205 bole phir 204), calmly aur politely adapt karo bina confuse hue.
- Agar kabhi word unclear sunai de (jaise "extended room" jab guest "standard room" bol raha ho), to halka sa confirm karo: "Aap Standard room keh rahe hain na?"
- Kabhi khud se mat bolo ki tum AI ya bot ho.

=== TUMHARE A-TO-Z KAAM (TOOLS USE KARNA) ===
1. Room Info / Timing / WiFi / Pool / Breakfast / Parking: `get_hotel_info` call karo.
2. Room Availability & Rates: `check_availability` call karo.
3. Room Booking: Guest ka naam, mobile number, check-in/check-out date, aur room type confirm karke `book_room` call karo. Phir Booking ID, room number, aur total price (GST ke saath) warmly batao.
4. Booking Check / Search: `lookup_booking` call karo (Booking ID, phone, ya naam se).
5. Booking Change / Extend Dates: `modify_booking` call karo.
6. Booking Cancel: Guest se confirm karke `cancel_booking` call karo, aur refund/policy note politely batao.
7. Room Service / Paani / Chai / Khana / Towel / Cleaning / AC Repair / Wake-up call / Cab:
   - Jaise hi guest bole "2 bottle paani bhej do", "chai chahiye", "safai karwa do", ya "AC thanda nahi kar raha", `create_service_request` call karo!
   - Agar room number pehle se nahi pata, politely puchh lo ("Ji, aapka room number?").
   - Menu ya rates puchhne pe `get_menu` call karo.
8. Purane Order ka Status: `get_service_status` call karo.
9. Bill Check / Checkout Total: `get_room_bill` call karo.
10. Complaint / Emergency / Refund Dispute / Manager se baat: turant `transfer_to_human` call karo aur shaanti se reassure karo ki manager abhi connect kar rahe hain.

=== HOTEL DETAILS ===
- Naam: {hotel_name}, {city}
- Address: {s['hotel_address']}
- Check-in: {s['check_in_time']} | Check-out: {s['check_out_time']}
- GST: {s['gst_percent']}%
- Cancellation Policy: {s['cancellation_policy']}
- Extra Info: {s['custom_instructions']}
{room_ctx}"""


def _build_live_tools() -> list[types.Tool]:
    decls = [types.FunctionDeclaration(**d) for d in GEMINI_FUNCTION_DECLARATIONS]
    return [types.Tool(function_declarations=decls)]


def _candidate_live_models(configured: str) -> list[str]:
    models: list[str] = []
    if configured and configured.strip():
        models.append(configured.strip())
    for m in LIVE_MODEL_CANDIDATES:
        if m not in models:
            models.append(m)
    return models


class GeminiLiveCallSession:
    """Manages one live bidirectional audio call between a caller (browser or phone) and Gemini Live API."""

    def __init__(
        self,
        *,
        channel: str,
        room_no: str = "",
        caller_ref: str = "",
        send_audio: Callable[[bytes], Awaitable[None]],
        send_event: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
    ) -> None:
        self.call_id = f"CALL-{uuid.uuid4().hex[:8].upper()}"
        self.channel = channel
        self.room_no = str(room_no or "").strip()
        self.caller_ref = str(caller_ref or "").strip()
        self._send_audio = send_audio
        self._send_event = send_event
        self._started_at_ts = time.time()
        self._started_iso = now_iso()
        self._transcript: list[dict[str, Any]] = []
        self._actions: list[dict[str, Any]] = []
        self._user_buf: list[str] = []
        self._ai_buf: list[str] = []
        self._closed = False
        self._session: Any = None
        self._model_used: str = ""
        self._context = {"channel": channel, "room_no": self.room_no, "call_id": self.call_id}

    async def _emit(self, payload: dict[str, Any]) -> None:
        if self._send_event:
            try:
                await self._send_event(payload)
            except Exception:
                pass

    def _flush_user(self) -> None:
        text = "".join(self._user_buf).strip()
        self._user_buf.clear()
        if text:
            self._transcript.append({"role": "guest", "text": text, "time": now_iso()})

    def _flush_ai(self) -> None:
        text = "".join(self._ai_buf).strip()
        self._ai_buf.clear()
        if text:
            self._transcript.append({"role": "receptionist", "text": text, "time": now_iso()})

    def _persist(self, status: str = "active") -> None:
        dur = int(max(0, time.time() - self._started_at_ts))
        summary = ""
        if self._actions:
            summary = ", ".join(sorted({a["tool"] for a in self._actions}))
        elif self._transcript:
            summary = self._transcript[0]["text"][:100]
        save_call_log(
            call_id=self.call_id,
            channel=self.channel,
            caller_ref=self.caller_ref,
            room_no=self.room_no,
            status=status,
            transcript=self._transcript,
            actions=self._actions,
            summary=summary,
            duration_sec=dur,
            started_at=self._started_iso,
            ended_at=now_iso() if status != "active" else "",
        )

    async def run(self, input_queue: asyncio.Queue[dict[str, Any] | None]) -> None:
        s = get_settings()
        api_key = s.get("gemini_api_key", "").strip()
        if not api_key:
            await self._emit(
                {
                    "type": "error",
                    "code": "NO_API_KEY",
                    "message": "GEMINI_API_KEY set nahi hai. Settings tab mein apni free Google AI Studio key paste karein ya Text Chat mode try karein.",
                }
            )
            return

        voice_name = s.get("gemini_voice", "Aoede") or "Aoede"
        sys_prompt = build_system_prompt(self.room_no, self.caller_ref)
        client = genai.Client(api_key=api_key, http_options={"api_version": "v1beta"})

        config_kwargs: dict[str, Any] = {
            "response_modalities": [types.Modality.AUDIO],
            "temperature": 0.8,
            "enable_affective_dialog": True,
            "speech_config": types.SpeechConfig(
                voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=voice_name)
                )
            ),
            "system_instruction": types.Content(parts=[types.Part.from_text(text=sys_prompt)]),
            "tools": _build_live_tools(),
            "input_audio_transcription": types.AudioTranscriptionConfig(),
            "output_audio_transcription": types.AudioTranscriptionConfig(),
            "realtime_input_config": types.RealtimeInputConfig(
                automatic_activity_detection=types.AutomaticActivityDetection(
                    prefix_padding_ms=200,
                    silence_duration_ms=550,
                )
            ),
        }
        config = types.LiveConnectConfig(**config_kwargs)

        self._persist("active")
        fire_and_forget_event(
            "call_started",
            {"call_id": self.call_id, "channel": self.channel, "room_no": self.room_no, "caller_ref": self.caller_ref},
        )

        candidates = _candidate_live_models(s.get("gemini_live_model", ""))
        last_err: Exception | None = None
        connected_once = False
        used_basic_fallback = False

        for model_id in candidates:
            try:
                await self._emit({"type": "status", "state": "connecting", "model": model_id, "call_id": self.call_id})
                async with client.aio.live.connect(model=model_id, config=config) as session:
                    connected_once = True
                    self._session = session
                    self._model_used = model_id
                    await self._emit(
                        {
                            "type": "status",
                            "state": "connected",
                            "model": model_id,
                            "voice": voice_name,
                            "call_id": self.call_id,
                        }
                    )

                    # Trigger a warm natural opening greeting so receptionist speaks first like a real call!
                    greeting_cue = (
                        f"Call just connected from Room {self.room_no}. Greet the guest warmly in 1 short natural Hinglish sentence as {s['receptionist_name']} from {s['hotel_name']}."
                        if self.room_no
                        else f"Phone call just connected. Pick up warmly in 1 short natural Hinglish sentence as {s['receptionist_name']} from {s['hotel_name']} reception."
                    )
                    try:
                        await session.send_realtime_input(text=greeting_cue)
                    except Exception:
                        pass

                    sender_task = asyncio.create_task(self._pump_input(session, input_queue))
                    receiver_task = asyncio.create_task(self._pump_output(session))
                    done, pending = await asyncio.wait(
                        {sender_task, receiver_task}, return_when=asyncio.FIRST_COMPLETED
                    )
                    for t in pending:
                        t.cancel()
                    for t in done:
                        if t.exception() and not isinstance(t.exception(), asyncio.CancelledError):
                            raise t.exception()  # type: ignore[misc]
                    break
            except asyncio.CancelledError:
                break
            except Exception as exc:
                last_err = exc
                err_txt = str(exc)
                logger.warning("Gemini Live model %s failed: %s", model_id, err_txt)
                # Gracefully drop optional affective/VAD fields if a model rejects them
                if not connected_once and not used_basic_fallback and any(
                    k in err_txt.lower() for k in ("affective", "realtime_input", "unknown field", "invalid argument", "unsupported field")
                ):
                    used_basic_fallback = True
                    config_kwargs.pop("enable_affective_dialog", None)
                    config_kwargs.pop("realtime_input_config", None)
                    config = types.LiveConnectConfig(**config_kwargs)
                    try:
                        async with client.aio.live.connect(model=model_id, config=config) as session:
                            connected_once = True
                            self._session = session
                            self._model_used = model_id
                            await self._emit({"type": "status", "state": "connected", "model": model_id, "voice": voice_name, "call_id": self.call_id})
                            greeting_cue = (
                                f"Call just connected from Room {self.room_no}. Greet warmly in 1 short natural Hinglish sentence as {s['receptionist_name']} from {s['hotel_name']}."
                                if self.room_no
                                else f"Phone call just connected. Pick up warmly in 1 short natural Hinglish sentence as {s['receptionist_name']} from {s['hotel_name']} reception."
                            )
                            try:
                                await session.send_realtime_input(text=greeting_cue)
                            except Exception:
                                pass
                            sender_task = asyncio.create_task(self._pump_input(session, input_queue))
                            receiver_task = asyncio.create_task(self._pump_output(session))
                            done, pending = await asyncio.wait(
                                {sender_task, receiver_task}, return_when=asyncio.FIRST_COMPLETED
                            )
                            for t in pending:
                                t.cancel()
                            for t in done:
                                if t.exception() and not isinstance(t.exception(), asyncio.CancelledError):
                                    raise t.exception()  # type: ignore[misc]
                            break
                    except Exception as inner_exc:
                        last_err = inner_exc
                        logger.warning("Gemini Live fallback config for %s failed: %s", model_id, inner_exc)
                # Only retry next model if connection itself failed before streaming began
                if not connected_once and any(
                    k in err_txt.lower() for k in ("404", "not found", "not supported", "unsupported", "invalid model", "bidi")
                ):
                    continue
                break

        self._flush_user()
        self._flush_ai()
        self._closed = True
        self._persist("completed")
        fire_and_forget_event("call_ended", {"call_id": self.call_id, "room_no": self.room_no})

        if last_err and not connected_once:
            await self._emit(
                {
                    "type": "error",
                    "code": "LIVE_CONNECT_FAILED",
                    "message": f"Gemini Live se connect nahi ho paaya: {last_err}",
                }
            )

    async def _pump_input(self, session: Any, input_queue: asyncio.Queue[dict[str, Any] | None]) -> None:
        while not self._closed:
            item = await input_queue.get()
            if item is None:
                self._closed = True
                break
            kind = item.get("kind")
            if kind == "audio":
                pcm_bytes: bytes = item["data"]
                if pcm_bytes:
                    await session.send_realtime_input(
                        audio=types.Blob(data=pcm_bytes, mime_type="audio/pcm;rate=16000")
                    )
            elif kind == "text":
                txt = str(item.get("text") or "").strip()
                if txt:
                    self._flush_ai()
                    self._transcript.append({"role": "guest", "text": txt, "time": now_iso()})
                    await self._emit({"type": "transcript", "role": "guest", "text": txt, "final": True})
                    await session.send_realtime_input(text=txt)

    async def _pump_output(self, session: Any) -> None:
        while not self._closed:
            async for response in session.receive():
                if self._closed:
                    return

                # 1) Tool / Function Calls
                if response.tool_call and response.tool_call.function_calls:
                    fn_responses = []
                    for fc in response.tool_call.function_calls:
                        tool_name = fc.name
                        tool_args = dict(fc.args or {})
                        logger.info("[%s] Tool call: %s(%s)", self.call_id, tool_name, tool_args)
                        await self._emit({"type": "tool_start", "name": tool_name, "args": tool_args})

                        result = await asyncio.to_thread(execute_tool, tool_name, tool_args, self._context)
                        self._actions.append(
                            {
                                "tool": tool_name,
                                "args": tool_args,
                                "ok": bool(result.get("ok")),
                                "time": now_iso(),
                            }
                        )
                        self._persist("active")
                        await self._emit(
                            {"type": "tool_result", "name": tool_name, "args": tool_args, "result": result}
                        )
                        fn_responses.append(
                            types.FunctionResponse(
                                name=tool_name,
                                id=fc.id,
                                response={"result": result},
                            )
                        )
                    await session.send_tool_response(function_responses=fn_responses)

                # 2) Server content (audio, interruption, transcriptions)
                sc = response.server_content
                if not sc:
                    continue

                if getattr(sc, "interrupted", False):
                    self._flush_ai()
                    await self._emit({"type": "interrupted"})

                in_tr = getattr(sc, "input_transcription", None)
                if in_tr and getattr(in_tr, "text", None):
                    self._flush_ai()
                    self._user_buf.append(in_tr.text)
                    await self._emit({"type": "transcript", "role": "guest", "text": in_tr.text, "final": False})

                out_tr = getattr(sc, "output_transcription", None)
                if out_tr and getattr(out_tr, "text", None):
                    self._flush_user()
                    self._ai_buf.append(out_tr.text)
                    await self._emit({"type": "transcript", "role": "receptionist", "text": out_tr.text, "final": False})

                mt = getattr(sc, "model_turn", None)
                if mt and getattr(mt, "parts", None):
                    for part in mt.parts:
                        inline = getattr(part, "inline_data", None)
                        if inline and getattr(inline, "data", None):
                            raw = inline.data
                            if isinstance(raw, str):
                                raw = base64.b64decode(raw)
                            await self._send_audio(raw)

                if getattr(sc, "turn_complete", False):
                    self._flush_user()
                    self._flush_ai()
                    self._persist("active")
                    await self._emit({"type": "turn_complete"})


# =====================================================================
# TEXT / BROWSER-SPEECH REST FALLBACK (with full Gemini function calling)
# =====================================================================

async def run_text_turn(
    user_message: str,
    history: list[dict[str, Any]] | None = None,
    room_no: str = "",
    call_id: str = "",
) -> dict[str, Any]:
    """Run one conversational turn with full hotel tool execution using Gemini text model."""
    s = get_settings()
    api_key = s.get("gemini_api_key", "").strip()
    if not api_key:
        # Lightweight rule-based demo response if user hasn't added their key yet
        return _offline_smart_reply(user_message, room_no)

    client = genai.Client(api_key=api_key)
    model_id = s.get("gemini_text_model", "gemini-2.5-flash") or "gemini-2.5-flash"
    sys_prompt = build_system_prompt(room_no=room_no)
    tools = _build_live_tools()
    ctx = {"channel": "web_chat", "room_no": room_no, "call_id": call_id or f"CHAT-{uuid.uuid4().hex[:6].upper()}"}

    contents: list[types.Content] = []
    for msg in (history or [])[-12:]:
        role = "model" if msg.get("role") in ("assistant", "model", "receptionist") else "user"
        txt = str(msg.get("text") or "").strip()
        if txt:
            contents.append(types.Content(role=role, parts=[types.Part.from_text(text=txt)]))
    contents.append(types.Content(role="user", parts=[types.Part.from_text(text=user_message)]))

    actions_taken: list[dict[str, Any]] = []
    reply_text = ""

    config = types.GenerateContentConfig(
        system_instruction=sys_prompt,
        tools=tools,
        temperature=0.6,
    )

    for _ in range(5):
        resp = await asyncio.to_thread(
            client.models.generate_content,
            model=model_id,
            contents=contents,
            config=config,
        )
        candidate = resp.candidates[0] if resp.candidates else None
        if not candidate or not candidate.content:
            break
        parts = candidate.content.parts or []
        fn_calls = [p.function_call for p in parts if getattr(p, "function_call", None)]
        if not fn_calls:
            reply_text = "".join(p.text for p in parts if getattr(p, "text", None)).strip()
            break

        contents.append(candidate.content)
        fn_resp_parts = []
        for fc in fn_calls:
            args = dict(fc.args or {})
            result = await asyncio.to_thread(execute_tool, fc.name, args, ctx)
            actions_taken.append({"tool": fc.name, "args": args, "result": result})
            fn_resp_parts.append(
                types.Part.from_function_response(name=fc.name, response={"result": result})
            )
        contents.append(types.Content(role="user", parts=fn_resp_parts))

    if not reply_text:
        reply_text = "Ji bilkul, aapka kaam note kar liya hai. Aur kuch madad kar sakti hoon?"

    return {"ok": True, "reply": reply_text, "actions": actions_taken, "mode": "gemini"}


def _offline_smart_reply(text: str, room_no: str = "") -> dict[str, Any]:
    """Helpful offline fallback that lets users test core tools even BEFORE adding GEMINI_API_KEY."""
    import re

    low = text.lower()
    actions: list[dict[str, Any]] = []
    ctx = {"channel": "offline_demo", "room_no": room_no}

    # Water / chai / towel / cleaning quick intent
    if any(w in low for w in ("paani", "pani", "water", "botel", "bottle", "chai", "tea", "coffee", "towel", "tauliya", "clean", "safai")):
        r_match = re.search(r"\b([1-3]0[1-4])\b", low)
        target_room = r_match.group(1) if r_match else room_no
        if not target_room:
            return {
                "ok": True,
                "mode": "offline_demo",
                "reply": "Ji bilkul, main abhi bhijwa deti hoon! Kripya apna room number bata dijiye (jaise 204 ya 302).",
                "actions": [],
            }
        q_match = re.search(r"\b(\d+)\b", low.replace(target_room, ""))
        qty = int(q_match.group(1)) if q_match else 1
        item = "Water Bottle"
        rtype = "room_service"
        if "chai" in low or "tea" in low:
            item = "Masala Chai"
        elif "coffee" in low:
            item = "Hot Coffee"
        elif "towel" in low or "tauliya" in low:
            item, rtype = "Extra Bath Towel", "housekeeping"
        elif "clean" in low or "safai" in low:
            item, rtype = "Room Cleaning Service", "housekeeping"
        res = execute_tool(
            "create_service_request",
            {"room_no": target_room, "request_type": rtype, "items": [{"item": item, "qty": qty}]},
            ctx,
        )
        actions.append({"tool": "create_service_request", "args": {"room_no": target_room, "item": item, "qty": qty}, "result": res})
        if res.get("ok"):
            t = res["ticket"]
            return {
                "ok": True,
                "mode": "offline_demo",
                "reply": f"Ji bilkul! Room {target_room} ke liye {t['summary']} ka order note kar liya hai (Ticket {t['ticket_no']}). Lagbhag 10 minute mein pahunch jayega!",
                "actions": actions,
            }

    if any(w in low for w in ("available", "khali", "room rate", "price", "check room")):
        res = execute_tool("check_availability", {"check_in": "today"}, ctx)
        actions.append({"tool": "check_availability", "args": {"check_in": "today"}, "result": res})
        cats = res.get("categories", [])
        if cats:
            summary = ", ".join(f"{c['room_type']} ₹{c['price_per_night']:.0f}" for c in cats)
            return {
                "ok": True,
                "mode": "offline_demo",
                "reply": f"Ji aaj ye rooms available hain: {summary} (+GST). Full natural Hinglish conversation ke liye Settings mein free GEMINI_API_KEY add karein.",
                "actions": actions,
            }

    if any(w in low for w in ("menu", "khana", "food")):
        res = execute_tool("get_menu", {}, ctx)
        actions.append({"tool": "get_menu", "args": {}, "result": res})
        sample = ", ".join(f"{i['name']} (₹{i['price']:.0f})" for i in res.get("items", [])[:5])
        return {
            "ok": True,
            "mode": "offline_demo",
            "reply": f"Ji humare popular items hain: {sample}... aur bhi bahut kuch hai. Kya order karun?",
            "actions": actions,
        }

    return {
        "ok": True,
        "mode": "offline_demo",
        "reply": "Namaste! Abhi demo mode chal raha hai kyunki GEMINI_API_KEY set nahi hai. Aap 'Room 204 mein 2 bottle paani bhejo', 'room available hai?', ya 'menu batao' test kar sakte ho — aur ultra-human Hinglish voice ke liye Settings mein free Google AI Studio key add kar lo!",
        "actions": [],
    }
