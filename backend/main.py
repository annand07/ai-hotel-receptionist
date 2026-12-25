"""FastAPI application for Aarohi AI Hotel Receptionist."""

from __future__ import annotations

import asyncio
import json
import logging
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .config import (
    AVAILABLE_VOICES,
    LIVE_MODEL_CANDIDATES,
    SECRET_KEYS,
    STATIC_DIR,
    public_settings_view,
)
from .database import (
    get_conn,
    get_dashboard_stats,
    get_settings,
    init_db,
    now_iso,
    row_to_dict,
    rows_to_list,
    update_settings,
)
from .notifier import fire_and_forget_event, hub, send_telegram_alert
from .qr_utils import generate_qr_svg
from .telephony import router as telephony_router
from .tools import (
    book_room,
    cancel_booking,
    check_availability,
    create_service_request,
    get_hotel_info,
    get_room_bill,
    modify_booking,
    transfer_to_human,
)
from .voice_agent import GeminiLiveCallSession, run_text_turn

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    logger.info("Database initialized successfully.")
    yield


app = FastAPI(title="Aarohi AI Hotel Receptionist", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(telephony_router)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


# =====================================================================
# PYDANTIC MODELS
# =====================================================================

class ChatRequest(BaseModel):
    message: str
    history: list[dict[str, Any]] = Field(default_factory=list)
    room_no: str = ""
    call_id: str = ""


class BookingCreate(BaseModel):
    guest_name: str
    guest_phone: str
    room_type: str = "Deluxe"
    check_in: str
    check_out: str
    guests: int = 1
    guest_email: str = ""
    special_requests: str = ""


class BookingModify(BaseModel):
    new_check_in: str = ""
    new_check_out: str = ""
    new_guests: int = 0
    new_room_type: str = ""
    special_requests: str = ""


class CancelRequest(BaseModel):
    reason: str = ""


class ServiceCreate(BaseModel):
    room_no: str
    request_type: str = "room_service"
    request_description: str = ""
    items: list[dict[str, Any]] | None = None
    priority: str = "normal"
    notes: str = ""


class StatusUpdate(BaseModel):
    status: str


class RoomCreateUpdate(BaseModel):
    room_no: str
    floor: int = 1
    room_type: str = "Standard"
    price_per_night: float = 2500
    max_guests: int = 2
    bed_type: str = "Queen Bed"
    amenities: str = ""
    status: str = "available"


class MenuItemPayload(BaseModel):
    name: str
    aliases: str = ""
    category: str = "Food"
    price: float = 0
    unit: str = "item"
    available: int = 1
    description: str = ""


class EscalationPayload(BaseModel):
    reason: str
    room_no: str = ""
    caller_name: str = ""
    caller_phone: str = ""
    urgency: str = "high"


# =====================================================================
# HTML PAGE ROUTES
# =====================================================================

@app.get("/")
async def page_desk():
    return FileResponse(str(STATIC_DIR / "index.html"))


@app.get("/dashboard")
async def page_dashboard():
    return FileResponse(str(STATIC_DIR / "dashboard.html"))


@app.get("/room/{room_no}")
async def page_room_intercom(room_no: str):
    return FileResponse(str(STATIC_DIR / "room.html"))


# =====================================================================
# HEALTH, STATS & HOTEL INFO
# =====================================================================

@app.get("/api/health")
async def api_health():
    s = get_settings()
    return {
        "ok": True,
        "hotel_name": s["hotel_name"],
        "receptionist_name": s["receptionist_name"],
        "gemini_key_configured": bool(s.get("gemini_api_key")),
        "telegram_configured": bool(s.get("telegram_bot_token") and s.get("telegram_chat_id")),
        "live_model": s.get("gemini_live_model"),
        "voice": s.get("gemini_voice"),
    }


@app.get("/api/stats")
async def api_stats():
    return {"ok": True, "stats": get_dashboard_stats()}


@app.get("/api/hotel")
async def api_hotel():
    return get_hotel_info()


@app.get("/api/availability")
async def api_availability(
    check_in: str = Query(""),
    check_out: str = Query(""),
    room_type: str = Query(""),
    guests: int = Query(1),
):
    return check_availability(check_in=check_in, check_out=check_out, room_type=room_type, guests=guests)


# =====================================================================
# ROOMS
# =====================================================================

@app.get("/api/rooms")
async def api_list_rooms():
    with get_conn() as conn:
        rooms = rows_to_list(conn.execute("SELECT * FROM rooms ORDER BY floor, room_no").fetchall())
        active = rows_to_list(
            conn.execute(
                "SELECT booking_id, room_no, guest_name, guest_phone, check_in, check_out, status FROM bookings WHERE status IN ('checked_in', 'confirmed')"
            ).fetchall()
        )
    by_room: dict[str, dict[str, Any]] = {}
    for b in active:
        if b["status"] == "checked_in" or b["room_no"] not in by_room:
            by_room[b["room_no"]] = b
    for r in rooms:
        r["current_booking"] = by_room.get(r["room_no"])
    return {"ok": True, "rooms": rooms}


@app.post("/api/rooms")
async def api_create_room(payload: RoomCreateUpdate):
    with get_conn() as conn:
        conn.execute(
            """INSERT INTO rooms (room_no, floor, room_type, price_per_night, max_guests, bed_type, amenities, status)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(room_no) DO UPDATE SET
                 floor=excluded.floor, room_type=excluded.room_type, price_per_night=excluded.price_per_night,
                 max_guests=excluded.max_guests, bed_type=excluded.bed_type, amenities=excluded.amenities,
                 status=excluded.status""",
            (
                payload.room_no.strip(),
                payload.floor,
                payload.room_type.strip(),
                payload.price_per_night,
                payload.max_guests,
                payload.bed_type.strip(),
                payload.amenities.strip(),
                payload.status,
            ),
        )
        room = row_to_dict(conn.execute("SELECT * FROM rooms WHERE room_no=?", (payload.room_no.strip(),)).fetchone())
    fire_and_forget_event("room_updated", room or {})
    return {"ok": True, "room": room}


@app.patch("/api/rooms/{room_no}/status")
async def api_update_room_status(room_no: str, body: StatusUpdate):
    if body.status not in {"available", "occupied", "cleaning", "maintenance"}:
        raise HTTPException(status_code=400, detail="Invalid room status")
    with get_conn() as conn:
        cur = conn.execute("UPDATE rooms SET status=? WHERE room_no=?", (body.status, room_no))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Room not found")
        room = row_to_dict(conn.execute("SELECT * FROM rooms WHERE room_no=?", (room_no,)).fetchone())
    fire_and_forget_event("room_updated", room or {})
    return {"ok": True, "room": room}


@app.get("/api/rooms/{room_no}/bill")
async def api_room_bill(room_no: str):
    return get_room_bill(room_no)


@app.get("/api/rooms/{room_no}/qr")
async def api_room_qr(room_no: str, request: Request):
    cfg_url = get_settings().get("public_base_url", "").strip().rstrip("/")
    if cfg_url:
        base = cfg_url
    else:
        scheme = request.headers.get("x-forwarded-proto") or request.url.scheme
        host = request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc
        base = f"{scheme}://{host}"
    target = f"{base}/room/{room_no}"
    svg = generate_qr_svg(target)
    return Response(content=svg, media_type="image/svg+xml")


# =====================================================================
# BOOKINGS
# =====================================================================

@app.get("/api/bookings")
async def api_list_bookings(status: str = Query(""), q: str = Query("")):
    sql = "SELECT * FROM bookings WHERE 1=1"
    params: list[Any] = []
    if status and status != "all":
        sql += " AND status=?"
        params.append(status)
    if q.strip():
        like = f"%{q.strip().lower()}%"
        sql += " AND (LOWER(booking_id) LIKE ? OR LOWER(guest_name) LIKE ? OR guest_phone LIKE ? OR room_no LIKE ?)"
        params.extend([like, like, f"%{q.strip()}%", f"%{q.strip()}%"])
    sql += " ORDER BY created_at DESC LIMIT 200"
    with get_conn() as conn:
        rows = rows_to_list(conn.execute(sql, params).fetchall())
    return {"ok": True, "bookings": rows}


@app.post("/api/bookings")
async def api_create_booking(payload: BookingCreate):
    res = book_room(
        guest_name=payload.guest_name,
        guest_phone=payload.guest_phone,
        room_type=payload.room_type,
        check_in=payload.check_in,
        check_out=payload.check_out,
        guests=payload.guests,
        guest_email=payload.guest_email,
        special_requests=payload.special_requests,
        source="dashboard",
    )
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=res.get("error", "Could not book room"))
    return res


