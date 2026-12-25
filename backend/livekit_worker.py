"""LiveKit Cloud + Telephony (+1 US Number or Indian SIP Trunk) Worker for Aarohi AI Receptionist.

Connects incoming LiveKit Phone / SIP calls directly to Google Gemini Live API
and executes ALL A-to-Z hotel tools against the shared SQLite database!

Run with:
    python -m backend.livekit_worker start
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
import uuid
from typing import Any

from dotenv import load_dotenv

from .config import ENV_PATH
from .database import get_settings, init_db, now_iso, save_call_log
from .tools import execute_tool
from .voice_agent import build_system_prompt

load_dotenv(ENV_PATH, override=False)
# Disable background OpenTelemetry span/log uploads so they don't compete with real-time audio bandwidth
os.environ.setdefault("OTEL_SDK_DISABLED", "true")
init_db()

logger = logging.getLogger("aarohi-livekit")
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")

# Import LiveKit SDK cleanly with a helpful error if not installed yet
try:
    from livekit import rtc
    from livekit.agents import (
        Agent,
        AgentServer,
        AgentSession,
        JobContext,
        JobExecutorType,
        JobProcess,
        cli,
        function_tool,
    )
    from livekit.plugins import google
except ImportError as exc:
    raise SystemExit(
        "LiveKit packages installed nahi hain. Ye command chalao:\n"
        "  pip install \"livekit-agents[google]\"\n"
        f"Details: {exc}"
    ) from exc


def _prewarm_soxr(_proc: JobProcess | None = None) -> None:
    """Single-threaded pre-warm for livekit_ffi's soxr FFT cache on Windows.

    Prevents the known `Assertion failed: LSX_FFT_BR == NULL` (fft4g_cache.h)
    race condition when multiple audio resamplers initialize concurrently.
    """
    try:
        for in_rate, out_rate in (
            (48000, 24000),
            (24000, 48000),
            (48000, 16000),
            (16000, 48000),
            (24000, 16000),
            (16000, 24000),
            (48000, 8000),
            (8000, 48000),
        ):
            r = rtc.AudioResampler(
                input_rate=in_rate,
                output_rate=out_rate,
                num_channels=1,
                quality=rtc.AudioResamplerQuality.MEDIUM,
            )
            samples_per_ch = max(160, in_rate // 50)
            frame = rtc.AudioFrame(
                data=b"\x00\x00" * samples_per_ch,
                sample_rate=in_rate,
                num_channels=1,
                samples_per_channel=samples_per_ch,
            )
            r.push(frame)
            r.flush()
    except Exception as exc:
        logger.warning("soxr pre-warm skipped: %s", exc)


def _sync_env_from_settings() -> dict[str, str]:
    """Load LiveKit + Gemini credentials from Dashboard DB settings or .env."""
    s = get_settings()
    if s.get("gemini_api_key") and not os.getenv("GOOGLE_API_KEY"):
        os.environ["GOOGLE_API_KEY"] = s["gemini_api_key"]
    if s.get("livekit_url") and not os.getenv("LIVEKIT_URL"):
        os.environ["LIVEKIT_URL"] = s["livekit_url"]
    if s.get("livekit_api_key") and not os.getenv("LIVEKIT_API_KEY"):
        os.environ["LIVEKIT_API_KEY"] = s["livekit_api_key"]
    if s.get("livekit_api_secret") and not os.getenv("LIVEKIT_API_SECRET"):
        os.environ["LIVEKIT_API_SECRET"] = s["livekit_api_secret"]
    return s


def _fmt(result: dict[str, Any]) -> str:
    return json.dumps(result, ensure_ascii=False)


class AarohiReceptionistAgent(Agent):
    """LiveKit Realtime Voice Agent connected to Google Gemini Live + Hotel SQLite Tools."""

    def __init__(self, call_id: str, caller_ref: str = "", room_no: str = "") -> None:
        s = _sync_env_from_settings()
        model_id = s.get("gemini_live_model") or "gemini-3.1-flash-live-preview"
        voice_name = s.get("gemini_voice") or "Aoede"
        api_key = s.get("gemini_api_key") or os.getenv("GOOGLE_API_KEY", "")

        self.call_id = call_id
        self.caller_ref = caller_ref
        self.room_no = room_no
        self.started_ts = time.time()
        self.started_iso = now_iso()
        self.actions: list[dict[str, Any]] = []
        self._ctx = {"channel": "livekit_phone", "room_no": room_no, "call_id": call_id}

        save_call_log(
            call_id=call_id,
            channel="livekit_phone",
            caller_ref=caller_ref,
            room_no=room_no,
            status="active",
            started_at=self.started_iso,
        )

        llm_kwargs: dict[str, Any] = {
            "model": model_id,
            "voice": voice_name,
            "temperature": 0.8,
        }
        if api_key:
            llm_kwargs["api_key"] = api_key

        super().__init__(
            instructions=build_system_prompt(room_no=room_no, caller_ref=caller_ref),
            llm=google.realtime.RealtimeModel(**llm_kwargs),
        )

    async def _run_async(self, tool_name: str, args: dict[str, Any]) -> str:
        res = await asyncio.to_thread(execute_tool, tool_name, args, self._ctx)
        self.actions.append({"tool": tool_name, "args": args, "ok": bool(res.get("ok")), "time": now_iso()})
        summary = ", ".join(sorted({a["tool"] for a in self.actions}))
        dur = int(max(0, time.time() - self.started_ts))
        await asyncio.to_thread(
            save_call_log,
            call_id=self.call_id,
            channel="livekit_phone",
            caller_ref=self.caller_ref,
            room_no=self.room_no,
            status="active",
            actions=list(self.actions),
            summary=summary,
            duration_sec=dur,
            started_at=self.started_iso,
        )
        logger.info("[%s] %s(%s) -> ok=%s", self.call_id, tool_name, args, res.get("ok"))
        return _fmt(res)

    @function_tool()
    async def get_hotel_info(self) -> str:
        """Get hotel address, check-in/out timings, WiFi password, amenities, room categories, and cancellation policy."""
        return await self._run_async("get_hotel_info", {})

    @function_tool()
    async def check_availability(
        self,
        check_in: str = "",
        check_out: str = "",
        room_type: str = "",
        guests: int = 1,
    ) -> str:
        """Check available hotel rooms and prices including GST.

        Args:
            check_in: Check-in date (YYYY-MM-DD, 'today', or 'tomorrow').
            check_out: Check-out date (YYYY-MM-DD).
            room_type: Optional room type (Standard, Deluxe, Family, Executive Suite).
            guests: Number of guests.
        """
        return await self._run_async(
            "check_availability",
            {"check_in": check_in, "check_out": check_out, "room_type": room_type, "guests": guests},
        )

    @function_tool()
    async def book_room(
        self,
        guest_name: str,
        guest_phone: str,
        check_in: str,
        check_out: str,
        room_type: str = "Deluxe",
        guests: int = 1,
        special_requests: str = "",
    ) -> str:
        """Book and confirm a hotel room in the database after confirming guest details."""
        return await self._run_async(
            "book_room",
            {
                "guest_name": guest_name,
                "guest_phone": guest_phone,
                "room_type": room_type,
                "check_in": check_in,
                "check_out": check_out,
                "guests": guests,
                "special_requests": special_requests,
            },
        )

    @function_tool()
    async def lookup_booking(self, query: str) -> str:
        """Find existing booking(s) by Booking ID, phone number, guest name, or room number."""
        return await self._run_async("lookup_booking", {"query": query})

    @function_tool()
    async def modify_booking(
        self,
        booking_id: str,
        new_check_in: str = "",
        new_check_out: str = "",
        new_guests: int = 0,
        new_room_type: str = "",
        special_requests: str = "",
    ) -> str:
        """Modify an existing booking's dates, guests, room type, or special requests."""
        return await self._run_async(
            "modify_booking",
            {
                "booking_id": booking_id,
                "new_check_in": new_check_in,
                "new_check_out": new_check_out,
                "new_guests": new_guests,
                "new_room_type": new_room_type,
                "special_requests": special_requests,
            },
        )

    @function_tool()
    async def cancel_booking(self, booking_id: str = "", guest_phone: str = "", reason: str = "") -> str:
        """Cancel an existing booking by Booking ID or guest phone number after confirmation."""
        return await self._run_async(
            "cancel_booking",
            {"booking_id": booking_id, "guest_phone": guest_phone, "reason": reason},
        )

    @function_tool()
    async def get_menu(self, category: str = "") -> str:
        """List room service food, beverages, and housekeeping items with prices."""
        return await self._run_async("get_menu", {"category": category})

    @function_tool()
    async def create_service_request(
        self,
        room_no: str,
        request_description: str = "",
        request_type: str = "room_service",
        priority: str = "normal",
        notes: str = "",
    ) -> str:
        """Create an in-room service request ticket (water bottles, tea, food, towel, cleaning, AC repair, wake-up call).

        Args:
            room_no: Guest's room number (e.g. '204').
            request_description: Short clear request (e.g. '2 bottle paani' or '2 masala chai' or 'AC not cooling').
            request_type: One of room_service, housekeeping, maintenance, special, concierge.
            priority: low, normal, or urgent.
            notes: Optional extra instructions.
        """
        return await self._run_async(
            "create_service_request",
            {
                "room_no": room_no,
                "request_description": request_description,
                "request_type": request_type,
                "priority": priority,
                "notes": notes,
            },
        )

    @function_tool()
    async def get_service_status(self, room_no: str = "", ticket_no: str = "") -> str:
        """Check status of room service or housekeeping request."""
        return await self._run_async("get_service_status", {"room_no": room_no, "ticket_no": ticket_no})

    @function_tool()
    async def get_room_bill(self, room_no: str) -> str:
        """Calculate total current bill for a room including GST and room service charges."""
        return await self._run_async("get_room_bill", {"room_no": room_no})

    @function_tool()
    async def transfer_to_human(
        self,
        reason: str,
        room_no: str = "",
        caller_name: str = "",
        caller_phone: str = "",
        urgency: str = "high",
    ) -> str:
        """Alert human reception manager immediately for complaints, emergencies, or escalations."""
        return await self._run_async(
            "transfer_to_human",
            {
                "reason": reason,
                "room_no": room_no,
                "caller_name": caller_name,
                "caller_phone": caller_phone,
                "urgency": urgency,
            },
        )


