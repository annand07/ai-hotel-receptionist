"""SQLite database layer for Aarohi AI Hotel Receptionist."""

from __future__ import annotations

import json
import random
import sqlite3
import string
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from typing import Any, Iterator

from .config import DB_PATH, DEFAULT_SETTINGS


def now_iso() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def today_str() -> str:
    return date.today().isoformat()


@contextmanager
def get_conn() -> Iterator[sqlite3.Connection]:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS rooms (
    room_no TEXT PRIMARY KEY,
    floor INTEGER NOT NULL,
    room_type TEXT NOT NULL,
    price_per_night REAL NOT NULL,
    max_guests INTEGER NOT NULL DEFAULT 2,
    bed_type TEXT NOT NULL DEFAULT 'Queen Bed',
    amenities TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'available'
        CHECK(status IN ('available', 'occupied', 'cleaning', 'maintenance'))
);

CREATE TABLE IF NOT EXISTS bookings (
    booking_id TEXT PRIMARY KEY,
    guest_name TEXT NOT NULL,
    guest_phone TEXT NOT NULL,
    guest_email TEXT DEFAULT '',
    room_no TEXT NOT NULL REFERENCES rooms(room_no),
    room_type TEXT NOT NULL,
    check_in TEXT NOT NULL,
    check_out TEXT NOT NULL,
    nights INTEGER NOT NULL,
    guests INTEGER NOT NULL DEFAULT 1,
    price_per_night REAL NOT NULL,
    room_subtotal REAL NOT NULL,
    gst_amount REAL NOT NULL,
    total_amount REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'confirmed'
        CHECK(status IN ('confirmed', 'checked_in', 'checked_out', 'cancelled')),
    special_requests TEXT DEFAULT '',
    source TEXT DEFAULT 'ai_call',
    cancellation_note TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS menu_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    aliases TEXT DEFAULT '',
    category TEXT NOT NULL,
    price REAL NOT NULL,
    unit TEXT DEFAULT 'item',
    available INTEGER NOT NULL DEFAULT 1,
    description TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS service_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_no TEXT UNIQUE NOT NULL,
    room_no TEXT NOT NULL,
    guest_name TEXT DEFAULT '',
    request_type TEXT NOT NULL
        CHECK(request_type IN ('room_service', 'housekeeping', 'maintenance', 'special', 'concierge')),
    items_json TEXT NOT NULL DEFAULT '[]',
    summary TEXT NOT NULL,
    notes TEXT DEFAULT '',
    amount REAL NOT NULL DEFAULT 0,
    priority TEXT NOT NULL DEFAULT 'normal'
        CHECK(priority IN ('low', 'normal', 'urgent')),
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK(status IN ('pending', 'in_progress', 'delivered', 'cancelled')),
    source TEXT DEFAULT 'ai_call',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS call_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    call_id TEXT UNIQUE NOT NULL,
    channel TEXT NOT NULL DEFAULT 'web_voice',
    caller_ref TEXT DEFAULT '',
    room_no TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'active',
    transcript_json TEXT NOT NULL DEFAULT '[]',
    actions_json TEXT NOT NULL DEFAULT '[]',
    summary TEXT DEFAULT '',
    duration_sec INTEGER NOT NULL DEFAULT 0,
    started_at TEXT NOT NULL,
    ended_at TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS escalations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    room_no TEXT DEFAULT '',
    caller_name TEXT DEFAULT '',
    caller_phone TEXT DEFAULT '',
    reason TEXT NOT NULL,
    urgency TEXT NOT NULL DEFAULT 'high',
    status TEXT NOT NULL DEFAULT 'open'
        CHECK(status IN ('open', 'resolved')),
    call_id TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    resolved_at TEXT DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_bookings_dates ON bookings(check_in, check_out, status);
CREATE INDEX IF NOT EXISTS idx_bookings_phone ON bookings(guest_phone);
CREATE INDEX IF NOT EXISTS idx_service_room ON service_requests(room_no, status);
"""


def generate_booking_id() -> str:
    code = "".join(random.choices(string.ascii_uppercase + string.digits, k=4))
    return f"GH-{date.today().year}-{code}"


def generate_ticket_no() -> str:
    code = "".join(random.choices(string.digits, k=4))
    return f"SR-{code}"


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(SCHEMA_SQL)

        ts = now_iso()
        for k, v in DEFAULT_SETTINGS.items():
            conn.execute(
                "INSERT OR IGNORE INTO settings (key, value, updated_at) VALUES (?, ?, ?)",
                (k, str(v), ts),
            )

        # Seed rooms once
        if conn.execute("SELECT COUNT(*) FROM rooms").fetchone()[0] == 0:
            rooms_seed = [
                ("101", 1, "Standard", 2200, 2, "Queen Bed", "AC, Free WiFi, LED TV, Hot Water", "available"),
                ("102", 1, "Standard", 2200, 2, "Queen Bed", "AC, Free WiFi, LED TV, Hot Water", "available"),
                ("103", 1, "Standard", 2200, 2, "Twin Beds", "AC, Free WiFi, LED TV, Work Desk", "cleaning"),
                ("104", 1, "Deluxe", 3400, 2, "King Bed", "AC, WiFi, Balcony, Mini Fridge, Tea/Coffee Maker", "available"),
                ("201", 2, "Deluxe", 3400, 2, "King Bed", "AC, WiFi, Balcony, Mini Fridge, Tea/Coffee Maker", "available"),
                ("202", 2, "Deluxe", 3400, 2, "King Bed", "AC, WiFi, Balcony, Mini Fridge, Tea/Coffee Maker", "available"),
                ("203", 2, "Family", 4800, 4, "2 Queen Beds", "AC, WiFi, Sofa Area, Mini Fridge, Bath Tub", "available"),
                ("204", 2, "Deluxe", 3400, 2, "King Bed", "AC, WiFi, Balcony, Mini Fridge, Tea/Coffee Maker", "occupied"),
                ("301", 3, "Family", 4800, 4, "2 Queen Beds", "AC, WiFi, Sofa Area, Mini Fridge, City View", "available"),
                ("302", 3, "Executive Suite", 6500, 3, "King Bed + Sofa", "AC, WiFi, Living Room, Jacuzzi, Breakfast Included", "occupied"),
                ("303", 3, "Executive Suite", 6500, 3, "King Bed + Sofa", "AC, WiFi, Living Room, Jacuzzi, Breakfast Included", "available"),
                ("304", 3, "Standard", 2200, 2, "Queen Bed", "AC, Free WiFi, LED TV, Hot Water", "available"),
            ]
            conn.executemany(
                """INSERT INTO rooms
                   (room_no, floor, room_type, price_per_night, max_guests, bed_type, amenities, status)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                rooms_seed,
            )

        # Seed room service & housekeeping menu once
        if conn.execute("SELECT COUNT(*) FROM menu_items").fetchone()[0] == 0:
            menu_seed = [
                ("Water Bottle (1L)", "paani,pani,water,bottle,botel,mineral water,bisleri", "Beverages", 0, "bottle", 1, "Complimentary RO mineral water (extra billed ₹30 after 2 free)"),
                ("Bisleri Cold Water (1L)", "thanda paani,cold water,bisleri", "Beverages", 30, "bottle", 1, "Chilled packaged drinking water"),
                ("Masala Chai", "chai,tea,adrak chai", "Beverages", 60, "cup", 1, "Hot freshly brewed ginger masala tea"),
                ("Hot Coffee", "coffee,cappuccino,kofi", "Beverages", 90, "cup", 1, "Fresh filter / milk coffee"),
                ("Cold Coffee", "cold coffee,iced coffee", "Beverages", 140, "glass", 1, "Creamy chilled coffee"),
                ("Fresh Lime Soda", "nimbu pani,lime soda,lemon", "Beverages", 80, "glass", 1, "Sweet / salty fresh lime soda"),
                ("Veg Sandwich", "sandwich,grilled sandwich,nashta", "Food", 160, "plate", 1, "Grilled cheese & veggie club sandwich"),
                ("Aloo Paratha (2 pcs)", "paratha,aloo paratha,breakfast", "Food", 180, "plate", 1, "Served with curd & pickle"),
                ("Maggi Masala", "maggi,noodles,maggie", "Food", 110, "bowl", 1, "Classic hot masala Maggi"),
                ("Paneer Butter Masala + 2 Naan", "paneer,dinner,lunch,khana,naan", "Food", 340, "combo", 1, "Rich paneer gravy with butter naan"),
                ("Veg Dum Biryani", "biryani,rice,chawal,pulao", "Food", 290, "plate", 1, "Aromatic veg biryani with raita"),
                ("Chicken Biryani", "chicken biryani,non veg", "Food", 360, "plate", 1, "Hyderabadi style chicken biryani with raita"),
                ("Dal Tadka + Jeera Rice", "dal,rice,khana,thali", "Food", 240, "combo", 1, "Homestyle yellow dal tadka with jeera rice"),
                ("Extra Bath Towel", "towel,tauliya,napkin", "Housekeeping", 0, "piece", 1, "Fresh sanitized bath towel"),
                ("Extra Pillow / Blanket", "pillow,takiya,blanket,kambal,razai,bedsheet", "Housekeeping", 0, "set", 1, "Fresh pillow or warm blanket"),
                ("Room Cleaning Service", "safai,clean,cleaning,housekeeping,jhadu", "Housekeeping", 0, "service", 1, "Full room & washroom cleaning"),
                ("Toiletries Kit", "soap,sabun,shampoo,toothbrush,paste,dental kit", "Housekeeping", 0, "kit", 1, "Soap, shampoo, dental & shaving kit"),
                ("Extra Bed", "extra bed,folding bed,mattress,gadda", "Housekeeping", 600, "night", 1, "Comfortable roll-away bed with linens"),
                ("Laundry Pickup", "laundry,kapde,iron,press,dhona", "Housekeeping", 120, "bag", 1, "Express wash & iron service"),
            ]
            conn.executemany(
                """INSERT INTO menu_items (name, aliases, category, price, unit, available, description)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                menu_seed,
            )

        # Seed sample bookings so dashboard & voice testing feel alive immediately
        if conn.execute("SELECT COUNT(*) FROM bookings").fetchone()[0] == 0:
            t_in = (date.today() - timedelta(days=1)).isoformat()
            t_out = (date.today() + timedelta(days=2)).isoformat()
            u_in = (date.today() + timedelta(days=3)).isoformat()
            u_out = (date.today() + timedelta(days=5)).isoformat()
            samples = [
                ("GH-2026-R204", "Rahul Sharma", "+919876543210", "rahul@example.com", "204", "Deluxe", t_in, t_out, 3, 2, 3400, 10200, 1224, 11424, "checked_in", "Extra quiet floor", "walk_in", "", ts, ts),
                ("GH-2026-S302", "Priya Verma", "+919811223344", "priya@example.com", "302", "Executive Suite", today_str(), t_out, 2, 2, 6500, 13000, 1560, 14560, "checked_in", "Anniversary decoration", "ai_call", "", ts, ts),
                ("GH-2026-D201", "Amit Patel", "+919900112233", "amit@example.com", "201", "Deluxe", u_in, u_out, 2, 2, 3400, 6800, 816, 7616, "confirmed", "Airport pickup requested", "ai_call", "", ts, ts),
            ]
            conn.executemany(
                """INSERT INTO bookings
                   (booking_id, guest_name, guest_phone, guest_email, room_no, room_type,
                    check_in, check_out, nights, guests, price_per_night, room_subtotal,
                    gst_amount, total_amount, status, special_requests, source,
                    cancellation_note, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                samples,
            )

        if conn.execute("SELECT COUNT(*) FROM service_requests").fetchone()[0] == 0:
            conn.execute(
                """INSERT INTO service_requests
                   (ticket_no, room_no, guest_name, request_type, items_json, summary, notes, amount, priority, status, source, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    "SR-1001",
                    "302",
                    "Priya Verma",
                    "room_service",
                    json.dumps([{"name": "Masala Chai", "qty": 2, "price": 60, "total": 120}]),
                    "2x Masala Chai",
                    "Less sugar please",
                    120,
                    "normal",
                    "pending",
                    "ai_call",
                    ts,
                    ts,
                ),
            )


def get_settings() -> dict[str, str]:
    with get_conn() as conn:
        rows = conn.execute("SELECT key, value FROM settings").fetchall()
    data = dict(DEFAULT_SETTINGS)
    for row in rows:
        data[row["key"]] = row["value"]
    return data


def update_settings(updates: dict[str, Any]) -> dict[str, str]:
    ts = now_iso()
    with get_conn() as conn:
        for k, v in updates.items():
            if v is None:
                continue
            conn.execute(
                """INSERT INTO settings (key, value, updated_at)
                   VALUES (?, ?, ?)
                   ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at""",
                (k, str(v).strip(), ts),
            )
    return get_settings()


def row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


def rows_to_list(rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
    return [dict(r) for r in rows]


def get_dashboard_stats() -> dict[str, Any]:
    t = today_str()
    with get_conn() as conn:
        total_rooms = conn.execute("SELECT COUNT(*) FROM rooms").fetchone()[0]
        available_rooms = conn.execute("SELECT COUNT(*) FROM rooms WHERE status='available'").fetchone()[0]
        occupied_rooms = conn.execute("SELECT COUNT(*) FROM rooms WHERE status='occupied'").fetchone()[0]
        cleaning_rooms = conn.execute("SELECT COUNT(*) FROM rooms WHERE status='cleaning'").fetchone()[0]
        active_bookings = conn.execute(
            "SELECT COUNT(*) FROM bookings WHERE status IN ('confirmed', 'checked_in')"
        ).fetchone()[0]
        today_checkins = conn.execute(
            "SELECT COUNT(*) FROM bookings WHERE check_in=? AND status IN ('confirmed', 'checked_in')", (t,)
        ).fetchone()[0]
        pending_requests = conn.execute(
            "SELECT COUNT(*) FROM service_requests WHERE status IN ('pending', 'in_progress')"
        ).fetchone()[0]
        open_escalations = conn.execute(
            "SELECT COUNT(*) FROM escalations WHERE status='open'"
        ).fetchone()[0]
        total_calls = conn.execute("SELECT COUNT(*) FROM call_logs").fetchone()[0]
        revenue_row = conn.execute(
            "SELECT COALESCE(SUM(total_amount), 0) FROM bookings WHERE status IN ('confirmed', 'checked_in', 'checked_out')"
        ).fetchone()[0]
        service_rev = conn.execute(
            "SELECT COALESCE(SUM(amount), 0) FROM service_requests WHERE status != 'cancelled'"
        ).fetchone()[0]
    return {
        "total_rooms": total_rooms,
        "available_rooms": available_rooms,
        "occupied_rooms": occupied_rooms,
        "cleaning_rooms": cleaning_rooms,
        "active_bookings": active_bookings,
        "today_checkins": today_checkins,
        "pending_requests": pending_requests,
        "open_escalations": open_escalations,
        "total_calls": total_calls,
        "projected_revenue": round(float(revenue_row) + float(service_rev), 2),
    }


def save_call_log(
    call_id: str,
    channel: str,
    caller_ref: str = "",
    room_no: str = "",
    status: str = "active",
    transcript: list[dict[str, Any]] | None = None,
    actions: list[dict[str, Any]] | None = None,
    summary: str = "",
    duration_sec: int = 0,
    started_at: str | None = None,
    ended_at: str = "",
) -> None:
    ts = started_at or now_iso()
    with get_conn() as conn:
        existing = conn.execute("SELECT id FROM call_logs WHERE call_id=?", (call_id,)).fetchone()
        if existing:
            conn.execute(
                """UPDATE call_logs
                   SET status=?, transcript_json=?, actions_json=?, summary=?,
                       duration_sec=?, ended_at=?, room_no=COALESCE(NULLIF(?, ''), room_no)
                   WHERE call_id=?""",
                (
                    status,
                    json.dumps(transcript or [], ensure_ascii=False),
                    json.dumps(actions or [], ensure_ascii=False),
                    summary,
                    duration_sec,
                    ended_at,
                    room_no,
                    call_id,
                ),
            )
        else:
            conn.execute(
                """INSERT INTO call_logs
                   (call_id, channel, caller_ref, room_no, status, transcript_json,
                    actions_json, summary, duration_sec, started_at, ended_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    call_id,
                    channel,
                    caller_ref,
                    room_no,
                    status,
                    json.dumps(transcript or [], ensure_ascii=False),
                    json.dumps(actions or [], ensure_ascii=False),
                    summary,
                    duration_sec,
                    ts,
                    ended_at,
                ),
            )