@app.patch("/api/bookings/{booking_id}")
async def api_modify_booking(booking_id: str, payload: BookingModify):
    res = modify_booking(
        booking_id=booking_id,
        new_check_in=payload.new_check_in,
        new_check_out=payload.new_check_out,
        new_guests=payload.new_guests,
        new_room_type=payload.new_room_type,
        special_requests=payload.special_requests,
    )
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=res.get("error", "Could not modify booking"))
    return res


@app.post("/api/bookings/{booking_id}/cancel")
async def api_cancel_booking(booking_id: str, payload: CancelRequest):
    res = cancel_booking(booking_id=booking_id, reason=payload.reason)
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=res.get("error", "Could not cancel booking"))
    return res


@app.post("/api/bookings/{booking_id}/checkin")
async def api_checkin_booking(booking_id: str):
    ts = now_iso()
    with get_conn() as conn:
        b = row_to_dict(conn.execute("SELECT * FROM bookings WHERE booking_id=?", (booking_id,)).fetchone())
        if not b:
            raise HTTPException(status_code=404, detail="Booking not found")
        if b["status"] != "confirmed":
            raise HTTPException(status_code=400, detail=f"Cannot check in booking with status '{b['status']}'")
        conn.execute("UPDATE bookings SET status='checked_in', updated_at=? WHERE booking_id=?", (ts, booking_id))
        conn.execute("UPDATE rooms SET status='occupied' WHERE room_no=?", (b["room_no"],))
        updated = row_to_dict(conn.execute("SELECT * FROM bookings WHERE booking_id=?", (booking_id,)).fetchone())
    fire_and_forget_event("booking_updated", updated or {})
    return {"ok": True, "booking": updated}


