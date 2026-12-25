"""End-to-end automated tests for Aarohi AI Hotel Receptionist."""

from __future__ import annotations

import os
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend import config, database, main, telephony, tools
from backend.qr_utils import generate_qr_svg


@pytest.fixture(autouse=True)
def temp_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    test_db = tmp_path / "test_hotel.db"
    monkeypatch.setattr(database, "DB_PATH", test_db)
    monkeypatch.setattr(config, "DB_PATH", test_db)
    database.init_db()
    yield test_db


def test_hotel_info_and_availability():
    info = tools.get_hotel_info()
    assert info["ok"] is True
    assert info["room_categories"]

    ci = (date.today() + timedelta(days=10)).isoformat()
    co = (date.today() + timedelta(days=12)).isoformat()
    avail = tools.check_availability(check_in=ci, check_out=co, room_type="Deluxe", guests=2)
    assert avail["ok"] is True
    assert avail["available"] is True
    assert avail["nights"] == 2
    assert avail["categories"][0]["total_with_gst"] > avail["categories"][0]["subtotal"]


def test_booking_modify_lookup_cancel_flow():
    ci = (date.today() + timedelta(days=15)).isoformat()
    co = (date.today() + timedelta(days=17)).isoformat()
    created = tools.book_room(
        guest_name="Rohan Mehta",
        guest_phone="9876501234",
        room_type="Standard",
        check_in=ci,
        check_out=co,
        guests=2,
    )
    assert created["ok"] is True
    bid = created["booking"]["booking_id"]
    assert bid.startswith("GH-")

    found = tools.lookup_booking("9876501234")
    assert found["found"] is True
    assert any(b["booking_id"] == bid for b in found["bookings"])

    new_co = (date.today() + timedelta(days=18)).isoformat()
    mod = tools.modify_booking(booking_id=bid, new_check_out=new_co)
    assert mod["ok"] is True
    assert mod["booking"]["nights"] == 3

    cancelled = tools.cancel_booking(booking_id=bid, reason="Plan changed")
    assert cancelled["ok"] is True
    assert cancelled["booking"]["status"] == "cancelled"
    assert "Free cancellation" in cancelled["cancellation_note"]


def test_room_service_hinglish_water_and_bill():
    # Hinglish alias: "2 bottle paani"
    res = tools.create_service_request(
        room_no="204",
        request_type="room_service",
        items=[{"item": "botel paani", "qty": 2}],
    )
    assert res["ok"] is True
    assert "Water Bottle" in res["ticket"]["summary"]
    assert res["ticket"]["amount"] == 0

    # Paid item: Masala Chai x2 = ₹120
    chai = tools.create_service_request(
        room_no="204",
        request_type="room_service",
        items=[{"item": "chai", "qty": 2}],
    )
    assert chai["ok"] is True
    assert chai["ticket"]["amount"] == 120

    status = tools.get_service_status(room_no="204")
    assert status["ok"] is True
    assert len(status["requests"]) >= 2

    bill = tools.get_room_bill("204")
    assert bill["ok"] is True
    assert bill["service_charges"] >= 120
    assert bill["grand_total"] >= bill["room_charges_with_gst"] + 120


def test_invalid_room_service_rejected():
    res = tools.create_service_request(room_no="999", request_description="2 water bottles")
    assert res["ok"] is False


def test_ulaw_codec_and_resampler_roundtrip():
    import struct

    # 160 samples of a simple sine-like triangle wave
    samples = [int(12000 * ((i % 20) / 10 - 1)) for i in range(160)]
    ulaw = telephony.pcm16_to_ulaw(samples)
    assert len(ulaw) == 160
    decoded = telephony.ulaw_to_pcm16(ulaw)
    assert len(decoded) == 160
    # G.711 µ-law is lossy but preserves direction and approximate amplitude
    assert abs(decoded[5] - samples[5]) < 1500

    pcm16k = telephony.ulaw8k_to_pcm16k_bytes(ulaw)
    assert len(pcm16k) == 160 * 2 * 2  # 320 int16 samples -> 640 bytes
    pcm24k = struct.pack("<240h", *([1000] * 240))
    ulaw_out = telephony.pcm24k_bytes_to_ulaw8k(pcm24k)
    assert len(ulaw_out) == 80


def test_qr_svg_generation():
    svg = generate_qr_svg("http://localhost:8000/room/204")
    assert "<svg" in svg and "</svg>" in svg


def test_fastapi_routes_end_to_end():
    with TestClient(main.app) as client:
        assert client.get("/").status_code == 200
        assert client.get("/dashboard").status_code == 200
        assert client.get("/room/204").status_code == 200
        assert client.get("/api/health").json()["ok"] is True
        assert client.get("/api/rooms").json()["ok"] is True
        assert len(client.get("/api/rooms").json()["rooms"]) == 12
        assert client.get("/api/rooms/204/qr").headers["content-type"].startswith("image/svg+xml")

        # Telephony webhooks return valid XML
        tw = client.post("/api/telephony/twilio/voice")
        assert tw.status_code == 200 and "<Stream" in tw.text
        pl = client.post("/api/telephony/plivo/answer")
        assert pl.status_code == 200 and "<Stream" in pl.text

        # Demo chat works even with no API key
        chat = client.post("/api/chat", json={"message": "Room 204 mein 2 bottle paani bhej do"})
        assert chat.status_code == 200
        data = chat.json()
        assert data["ok"] is True
        assert "SR-" in data["reply"]

        # Settings mask secrets properly
        put = client.put("/api/settings", json={"hotel_name": "Royal Palace Test", "gemini_api_key": "AIzaTESTSECRET1234"})
        assert put.status_code == 200
        view = put.json()["settings"]
        assert view["hotel_name"] == "Royal Palace Test"
        assert view["gemini_api_key"] == ""
        assert view["gemini_api_key_set"] is True
        assert "TESTSECRET" not in view["gemini_api_key_masked"]

        # Escalation create & resolve
        esc = client.post("/api/escalations", json={"room_no": "204", "reason": "Guest wants manager", "urgency": "high"})
        assert esc.status_code == 200
        eid = esc.json()["escalation"]["id"]
        resolved = client.post(f"/api/escalations/{eid}/resolve")
        assert resolved.status_code == 200
        assert resolved.json()["escalation"]["status"] == "resolved"
