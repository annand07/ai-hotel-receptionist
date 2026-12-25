"""Real-time dashboard broadcaster + free Telegram Bot staff notifications."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import httpx
from fastapi import WebSocket

from .database import get_settings

logger = logging.getLogger(__name__)


class DashboardHub:
    """Manages connected dashboard WebSocket clients and broadcasts live hotel events."""

    def __init__(self) -> None:
        self._clients: set[WebSocket] = set()
        self._lock = asyncio.Lock()

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        async with self._lock:
            self._clients.add(ws)

    async def disconnect(self, ws: WebSocket) -> None:
        async with self._lock:
            self._clients.discard(ws)

    async def broadcast(self, event_type: str, payload: dict[str, Any]) -> None:
        message = {"type": event_type, "data": payload}
        dead: list[WebSocket] = []
        async with self._lock:
            clients = list(self._clients)
        for ws in clients:
            try:
                await ws.send_json(message)
            except Exception:
                dead.append(ws)
        if dead:
            async with self._lock:
                for ws in dead:
                    self._clients.discard(ws)


hub = DashboardHub()


async def send_telegram_alert(message: str) -> bool:
    """Send an instant free Telegram notification to hotel staff if configured."""
    settings = get_settings()
    token = settings.get("telegram_bot_token", "").strip()
    chat_id = settings.get("telegram_chat_id", "").strip()
    if not token or not chat_id:
        return False

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.post(
                url,
                json={"chat_id": chat_id, "text": message, "parse_mode": "HTML"},
            )
            if resp.status_code == 200:
                return True
            logger.warning("Telegram alert failed (%s): %s", resp.status_code, resp.text)
            return False
    except Exception as exc:
        logger.warning("Telegram alert exception: %s", exc)
        return False


def fire_and_forget_event(event_type: str, payload: dict[str, Any], telegram_text: str | None = None) -> None:
    """Schedule broadcast + optional Telegram alert without blocking tool execution."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    loop.create_task(hub.broadcast(event_type, payload))
    if telegram_text:
        loop.create_task(send_telegram_alert(telegram_text))