@app.post("/api/bookings/{booking_id}/checkout")
async def api_checkout_booking(booking_id: str):
    ts = now_iso()
    with get_conn() as conn:
        b = row_to_dict(conn.execute("SELECT * FROM bookings WHERE booking_id=?", (booking_id,)).fetchone())
        if not b:
            raise HTTPException(status_code=404, detail="Booking not found")
        if b["status"] not in ("checked_in", "confirmed"):
            raise HTTPException(status_code=400, detail=f"Cannot check out booking with status '{b['status']}'")
        conn.execute("UPDATE bookings SET status='checked_out', updated_at=? WHERE booking_id=?", (ts, booking_id))
        conn.execute("UPDATE rooms SET status='cleaning' WHERE room_no=?", (b["room_no"],))
        updated = row_to_dict(conn.execute("SELECT * FROM bookings WHERE booking_id=?", (booking_id,)).fetchone())
    bill = get_room_bill(b["room_no"])
    fire_and_forget_event("booking_updated", updated or {})
    return {"ok": True, "booking": updated, "bill": bill}


# =====================================================================
# SERVICE REQUESTS (ROOM SERVICE, HOUSEKEEPING, MAINTENANCE)
# =====================================================================

@app.get("/api/services")
async def api_list_services(status: str = Query(""), room_no: str = Query("")):
    sql = "SELECT * FROM service_requests WHERE 1=1"
    params: list[Any] = []
    if status and status != "all":
        sql += " AND status=?"
        params.append(status)
    if room_no.strip():
        sql += " AND room_no=?"
        params.append(room_no.strip())
    sql += " ORDER BY CASE status WHEN 'pending' THEN 0 WHEN 'in_progress' THEN 1 ELSE 2 END, created_at DESC LIMIT 200"
    with get_conn() as conn:
        rows = rows_to_list(conn.execute(sql, params).fetchall())
    for r in rows:
        try:
            r["items"] = json.loads(r.get("items_json") or "[]")
        except Exception:
            r["items"] = []
    return {"ok": True, "services": rows}


