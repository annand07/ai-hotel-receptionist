# Aarohi — AI Hotel Receptionist

A full-stack, real-time **AI Hotel Receptionist** powered by the **Google Gemini Live API** and **LiveKit Cloud**. It speaks naturally in English, Hindi, or Hinglish over live voice calls and executes real hotel operations directly against a SQLite database.

---

## Features

- **Real-Time Voice Receptionist (Native Speech-to-Speech)** — Uses Google Gemini Live API (`enable_affective_dialog`, tuned natural pause detection, barge-in/interruption support) so conversations feel natural and responsive.
- **Room Availability & Tariff Quotes** — Checks date conflicts across room categories (`Standard`, `Deluxe`, `Family`, `Executive Suite`) and calculates nights + GST accurately.
- **Room Booking, Lookup, Modify & Cancel** — Generates booking IDs (`GH-2026-XXXX`), handles date/room upgrades, enforces cancellation policies, and syncs live to the dashboard.
- **In-Room Service & Housekeeping** — Handles requests such as *"Send 2 bottles of water to Room 204"*, tea, food orders, extra towels, room cleaning, AC repair, wake-up calls, and cab bookings (with English & Hinglish alias matching).
- **Live Room Billing** — Combines room charges, GST, and chargeable room-service tickets into a single checkout bill.
- **Human Escalation Alerts** — Logs urgent complaints or manager transfer requests immediately to the dashboard and optional Telegram alerts.
- **Free In-Room QR Intercom (PWA)** — Printable SVG QR codes for every room (`/room/{room_no}`). Guests scan and call reception over Wi-Fi at zero telecom cost with realistic ringback audio, Mute control, and 24 kHz HD voice.
- **Telephony Integrations** — Ready-to-use integrations for:
  - **LiveKit Cloud** (`+1` US phone number or third-party Indian SIP trunks) via `backend/livekit_worker.py`
  - **Twilio Voice** bidirectional media streams (`/api/telephony/twilio/voice`, `/api/telephony/twilio/ws`)
  - **Plivo** bidirectional audio streams (`/api/telephony/plivo/answer`, `/api/telephony/plivo/ws`)
  - **Exotel AgentStream** with `?sample-rate=16000` HD audio and 320-byte chunk alignment (`/api/telephony/exotel/ws`)
- **Live Operations Dashboard** (`/dashboard`) — Real-time WebSocket updates, audio chime alerts, room status grid, booking manager, service queue, call transcripts, menu CRUD, QR code generator, and browser-based settings.
- **Free Telegram Staff Alerts (Optional)** — Sends instant Telegram notifications for new bookings, cancellations, service tickets, and escalations.

---

## Tech Stack

- **Backend:** Python 3.12+, FastAPI, Uvicorn, WebSockets, SQLite (WAL mode)
- **Voice AI:** Google Gemini Live API (`google-genai`), LiveKit Agents (`livekit-agents[google]`)
- **Frontend:** Vanilla HTML, CSS, JavaScript (zero build step, PWA-ready with Web Audio PCM16 streaming)
- **Notifications & Utilities:** Telegram Bot API (`httpx`), SVG QR codes (`qrcode`)

---

## Quick Start (Windows)

### Option 1 — One-Click Launcher
Double-click **`start.bat`**. It automatically creates `.venv`, installs dependencies, copies `.env.example` to `.env` if missing, starts the FastAPI server, and opens `http://localhost:8000`.

### Option 2 — Manual Setup
```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
python run.py
```

Open in your browser:
- **Live Call Desk:** `http://localhost:8000/`
- **Staff Operations Dashboard:** `http://localhost:8000/dashboard`
- **Sample In-Room QR Intercom:** `http://localhost:8000/room/204`
- **API Documentation (Swagger):** `http://localhost:8000/docs`

---

## Configure Free Gemini Live Voice

