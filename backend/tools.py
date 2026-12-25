"""Complete A-to-Z Hotel Receptionist tools (used by Gemini Live, Chat Fallback, and REST APIs)."""

from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta
from typing import Any

from .database import (
    generate_booking_id,
    generate_ticket_no,
    get_conn,
    get_settings,
    now_iso,
    row_to_dict,
    rows_to_list,
    today_str,
)
from .notifier import fire_and_forget_event


def _parse_date(raw: str | None, fallback: date | None = None) -> date | None:
    if not raw:
        return fallback
    s = str(raw).strip().lower()
    today = date.today()
    if s in {"today", "aaj", "abhi"}:
        return today
    if s in {"tomorrow", "kal"}:
        return today + timedelta(days=1)
    if s in {"day after tomorrow", "parso"}:
        return today + timedelta(days=2)
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%Y/%m/%d", "%d %b %Y", "%d %B %Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return fallback


def _normalize_phone(phone: str | None) -> str:
    if not phone:
        return ""
    digits = re.sub(r"\D+", "", str(phone))
    return digits[-10:] if len(digits) > 10 else digits


def _find_menu_item(conn, query: str) -> dict[str, Any] | None:
    q = query.strip().lower()
    if not q:
        return None
    rows = rows_to_list(conn.execute("SELECT * FROM menu_items WHERE available=1").fetchall())
    # Exact or substring name match
    for r in rows:
        if q == r["name"].lower() or q in r["name"].lower() or r["name"].lower() in q:
            return r
    # Alias match (handles Hinglish: paani, botel, tauliya, safai, chai, etc.)
    best = None
    best_score = 0
    q_words = set(re.findall(r"[a-z0-9]+", q))
    for r in rows:
        aliases = [a.strip().lower() for a in (r.get("aliases") or "").split(",") if a.strip()]
        for a in aliases:
            if a in q or q in a:
                score = len(a) + 5
                if score > best_score:
                    best = r
                    best_score = score
        name_words = set(re.findall(r"[a-z0-9]+", r["name"].lower()))
        overlap = len(q_words & name_words)
        if overlap > 0 and overlap > best_score:
            best = r
            best_score = overlap
    return best


def _available_rooms_for_dates(
    conn, check_in: str, check_out: str, room_type: str | None = None, guests: int = 1, exclude_booking_id: str | None = None
) -> list[dict[str, Any]]:
    params: list[Any] = [check_out, check_in]
    exclude_sql = ""
    if exclude_booking_id:
        exclude_sql = "AND b.booking_id != ?"
        params.append(exclude_booking_id)

    booked_rows = conn.execute(
        f"""SELECT DISTINCT b.room_no FROM bookings b
            WHERE b.status IN ('confirmed', 'checked_in')
              AND b.check_in < ? AND b.check_out > ?
              {exclude_sql}""",
        params,
    ).fetchall()
    booked_set = {r["room_no"] for r in booked_rows}

    sql = "SELECT * FROM rooms WHERE status != 'maintenance' AND max_guests >= ?"
    r_params: list[Any] = [max(1, int(guests or 1))]
    if room_type and room_type.strip().lower() not in {"any", "all", "koi bhi", ""}:
        sql += " AND LOWER(room_type) LIKE ?"
        r_params.append(f"%{room_type.strip().lower()}%")
    sql += " ORDER BY price_per_night ASC, room_no ASC"

    rooms = rows_to_list(conn.execute(sql, r_params).fetchall())
    available = [r for r in rooms if r["room_no"] not in booked_set]
    return available


# =====================================================================
# PUBLIC HOTEL TOOL FUNCTIONS
# =====================================================================