@app.post("/api/services")
async def api_create_service(payload: ServiceCreate):
    res = create_service_request(
        room_no=payload.room_no,
        request_description=payload.request_description,
        items=payload.items,
        request_type=payload.request_type,
        priority=payload.priority,
        notes=payload.notes,
        source="guest_qr_or_desk",
    )
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=res.get("error", "Could not create request"))
    return res


@app.patch("/api/services/{ticket_no}/status")
async def api_update_service_status(ticket_no: str, body: StatusUpdate):
    if body.status not in {"pending", "in_progress", "delivered", "cancelled"}:
        raise HTTPException(status_code=400, detail="Invalid status")
    with get_conn() as conn:
        cur = conn.execute(
            "UPDATE service_requests SET status=?, updated_at=? WHERE ticket_no=?",
            (body.status, now_iso(), ticket_no),
        )
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Ticket not found")
        ticket = row_to_dict(conn.execute("SELECT * FROM service_requests WHERE ticket_no=?", (ticket_no,)).fetchone())
    fire_and_forget_event("service_updated", ticket or {})
    return {"ok": True, "ticket": ticket}


# =====================================================================
# MENU CRUD
# =====================================================================

@app.get("/api/menu")
async def api_list_menu():
    with get_conn() as conn:
        rows = rows_to_list(conn.execute("SELECT * FROM menu_items ORDER BY category, name").fetchall())
    return {"ok": True, "items": rows}