1. Create a free API key in [Google AI Studio](https://aistudio.google.com/apikey).
2. Open **Dashboard → Settings & Phone** (`http://localhost:8000/dashboard#settings`).
3. Paste your **Google Gemini API Key**, select a voice (`Aoede`, `Kore`, `Leda`, `Zephyr`, `Puck`, `Charon`, or `Orus`), and click **Save Settings**.
4. Return to the **Live Call Desk** and click **Start Voice Call**.

> Even without a Gemini API key, the dashboard, REST APIs, QR codes, and a built-in demo chat fallback work out of the box.

---

## Phone Calling Setup

### A. Free Mobile / Room Intercom Calls (HTTPS via Cloudflare Tunnel)
Mobile browsers require HTTPS for microphone access:
```powershell
cloudflared tunnel --url http://localhost:8000
```
Open the generated `https://xxxx.trycloudflare.com/room/204` link on your phone (use **Add to Home screen** to install it as a standalone reception app).

### B. LiveKit Cloud (`+1` Phone Number or Indian SIP Trunk)
1. Install the optional LiveKit plugin:
   ```powershell
   pip install "livekit-agents[google]"
   ```
2. Create a project on [LiveKit Cloud](https://cloud.livekit.io/), copy `LIVEKIT_URL`, `LIVEKIT_API_KEY`, and `LIVEKIT_API_SECRET`, and save them in **Dashboard → Settings & Phone** (or `.env`).
3. In **LiveKit Cloud → Telephony → Dispatch Rules**, create an **Individual** inbound rule (`room_prefix`: `call-`) dispatching to agent name **`aarohi-receptionist`**.
4. Start the worker by double-clicking **`start_livekit.bat`** (or running `python -m backend.livekit_worker start`).

*Note: `backend/livekit_worker.py` includes single-threaded `soxr` FFT pre-warming to avoid the Windows `LSX_FFT_BR == NULL` assertion crash, disables background OpenTelemetry export to reduce audio jitter, and runs tool calls asynchronously.*

### C. Twilio / Plivo / Exotel Webhooks
Set your public HTTPS URL (Cloudflare Tunnel or ngrok) under **Dashboard → Settings & Phone → Public Base URL**, then configure:
- **Plivo Answer URL (`POST`):** `https://<your-url>/api/telephony/plivo/answer`
- **Twilio Voice Webhook (`POST`):** `https://<your-url>/api/telephony/twilio/voice`
- **Exotel AgentStream WebSocket:** `wss://<your-host>/api/telephony/exotel/ws?sample-rate=16000`

---

## Free Telegram Staff Alerts (Optional)

1. Message `@BotFather` on Telegram, run `/newbot`, and copy the **Bot Token**.
2. Add the bot to your staff group or chat and retrieve the **Chat ID**.
3. Save both in **Dashboard → Settings & Phone** and click **Send Test Alert**.

---

## Run Tests

```powershell
pytest -v
```

The test suite verifies hotel info and availability, full booking/lookup/modify/cancel flows, room-service alias matching and billing, invalid room rejection, pure-Python G.711 µ-law codec & resampling, SVG QR generation, and FastAPI endpoints.

---

## Project Structure

```text
ai-hotel-receptionist/
├── backend/
│   ├── config.py           # Environment & runtime settings management
│   ├── database.py         # SQLite WAL schema, seed data & KPI queries
│   ├── tools.py            # Hotel operations & Gemini function declarations
│   ├── notifier.py         # WebSocket dashboard broadcaster & Telegram alerts
│   ├── voice_agent.py      # Gemini Live audio session & REST chat fallback
│   ├── livekit_worker.py   # LiveKit Cloud telephony worker (+1 / SIP trunks)
│   ├── telephony.py        # Twilio, Plivo & Exotel webhook/media-stream bridges
│   ├── qr_utils.py         # SVG QR code generator for in-room intercom
│   └── main.py             # FastAPI app, REST APIs & WebSockets
├── static/
│   ├── index.html          # Live Call Desk UI
│   ├── dashboard.html      # Staff Operations Dashboard
│   ├── room.html           # Mobile-first In-Room QR Intercom (PWA)
│   ├── manifest.json       # PWA manifest
│   ├── icon.svg            # PWA icon
│   ├── css/style.css       # Responsive dark-gold hospitality theme
│   └── js/                 # app.js, desk.js, dashboard.js, room.js
├── tests/
│   └── test_hotel_system.py
├── voice_agent/            # Standalone experimental voice agent folder
├── run.py                  # FastAPI server entry point
├── start.bat               # Windows launcher (web server)
├── start_livekit.bat       # Windows launcher (LiveKit phone worker)
├── requirements.txt
└── .env.example
```

---

## Security Notes

- Never commit `.env`, `data/` (`hotel.db`), or API secrets to Git. Both are excluded in `.gitignore`.
- Secret tokens are masked when returned by `/api/settings`.
