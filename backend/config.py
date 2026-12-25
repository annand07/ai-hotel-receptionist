"""Central configuration manager combining .env defaults and DB runtime overrides."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
STATIC_DIR = BASE_DIR / "static"
ENV_PATH = BASE_DIR / ".env"

DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA_DIR / "hotel.db"

load_dotenv(ENV_PATH, override=False)

DEFAULT_SETTINGS: dict[str, str] = {
    "hotel_name": os.getenv("HOTEL_NAME", "Grand Horizon Hotel"),
    "hotel_city": os.getenv("HOTEL_CITY", "Jaipur"),
    "hotel_address": "14 MI Road, Near Panch Batti, Jaipur, Rajasthan 302001",
    "hotel_phone": "+91 141 400 1234",
    "hotel_email": "reception@grandhorizon.in",
    "check_in_time": "2:00 PM",
    "check_out_time": "11:00 AM",
    "wifi_name": "GrandHorizon_Guest",
    "wifi_password": "Welcome@2026",
    "gst_percent": "12",
    "cancellation_policy": (
        "Free cancellation up to 24 hours before check-in. "
        "Cancellations within 24 hours may incur a 1-night charge."
    ),
    "receptionist_name": os.getenv("RECEPTIONIST_NAME", "Aarohi"),
    "gemini_api_key": os.getenv("GEMINI_API_KEY", ""),
    "gemini_live_model": os.getenv("GEMINI_LIVE_MODEL", "gemini-3.1-flash-live-preview"),
    "gemini_text_model": os.getenv("GEMINI_TEXT_MODEL", "gemini-2.5-flash"),
    "gemini_voice": os.getenv("GEMINI_VOICE", "Aoede"),
    "public_base_url": os.getenv("PUBLIC_BASE_URL", ""),
    "telegram_bot_token": os.getenv("TELEGRAM_BOT_TOKEN", ""),
    "telegram_chat_id": os.getenv("TELEGRAM_CHAT_ID", ""),
    "twilio_account_sid": os.getenv("TWILIO_ACCOUNT_SID", ""),
    "twilio_auth_token": os.getenv("TWILIO_AUTH_TOKEN", ""),
    "plivo_auth_id": os.getenv("PLIVO_AUTH_ID", ""),
    "plivo_auth_token": os.getenv("PLIVO_AUTH_TOKEN", ""),
    "exotel_sid": os.getenv("EXOTEL_SID", ""),
    "exotel_token": os.getenv("EXOTEL_TOKEN", ""),
    "livekit_url": os.getenv("LIVEKIT_URL", ""),
    "livekit_api_key": os.getenv("LIVEKIT_API_KEY", ""),
    "livekit_api_secret": os.getenv("LIVEKIT_API_SECRET", ""),
    "livekit_phone_number": os.getenv("LIVEKIT_PHONE_NUMBER", ""),
    "custom_instructions": (
        "Complimentary morning breakfast is served from 7:30 AM to 10:30 AM. "
        "The swimming pool is open from 6:00 AM to 9:00 PM. Free guest parking is available."
    ),
}

AVAILABLE_VOICES = [
    {"id": "Aoede", "label": "Aoede — Warm & Natural (Female)"},
    {"id": "Kore", "label": "Kore — Clear & Polite (Female)"},
    {"id": "Leda", "label": "Leda — Soft & Friendly (Female)"},
    {"id": "Zephyr", "label": "Zephyr — Bright & Cheerful (Female)"},
    {"id": "Puck", "label": "Puck — Friendly & Upbeat (Male)"},
    {"id": "Charon", "label": "Charon — Calm & Deep (Male)"},
    {"id": "Orus", "label": "Orus — Professional & Warm (Male)"},
]

LIVE_MODEL_CANDIDATES = [
    "gemini-3.1-flash-live-preview",
    "gemini-2.5-flash-native-audio-preview-12-2025",
    "gemini-2.5-flash-native-audio-preview-09-2025",
    "gemini-4-live",
]

HOST = os.getenv("HOST", "0.0.0.0")
PORT = int(os.getenv("PORT", "8000"))

SECRET_KEYS = {
    "gemini_api_key",
    "telegram_bot_token",
    "twilio_auth_token",
    "plivo_auth_token",
    "exotel_token",
    "livekit_api_secret",
}


def mask_secret(value: str) -> str:
    if not value:
        return ""
    if len(value) <= 8:
        return "••••" + value[-2:]
    return value[:4] + "••••" + value[-4:]


def public_settings_view(settings: dict[str, Any]) -> dict[str, Any]:
    """Return settings safe to display in UI, masking secret tokens."""
    out: dict[str, Any] = {}
    for k, v in settings.items():
        if k in SECRET_KEYS:
            out[k] = ""
            out[f"{k}_set"] = bool(v)
            out[f"{k}_masked"] = mask_secret(str(v))
        else:
            out[k] = v
    return out