def get_hotel_info() -> dict[str, Any]:
    """Return hotel address, timings, WiFi details, policies, and room categories."""
    s = get_settings()
    with get_conn() as conn:
        cats = rows_to_list(
            conn.execute(
                """SELECT room_type, MIN(price_per_night) AS price_per_night,
                          MAX(max_guests) AS max_guests, COUNT(*) AS total_rooms,
                          GROUP_CONCAT(DISTINCT bed_type) AS bed_types
                   FROM rooms GROUP BY room_type ORDER BY price_per_night ASC"""
            ).fetchall()
        )
    return {
        "ok": True,
        "hotel_name": s["hotel_name"],
        "city": s["hotel_city"],
        "address": s["hotel_address"],
        "phone": s["hotel_phone"],
        "check_in_time": s["check_in_time"],
        "check_out_time": s["check_out_time"],
        "wifi_name": s["wifi_name"],
        "wifi_password": s["wifi_password"],
        "gst_percent": float(s["gst_percent"] or 12),
        "cancellation_policy": s["cancellation_policy"],
        "extra_info": s["custom_instructions"],
        "room_categories": cats,
    }


def check_availability(
    check_in: str = "",
    check_out: str = "",
    room_type: str = "",
    guests: int = 1,
) -> dict[str, Any]:
    """Check available rooms and exact pricing for the requested dates."""
    s = get_settings()
    gst_pct = float(s.get("gst_percent") or 12)
    ci = _parse_date(check_in, date.today())
    co = _parse_date(check_out, (ci or date.today()) + timedelta(days=1))
    if not ci or not co or co <= ci:
        co = (ci or date.today()) + timedelta(days=1)
    nights = (co - ci).days

    with get_conn() as conn:
        avail = _available_rooms_for_dates(conn, ci.isoformat(), co.isoformat(), room_type, guests)

    grouped: dict[str, dict[str, Any]] = {}
    for r in avail:
        rt = r["room_type"]
        if rt not in grouped:
            sub = r["price_per_night"] * nights
            gst = round(sub * gst_pct / 100, 2)
            grouped[rt] = {
                "room_type": rt,
                "available_count": 0,
                "sample_rooms": [],
                "max_guests": r["max_guests"],
                "bed_type": r["bed_type"],
                "amenities": r["amenities"],
                "price_per_night": r["price_per_night"],
                "nights": nights,
                "subtotal": sub,
                "gst_percent": gst_pct,
                "gst_amount": gst,
                "total_with_gst": round(sub + gst, 2),
            }
        grouped[rt]["available_count"] += 1
        grouped[rt]["sample_rooms"].append(r["room_no"])

    return {
        "ok": True,
        "available": len(avail) > 0,
        "check_in": ci.isoformat(),
        "check_out": co.isoformat(),
        "nights": nights,
        "guests": int(guests or 1),
        "total_available_rooms": len(avail),
        "categories": list(grouped.values()),
    }


def book_room(
    guest_name: str,
    guest_phone: str,
    room_type: str = "Deluxe",
    check_in: str = "",
    check_out: str = "",
    guests: int = 1,
    guest_email: str = "",
    special_requests: str = "",
    source: str = "ai_call",
) -> dict[str, Any]:
    """Create a real room reservation in SQLite and notify hotel staff."""
    if not guest_name or not str(guest_name).strip():
        return {"ok": False, "error": "Guest name zaroori hai booking ke liye."}
    phone_clean = str(guest_phone or "").strip()
    if len(_normalize_phone(phone_clean)) < 7:
        return {"ok": False, "error": "Valid mobile number zaroori hai booking confirm karne ke liye."}

    s = get_settings()
    gst_pct = float(s.get("gst_percent") or 12)
    ci = _parse_date(check_in, date.today())
    co = _parse_date(check_out, (ci or date.today()) + timedelta(days=1))
    if not ci or not co or co <= ci:
        return {"ok": False, "error": "Check-out date check-in date ke baad honi chahiye."}
    nights = (co - ci).days

    with get_conn() as conn:
        avail = _available_rooms_for_dates(conn, ci.isoformat(), co.isoformat(), room_type, guests)
        if not avail:
            alt = _available_rooms_for_dates(conn, ci.isoformat(), co.isoformat(), "", guests)
            alt_types = sorted({r["room_type"] for r in alt})
            return {
                "ok": False,
                "error": f"Is date par {room_type} room available nahi hai.",
                "alternative_room_types": alt_types,
            }
        chosen = avail[0]
        subtotal = round(float(chosen["price_per_night"]) * nights, 2)
        gst = round(subtotal * gst_pct / 100, 2)
        total = round(subtotal + gst, 2)

        booking_id = generate_booking_id()
        while conn.execute("SELECT 1 FROM bookings WHERE booking_id=?", (booking_id,)).fetchone():
            booking_id = generate_booking_id()

        ts = now_iso()
        conn.execute(
            """INSERT INTO bookings
               (booking_id, guest_name, guest_phone, guest_email, room_no, room_type,
                check_in, check_out, nights, guests, price_per_night, room_subtotal,
                gst_amount, total_amount, status, special_requests, source,
                cancellation_note, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'confirmed', ?, ?, '', ?, ?)""",
            (
                booking_id,
                guest_name.strip(),
                phone_clean,
                guest_email.strip(),
                chosen["room_no"],
                chosen["room_type"],
                ci.isoformat(),
                co.isoformat(),
                nights,
                int(guests or 1),
                chosen["price_per_night"],
                subtotal,
                gst,
                total,
                special_requests.strip(),
                source,
                ts,
                ts,
            ),
        )
        booking = row_to_dict(conn.execute("SELECT * FROM bookings WHERE booking_id=?", (booking_id,)).fetchone())

    tg = (
        f"🛎️ <b>New Booking Confirmed!</b>\n"
        f"ID: <code>{booking_id}</code>\n"
        f"Guest: {guest_name.strip()} ({phone_clean})\n"
        f"Room: {chosen['room_no']} ({chosen['room_type']})\n"
        f"Dates: {ci.isoformat()} → {co.isoformat()} ({nights} nights)\n"
        f"Total: ₹{total:,.0f} (incl. GST)"
    )
    fire_and_forget_event("booking_created", booking or {}, tg)
    return {"ok": True, "booking": booking}