_sync_env_from_settings()
_prewarm_soxr()

# Pre-warmed single-threaded soxr FFT cache prevents the Windows LSX_FFT_BR crash,
# while THREAD executor gives INSTANT (<0.5s) call pickup instead of Windows process
# spawn timeouts (which caused 10s kills & unanswered calls!).
# Setting load_threshold=inf prevents laptop CPU spikes from marking the worker unavailable.
server = AgentServer(
    job_executor_type=JobExecutorType.THREAD,
    load_threshold=float("inf"),
    initialize_process_timeout=60.0,
)


@server.rtc_session(agent_name="aarohi-receptionist")
async def entrypoint(ctx: JobContext) -> None:
    s = _sync_env_from_settings()
    await ctx.connect()

    call_id = f"LK-{uuid.uuid4().hex[:8].upper()}"
    caller_ref = ctx.room.name or "LiveKit Caller"
    logger.info("LiveKit call connected: %s (room=%s)", call_id, ctx.room.name)

    agent = AarohiReceptionistAgent(call_id=call_id, caller_ref=caller_ref)

    async def _finalize_call() -> None:
        await asyncio.to_thread(
            save_call_log,
            call_id=call_id,
            channel="livekit_phone",
            caller_ref=caller_ref,
            room_no=agent.room_no,
            status="completed",
            actions=agent.actions,
            summary=", ".join(sorted({a["tool"] for a in agent.actions})),
            duration_sec=int(max(0, time.time() - agent.started_ts)),
            started_at=agent.started_iso,
            ended_at=now_iso(),
        )

    ctx.add_shutdown_callback(_finalize_call)
    session = AgentSession()

    await session.start(agent=agent, room=ctx.room)

    greeting_prompt = (
        f"Phone call just connected. Pick up warmly in 1 short natural Hinglish sentence "
        f"as {s['receptionist_name']} from {s['hotel_name']} reception."
    )
    # Give Gemini Realtime handshake a brief cushion & retry once if it's still connecting
    for attempt in range(2):
        try:
            await asyncio.sleep(0.8 if attempt == 0 else 1.8)
            await session.generate_reply(instructions=greeting_prompt)
            break
        except Exception as exc:
            logger.warning("Greeting attempt %d failed (%s); retrying...", attempt + 1, exc)


if __name__ == "__main__":
    cli.run_app(server)