@app.post("/api/menu")
async def api_add_menu(payload: MenuItemPayload):
    with get_conn() as conn:
        cur = conn.execute(
            """INSERT INTO menu_items (name, aliases, category, price, unit, available, description)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (
                payload.name.strip(),
                payload.aliases.strip(),
                payload.category.strip(),
                payload.price,
                payload.unit.strip(),
                payload.available,
                payload.description.strip(),
            ),
        )
        item = row_to_dict(conn.execute("SELECT * FROM menu_items WHERE id=?", (cur.lastrowid,)).fetchone())
    return {"ok": True, "item": item}


@app.delete("/api/menu/{item_id}")
async def api_delete_menu(item_id: int):
    with get_conn() as conn:
        conn.execute("DELETE FROM menu_items WHERE id=?", (item_id,))
    return {"ok": True}


# =====================================================================
# CALL LOGS & ESCALATIONS
# =====================================================================

@app.get("/api/calls")
async def api_list_calls():
    with get_conn() as conn:
        rows = rows_to_list(conn.execute("SELECT * FROM call_logs ORDER BY started_at DESC LIMIT 100").fetchall())
    for r in rows:
        try:
            r["transcript"] = json.loads(r.get("transcript_json") or "[]")
            r["actions"] = json.loads(r.get("actions_json") or "[]")
        except Exception:
            r["transcript"] = []
            r["actions"] = []
    return {"ok": True, "calls": rows}


@app.get("/api/escalations")
async def api_list_escalations():
    with get_conn() as conn:
        rows = rows_to_list(
            conn.execute(
                "SELECT * FROM escalations ORDER BY CASE status WHEN 'open' THEN 0 ELSE 1 END, created_at DESC LIMIT 100"
            ).fetchall()
        )
    return {"ok": True, "escalations": rows}


@app.post("/api/escalations")
async def api_create_escalation(payload: EscalationPayload):
    return transfer_to_human(
        reason=payload.reason,
        room_no=payload.room_no,
        caller_name=payload.caller_name,
        caller_phone=payload.caller_phone,
        urgency=payload.urgency,
    )


@app.post("/api/escalations/{esc_id}/resolve")
async def api_resolve_escalation(esc_id: int):
    with get_conn() as conn:
        cur = conn.execute(
            "UPDATE escalations SET status='resolved', resolved_at=? WHERE id=?",
            (now_iso(), esc_id),
        )
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Escalation not found")
        esc = row_to_dict(conn.execute("SELECT * FROM escalations WHERE id=?", (esc_id,)).fetchone())
    fire_and_forget_event("escalation_updated", esc or {})
    return {"ok": True, "escalation": esc}


# =====================================================================
# SETTINGS & INTEGRATIONS
# =====================================================================

@app.get("/api/settings")
async def api_get_settings():
    return {
        "ok": True,
        "settings": public_settings_view(get_settings()),
        "voices": AVAILABLE_VOICES,
        "live_models": LIVE_MODEL_CANDIDATES,
    }


@app.put("/api/settings")
async def api_update_settings(request: Request):
    body = await request.json()
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="Expected JSON object")
    clean: dict[str, Any] = {}
    for k, v in body.items():
        # Don't overwrite existing secret with blank value from masked UI input
        if k in SECRET_KEYS and (v is None or str(v).strip() == ""):
            continue
        clean[k] = v
    updated = update_settings(clean)
    return {"ok": True, "settings": public_settings_view(updated)}


@app.post("/api/settings/test-telegram")
async def api_test_telegram():
    s = get_settings()
    ok = await send_telegram_alert(
        f"✅ <b>Test Alert from {s['hotel_name']}</b>\nAarohi AI Receptionist Telegram integration is working!"
    )
    if not ok:
        return JSONResponse(
            status_code=400,
            content={"ok": False, "error": "Telegram alert fail hua. Bot Token aur Chat ID check karein."},
        )
    return {"ok": True, "message": "Test alert Telegram pe bhej diya gaya hai!"}


# =====================================================================
# TEXT / BROWSER-SPEECH CHAT FALLBACK
# =====================================================================

@app.post("/api/chat")
async def api_chat(payload: ChatRequest):
    if not payload.message.strip():
        raise HTTPException(status_code=400, detail="Message cannot be empty")
    return await run_text_turn(
        user_message=payload.message.strip(),
        history=payload.history,
        room_no=payload.room_no,
        call_id=payload.call_id,
    )


# =====================================================================
# WEBSOCKETS: REAL-TIME VOICE CALL & LIVE DASHBOARD
# =====================================================================

@app.websocket("/ws/dashboard")
async def ws_dashboard(ws: WebSocket):
    await hub.connect(ws)
    try:
        await ws.send_json({"type": "hello", "data": {"stats": get_dashboard_stats()}})
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        await hub.disconnect(ws)


@app.websocket("/ws/voice")
async def ws_voice_call(ws: WebSocket, room_no: str = Query(""), caller: str = Query("")):
    """Browser real-time voice call WebSocket (PCM16 16kHz in, PCM16 24kHz out + JSON events)."""
    await ws.accept()
    input_q: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()

    async def send_audio(pcm24k: bytes) -> None:
        await ws.send_bytes(pcm24k)

    async def send_event(evt: dict[str, Any]) -> None:
        await ws.send_json(evt)

    channel = f"room_{room_no}_intercom" if room_no else "web_voice"
    session = GeminiLiveCallSession(
        channel=channel,
        room_no=room_no,
        caller_ref=caller or (f"Room {room_no}" if room_no else "Browser Caller"),
        send_audio=send_audio,
        send_event=send_event,
    )
    agent_task = asyncio.create_task(session.run(input_q))

    try:
        while True:
            msg = await ws.receive()
            if msg.get("type") == "websocket.disconnect":
                break
            if msg.get("bytes") is not None:
                await input_q.put({"kind": "audio", "data": msg["bytes"]})
            elif msg.get("text") is not None:
                try:
                    data = json.loads(msg["text"])
                except Exception:
                    continue
                if data.get("type") == "text" and data.get("text"):
                    await input_q.put({"kind": "text", "text": data["text"]})
                elif data.get("type") == "hangup":
                    break
    except WebSocketDisconnect:
        pass
    except Exception as exc:
        logger.warning("Voice WS error: %s", exc)
    finally:
        await input_q.put(None)
        try:
            await asyncio.wait_for(agent_task, timeout=2.0)
        except Exception:
            agent_task.cancel()