def lookup_booking(query: str) -> dict[str, Any]:
    """Find booking(s) by Booking ID, phone number, guest name, or room number."""
    q = str(query or "").strip()
    if not q:
        return {"ok": False, "error": "Booking ID, phone number, ya naam batayein."}
    norm_phone = _normalize_phone(q)
    with get_conn() as conn:
        rows = conn.execute(
            """SELECT * FROM bookings
               WHERE UPPER(booking_id) = UPPER(?)
                  OR room_no = ?
                  OR LOWER(guest_name) LIKE ?
                  OR (? != '' AND REPLACE(REPLACE(REPLACE(guest_phone, ' ', ''), '-', ''), '+91', '') LIKE ?)
               ORDER BY created_at DESC LIMIT 5""",
            (q, q, f"%{q.lower()}%", norm_phone, f"%{norm_phone}%"),
        ).fetchall()
    matches = rows_to_list(rows)
    return {"ok": True, "found": len(matches) > 0, "bookings": matches}


def modify_booking(
    booking_id: str,
    new_check_in: str = "",
    new_check_out: str = "",
    new_guests: int = 0,
    new_room_type: str = "",
    special_requests: str = "",
) -> dict[str, Any]:
    """Modify dates, guest count, room type, or special requests for an existing booking."""
    bid = str(booking_id or "").strip().upper()
    with get_conn() as conn:
        existing = row_to_dict(
            conn.execute("SELECT * FROM bookings WHERE UPPER(booking_id)=?", (bid,)).fetchone()
        )
        if not existing:
            return {"ok": False, "error": f"Booking ID {bid} nahi mili."}
        if existing["status"] in ("cancelled", "checked_out"):
            return {"ok": False, "error": f"Ye booking already {existing['status']} hai."}

        s = get_settings()
        gst_pct = float(s.get("gst_percent") or 12)
        ci = _parse_date(new_check_in, _parse_date(existing["check_in"]))
        co = _parse_date(new_check_out, _parse_date(existing["check_out"]))
        if not ci or not co or co <= ci:
            return {"ok": False, "error": "New check-out date check-in ke baad honi chahiye."}
        nights = (co - ci).days
        guests = int(new_guests) if new_guests and int(new_guests) > 0 else existing["guests"]
        target_type = new_room_type.strip() if new_room_type.strip() else existing["room_type"]

        # Check if current room stays free or pick another room of requested type
        room_no = existing["room_no"]
        price = existing["price_per_night"]
        room_type_final = existing["room_type"]

        avail = _available_rooms_for_dates(
            conn, ci.isoformat(), co.isoformat(), target_type, guests, exclude_booking_id=bid
        )
        keep_same = any(r["room_no"] == room_no for r in avail)
        if not keep_same:
            if not avail:
                return {"ok": False, "error": f"New dates ({ci} to {co}) par {target_type} room available nahi hai."}
            room_no = avail[0]["room_no"]
            room_type_final = avail[0]["room_type"]
            price = avail[0]["price_per_night"]

        subtotal = round(float(price) * nights, 2)
        gst = round(subtotal * gst_pct / 100, 2)
        total = round(subtotal + gst, 2)
        spec = existing["special_requests"]
        if special_requests.strip():
            spec = f"{spec}; {special_requests.strip()}".strip("; ")

        conn.execute(
            """UPDATE bookings
               SET room_no=?, room_type=?, check_in=?, check_out=?, nights=?, guests=?,
                   price_per_night=?, room_subtotal=?, gst_amount=?, total_amount=?,
                   special_requests=?, updated_at=?
               WHERE booking_id=?""",
            (room_no, room_type_final, ci.isoformat(), co.isoformat(), nights, guests, price, subtotal, gst, total, spec, now_iso(), bid),
        )
        updated = row_to_dict(conn.execute("SELECT * FROM bookings WHERE booking_id=?", (bid,)).fetchone())

    tg = (
        f"✏️ <b>Booking Modified</b>\n"
        f"ID: <code>{bid}</code> | Room: {room_no}\n"
        f"Dates: {ci.isoformat()} → {co.isoformat()} ({nights} nights)\n"
        f"New Total: ₹{total:,.0f}"
    )
    fire_and_forget_event("booking_updated", updated or {}, tg)
    return {"ok": True, "booking": updated}


def cancel_booking(booking_id: str = "", guest_phone: str = "", reason: str = "") -> dict[str, Any]:
    """Cancel a room booking by Booking ID or guest phone number."""
    with get_conn() as conn:
        existing = None
        if booking_id and booking_id.strip():
            existing = row_to_dict(
                conn.execute("SELECT * FROM bookings WHERE UPPER(booking_id)=?", (booking_id.strip().upper(),)).fetchone()
            )
        if not existing and guest_phone and guest_phone.strip():
            norm = _normalize_phone(guest_phone)
            existing = row_to_dict(
                conn.execute(
                    """SELECT * FROM bookings
                       WHERE status IN ('confirmed', 'checked_in')
                         AND REPLACE(REPLACE(REPLACE(guest_phone, ' ', ''), '-', ''), '+91', '') LIKE ?
                       ORDER BY created_at DESC LIMIT 1""",
                    (f"%{norm}%",),
                ).fetchone()
            )
        if not existing:
            return {"ok": False, "error": "Is ID ya phone number se koi active booking nahi mili."}
        if existing["status"] == "cancelled":
            return {"ok": False, "error": f"Booking {existing['booking_id']} pehle se cancel hai."}
        if existing["status"] == "checked_out":
            return {"ok": False, "error": f"Booking {existing['booking_id']} already check-out ho chuki hai."}

        # Simple cancellation policy note
        ci = _parse_date(existing["check_in"], date.today())
        days_left = (ci - date.today()).days if ci else 0
        if days_left >= 1:
            policy_note = "Free cancellation eligible — 100% refund (5-7 working days)."
        else:
            policy_note = "Same-day cancellation — policy ke hisaab se 1 night charge lagu ho sakta hai."

        note = f"{policy_note} Reason: {reason.strip()}" if reason.strip() else policy_note
        ts = now_iso()
        conn.execute(
            "UPDATE bookings SET status='cancelled', cancellation_note=?, updated_at=? WHERE booking_id=?",
            (note, ts, existing["booking_id"]),
        )
        # If guest had occupied room, set it to cleaning
        if existing["status"] == "checked_in":
            conn.execute("UPDATE rooms SET status='cleaning' WHERE room_no=?", (existing["room_no"],))

        updated = row_to_dict(
            conn.execute("SELECT * FROM bookings WHERE booking_id=?", (existing["booking_id"],)).fetchone()
        )

    tg = (
        f"❌ <b>Booking Cancelled</b>\n"
        f"ID: <code>{existing['booking_id']}</code>\n"
        f"Guest: {existing['guest_name']} (Room {existing['room_no']})\n"
        f"Note: {note}"
    )
    fire_and_forget_event("booking_cancelled", updated or {}, tg)
    return {"ok": True, "booking": updated, "cancellation_note": policy_note}


def get_menu(category: str = "") -> dict[str, Any]:
    """List room service food, beverages, and housekeeping items with prices."""
    with get_conn() as conn:
        if category and category.strip().lower() not in {"all", "sab", ""}:
            rows = conn.execute(
                "SELECT id, name, category, price, unit, description FROM menu_items WHERE available=1 AND LOWER(category) LIKE ? ORDER BY category, name",
                (f"%{category.strip().lower()}%",),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT id, name, category, price, unit, description FROM menu_items WHERE available=1 ORDER BY category, name"
            ).fetchall()
    return {"ok": True, "items": rows_to_list(rows)}


def create_service_request(
    room_no: str,
    request_description: str = "",
    items: list[dict[str, Any]] | None = None,
    request_type: str = "room_service",
    priority: str = "normal",
    notes: str = "",
    source: str = "ai_call",
) -> dict[str, Any]:
    """Create a room service / housekeeping / maintenance / special request ticket for a room.

    Example: Room 204 wants 2 water bottles -> items=[{"item": "Water Bottle", "qty": 2}]
    """
    rno = str(room_no or "").strip()
    if not rno:
        return {"ok": False, "error": "Room number batana zaroori hai taaki staff sahi room mein bhej sake."}

    if request_type not in {"room_service", "housekeeping", "maintenance", "special", "concierge"}:
        request_type = "room_service"
    if priority not in {"low", "normal", "urgent"}:
        priority = "normal"

    parsed_items: list[dict[str, Any]] = []
    total_amount = 0.0
    summary_parts: list[str] = []

    with get_conn() as conn:
        room = row_to_dict(conn.execute("SELECT * FROM rooms WHERE room_no=?", (rno,)).fetchone())
        if not room:
            return {"ok": False, "error": f"Room number {rno} hamare hotel mein nahi mila. Kripya sahi room number batayein."}

        guest_row = conn.execute(
            "SELECT guest_name FROM bookings WHERE room_no=? AND status='checked_in' ORDER BY created_at DESC LIMIT 1",
            (rno,),
        ).fetchone()
        guest_name = guest_row["guest_name"] if guest_row else ""

        if items:
            for entry in items:
                raw_name = str(entry.get("item") or entry.get("name") or "").strip()
                qty = max(1, int(entry.get("qty") or entry.get("quantity") or 1))
                if not raw_name:
                    continue
                match = _find_menu_item(conn, raw_name)
                if match:
                    line_price = float(match["price"])
                    line_total = round(line_price * qty, 2)
                    parsed_items.append(
                        {"name": match["name"], "qty": qty, "unit": match["unit"], "price": line_price, "total": line_total}
                    )
                    total_amount += line_total
                    summary_parts.append(f"{qty}x {match['name']}")
                else:
                    parsed_items.append({"name": raw_name, "qty": qty, "unit": "item", "price": 0, "total": 0})
                    summary_parts.append(f"{qty}x {raw_name}")
        elif request_description:
            match = _find_menu_item(conn, request_description)
            qty_match = re.search(r"\b(\d+)\b", request_description)
            qty = int(qty_match.group(1)) if qty_match else 1
            if match and request_type in ("room_service", "housekeeping"):
                line_total = round(float(match["price"]) * qty, 2)
                parsed_items.append(
                    {"name": match["name"], "qty": qty, "unit": match["unit"], "price": float(match["price"]), "total": line_total}
                )
                total_amount += line_total
                summary_parts.append(f"{qty}x {match['name']}")
            else:
                summary_parts.append(request_description.strip())

        summary = ", ".join(summary_parts) if summary_parts else (request_description.strip() or "Guest Service Request")
        ticket_no = generate_ticket_no()
        while conn.execute("SELECT 1 FROM service_requests WHERE ticket_no=?", (ticket_no,)).fetchone():
            ticket_no = generate_ticket_no()

        ts = now_iso()
        conn.execute(
            """INSERT INTO service_requests
               (ticket_no, room_no, guest_name, request_type, items_json, summary, notes,
                amount, priority, status, source, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?)""",
            (
                ticket_no,
                rno,
                guest_name,
                request_type,
                json.dumps(parsed_items, ensure_ascii=False),
                summary,
                notes.strip(),
                round(total_amount, 2),
                priority,
                source,
                ts,
                ts,
            ),
        )
        ticket = row_to_dict(conn.execute("SELECT * FROM service_requests WHERE ticket_no=?", (ticket_no,)).fetchone())
        if ticket:
            ticket["items"] = parsed_items

    icon = {"room_service": "🍽️", "housekeeping": "🧹", "maintenance": "🔧", "special": "⭐", "concierge": "🚕"}.get(
        request_type, "🛎️"
    )
    tg = (
        f"{icon} <b>New {request_type.replace('_', ' ').title()} — Room {rno}</b>\n"
        f"Ticket: <code>{ticket_no}</code> | Priority: {priority.upper()}\n"
        f"Request: {summary}\n"
        + (f"Notes: {notes}\n" if notes else "")
        + (f"Amount: ₹{total_amount:,.0f}" if total_amount > 0 else "Complimentary / No extra charge")
    )
    fire_and_forget_event("service_created", ticket or {}, tg)
    return {
        "ok": True,
        "ticket": ticket,
        "estimated_minutes": 10 if request_type in ("room_service", "housekeeping") else 15,
    }


def get_service_status(room_no: str = "", ticket_no: str = "") -> dict[str, Any]:
    """Check current status of room service or housekeeping requests."""
    with get_conn() as conn:
        if ticket_no and ticket_no.strip():
            rows = conn.execute(
                "SELECT * FROM service_requests WHERE UPPER(ticket_no)=?", (ticket_no.strip().upper(),)
            ).fetchall()
        elif room_no and room_no.strip():
            rows = conn.execute(
                "SELECT * FROM service_requests WHERE room_no=? ORDER BY created_at DESC LIMIT 8",
                (room_no.strip(),),
            ).fetchall()
        else:
            return {"ok": False, "error": "Room number ya ticket number batayein."}
    items = rows_to_list(rows)
    for it in items:
        try:
            it["items"] = json.loads(it.get("items_json") or "[]")
        except Exception:
            it["items"] = []
    return {"ok": True, "requests": items}


def get_room_bill(room_no: str) -> dict[str, Any]:
    """Calculate total current bill for a room including room tariff, GST, and room service orders."""
    rno = str(room_no or "").strip()
    if not rno:
        return {"ok": False, "error": "Room number zaroori hai."}
    with get_conn() as conn:
        booking = row_to_dict(
            conn.execute(
                "SELECT * FROM bookings WHERE room_no=? AND status IN ('checked_in', 'confirmed') ORDER BY created_at DESC LIMIT 1",
                (rno,),
            ).fetchone()
        )
        services = rows_to_list(
            conn.execute(
                "SELECT ticket_no, summary, amount, status, created_at FROM service_requests WHERE room_no=? AND status!='cancelled' AND amount>0",
                (rno,),
            ).fetchall()
        )
    room_total = float(booking["total_amount"]) if booking else 0.0
    service_total = round(sum(float(x["amount"]) for x in services), 2)
    grand_total = round(room_total + service_total, 2)
    return {
        "ok": True,
        "room_no": rno,
        "guest_name": booking["guest_name"] if booking else "",
        "booking_id": booking["booking_id"] if booking else "",
        "room_charges_with_gst": room_total,
        "service_items": services,
        "service_charges": service_total,
        "grand_total": grand_total,
    }


def transfer_to_human(
    reason: str,
    room_no: str = "",
    caller_name: str = "",
    caller_phone: str = "",
    urgency: str = "high",
    call_id: str = "",
) -> dict[str, Any]:
    """Escalate the call to human reception manager immediately."""
    ts = now_iso()
    with get_conn() as conn:
        cur = conn.execute(
            """INSERT INTO escalations (room_no, caller_name, caller_phone, reason, urgency, status, call_id, created_at)
               VALUES (?, ?, ?, ?, ?, 'open', ?, ?)""",
            (room_no.strip(), caller_name.strip(), caller_phone.strip(), reason.strip(), urgency, call_id, ts),
        )
        esc = row_to_dict(conn.execute("SELECT * FROM escalations WHERE id=?", (cur.lastrowid,)).fetchone())

    tg = (
        f"🚨 <b>HUMAN TRANSFER REQUESTED ({urgency.upper()})</b>\n"
        + (f"Room: {room_no}\n" if room_no else "")
        + (f"Caller: {caller_name} {caller_phone}\n" if (caller_name or caller_phone) else "")
        + f"Reason: {reason}"
    )
    fire_and_forget_event("escalation_created", esc or {}, tg)
    return {
        "ok": True,
        "escalation": esc,
        "message": "Front desk manager ko alert bhej diya gaya hai, wo turant connect kar rahe hain.",
    }


# =====================================================================
# TOOL REGISTRY & GEMINI FUNCTION DECLARATIONS
# =====================================================================

TOOL_DISPATCH: dict[str, Any] = {
    "get_hotel_info": get_hotel_info,
    "check_availability": check_availability,
    "book_room": book_room,
    "lookup_booking": lookup_booking,
    "modify_booking": modify_booking,
    "cancel_booking": cancel_booking,
    "get_menu": get_menu,
    "create_service_request": create_service_request,
    "get_service_status": get_service_status,
    "get_room_bill": get_room_bill,
    "transfer_to_human": transfer_to_human,
}


GEMINI_FUNCTION_DECLARATIONS: list[dict[str, Any]] = [
    {
        "name": "get_hotel_info",
        "description": "Get hotel address, check-in/out timings, WiFi password, amenities, room categories, and cancellation policy.",
        "parameters": {"type": "OBJECT", "properties": {}},
    },
    {
        "name": "check_availability",
        "description": "Check available rooms and exact prices (including GST) for given check-in/check-out dates.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "check_in": {"type": "STRING", "description": "Check-in date in YYYY-MM-DD format (or 'today'/'tomorrow')."},
                "check_out": {"type": "STRING", "description": "Check-out date in YYYY-MM-DD format."},
                "room_type": {"type": "STRING", "description": "Optional room type: Standard, Deluxe, Family, or Executive Suite."},
                "guests": {"type": "INTEGER", "description": "Number of guests."},
            },
        },
    },
    {
        "name": "book_room",
        "description": "Book and confirm a hotel room in the database. Always confirm guest name, phone, dates, and room type before calling.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "guest_name": {"type": "STRING", "description": "Full name of the guest."},
                "guest_phone": {"type": "STRING", "description": "Guest mobile number (10 digits)."},
                "room_type": {"type": "STRING", "description": "Standard, Deluxe, Family, or Executive Suite."},
                "check_in": {"type": "STRING", "description": "Check-in date YYYY-MM-DD."},
                "check_out": {"type": "STRING", "description": "Check-out date YYYY-MM-DD."},
                "guests": {"type": "INTEGER", "description": "Number of guests."},
                "guest_email": {"type": "STRING", "description": "Optional email address."},
                "special_requests": {"type": "STRING", "description": "Optional special requests (early check-in, high floor, etc.)."},
            },
            "required": ["guest_name", "guest_phone", "check_in", "check_out"],
        },
    },
    {
        "name": "lookup_booking",
        "description": "Search an existing booking using Booking ID (e.g. GH-2026-XXXX), guest phone number, name, or room number.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "query": {"type": "STRING", "description": "Booking ID, phone number, guest name, or room number."},
            },
            "required": ["query"],
        },
    },
    {
        "name": "modify_booking",
        "description": "Modify an existing booking's dates, guest count, room type, or special requests.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "booking_id": {"type": "STRING", "description": "Booking ID to modify."},
                "new_check_in": {"type": "STRING", "description": "New check-in date YYYY-MM-DD if changing."},
                "new_check_out": {"type": "STRING", "description": "New check-out date YYYY-MM-DD if changing."},
                "new_guests": {"type": "INTEGER", "description": "New number of guests if changing."},
                "new_room_type": {"type": "STRING", "description": "New room type if upgrading/changing."},
                "special_requests": {"type": "STRING", "description": "Additional special request notes."},
            },
            "required": ["booking_id"],
        },
    },
    {
        "name": "cancel_booking",
        "description": "Cancel an existing booking by Booking ID or guest phone number. Confirm clearly with guest before calling.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "booking_id": {"type": "STRING", "description": "Booking ID to cancel."},
                "guest_phone": {"type": "STRING", "description": "Guest phone number if Booking ID is not known."},
                "reason": {"type": "STRING", "description": "Optional reason for cancellation."},
            },
        },
    },
    {
        "name": "get_menu",
        "description": "Get room service food, beverages (water, chai, coffee), and housekeeping menu with prices.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "category": {"type": "STRING", "description": "Optional category: Beverages, Food, or Housekeeping."},
            },
        },
    },
    {
        "name": "create_service_request",
        "description": "Create an in-room request ticket for water bottles, food orders, towels, blankets, cleaning, AC/plumbing repair, wake-up call, or cab pickup.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "room_no": {"type": "STRING", "description": "Guest's room number (e.g. '204')."},
                "request_type": {
                    "type": "STRING",
                    "description": "One of: room_service, housekeeping, maintenance, special, concierge.",
                },
                "request_description": {"type": "STRING", "description": "Clear short description if not using items array (e.g. 'AC not cooling' or 'Wake up call at 6 AM')."},
                "items": {
                    "type": "ARRAY",
                    "description": "List of requested items with quantities, e.g. [{'item': 'Water Bottle', 'qty': 2}].",
                    "items": {
                        "type": "OBJECT",
                        "properties": {
                            "item": {"type": "STRING"},
                            "qty": {"type": "INTEGER"},
                        },
                        "required": ["item", "qty"],
                    },
                },
                "priority": {"type": "STRING", "description": "low, normal, or urgent."},
                "notes": {"type": "STRING", "description": "Extra instructions (e.g. 'less sugar', 'send cold water')."},
            },
            "required": ["room_no"],
        },
    },
    {
        "name": "get_service_status",
        "description": "Check status of a guest's room service or housekeeping request.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "room_no": {"type": "STRING", "description": "Room number."},
                "ticket_no": {"type": "STRING", "description": "Optional ticket number like SR-1001."},
            },
        },
    },
    {
        "name": "get_room_bill",
        "description": "Calculate current room bill including GST and room service charges.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "room_no": {"type": "STRING", "description": "Guest room number."},
            },
            "required": ["room_no"],
        },
    },
    {
        "name": "transfer_to_human",
        "description": "Alert human front desk manager immediately for emergencies, complaints, refunds, or requests the AI cannot resolve.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "reason": {"type": "STRING", "description": "Why human staff is needed."},
                "room_no": {"type": "STRING", "description": "Room number if applicable."},
                "caller_name": {"type": "STRING", "description": "Caller's name if known."},
                "caller_phone": {"type": "STRING", "description": "Caller's phone if known."},
                "urgency": {"type": "STRING", "description": "normal, high, or critical."},
            },
            "required": ["reason"],
        },
    },
]


def execute_tool(name: str, args: dict[str, Any] | None = None, context: dict[str, Any] | None = None) -> dict[str, Any]:
    """Execute a hotel tool safely and inject call context (like known room_no or source)."""
    fn = TOOL_DISPATCH.get(name)
    if not fn:
        return {"ok": False, "error": f"Unknown tool: {name}"}

    safe_args = dict(args or {})
    ctx = context or {}

    # Auto-fill known room_no if guest is calling from Room QR Intercom
    if ctx.get("room_no") and name in {"create_service_request", "get_service_status", "get_room_bill", "transfer_to_human"}:
        if not safe_args.get("room_no"):
            safe_args["room_no"] = str(ctx["room_no"])

    if name in {"book_room", "create_service_request"} and ctx.get("channel"):
        safe_args.setdefault("source", ctx["channel"])
    if name == "transfer_to_human" and ctx.get("call_id"):
        safe_args.setdefault("call_id", ctx["call_id"])

    try:
        return fn(**safe_args)
    except TypeError as exc:
        return {"ok": False, "error": f"Invalid arguments for {name}: {exc}"}
    except Exception as exc:
        return {"ok": False, "error": f"Tool error in {name}: {exc}"}
