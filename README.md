# 🏨 Aarohi — AI Hotel Receptionist (Full Project)

Ek complete, real-time **AI Hotel Receptionist** system jo bilkul insaan ki tarah Hinglish / Hindi / English call pe baat karta hai aur **A-to-Z kaam** khud database mein execute karta hai:

- ✅ **Room Availability & Rates** (GST calculation ke saath)
- ✅ **Room Booking** (real SQLite database + Booking ID `GH-2026-XXXX`)
- ✅ **Booking Lookup, Modify & Cancel** (cancellation policy / refund note ke saath)
- ✅ **In-Room Requests** (*"Room 204 mein 2 bottle paani bhej do"*, chai, khana, extra towel, room cleaning, AC repair, wake-up call) — Hinglish aliases (`paani`, `botel`, `tauliya`, `safai`) automatic match!
- ✅ **Live Room Bill Check** (room tariff + GST + room service orders)
- ✅ **Human Manager Transfer Alert** (complaint/emergency pe instant dashboard & Telegram alert)
- ✅ **LiveKit Cloud `+1` Phone Worker** (`backend/livekit_worker.py` + `start_livekit.bat`) — includes Windows `soxr` FFT pre-warm, instant pickup, and non-blocking async tool execution
- ✅ **100% Free In-Room QR Intercom + PWA** (`/room/204`) — installable mobile app with realistic ringback tone (*"Tring... Tring..."*), Mute button, and 24kHz HD audio
- ✅ **Emotion-Aware Human Voice** — Gemini Live API with `enable_affective_dialog=True`, tuned natural pause detection, and warm Indian Hinglish persona
- ✅ **Real Phone Call Ready** — **LiveKit (`+1` / Indian SIP)**, **Plivo**, **Twilio**, and **Exotel AgentStream (`?sample-rate=16000`)** webhooks & bidirectional audio bridges built-in!
- ✅ **Live Staff Dashboard** (`/dashboard`) — chime alert, room grid, bookings, service queue, call logs & transcripts, menu manager, QR generator, and browser-based settings page.

---

## ⚡ Quick Start (Windows)

### 1. Double-Click Launch (Sabse Easy)
Bas **`start.bat`** pe double-click karo! Ye automatically:
- Virtual environment banayega (`.venv`)
- Dependencies install karega
- `.env` file ready karegi
- Server chalu karke browser mein `http://localhost:8000` khol dega.

### 2. Manual Launch (Terminal se)
```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
python run.py
```

Open:
- **Live Call Desk:** `http://localhost:8000/`
- **Staff Dashboard:** `http://localhost:8000/dashboard`
- **Sample In-Room QR Intercom:** `http://localhost:8000/room/204`

---

## 🎙️ Human-Like FREE Voice Setup (5 Minute)

1. [Google AI Studio](https://aistudio.google.com/apikey) par jao aur apni **FREE Gemini API Key** banao.
2. Dashboard kholo → **`Settings & Phone`** tab (`http://localhost:8000/dashboard#settings`).
3. **Google Gemini API Key** paste karke **Save Settings** dabao.
4. Voice choose karo: `Aoede` (warm female), `Kore` (clear female), `Leda` (soft female), `Puck` (friendly male), ya `Charon` (calm male).
5. Live Call Desk pe jao → **Start Voice Call** dabao aur mic se Hinglish mein baat karo!

> **Note:** Key set kiye bina bhi demo text mode aur saare dashboard features (booking, cancel, room service, QR codes) chalenge. Ultra-human real-time voice aur full AI tool calling ke liye free Gemini key zaroori hai.

---

## 📲 Free Telegram Staff Alerts (Optional)

Jab bhi koi room book kare, cancel kare, ya *"2 bottle paani"* mangwaye, housekeeping/reception staff ke phone pe **turant free Telegram message** aa jayega:
1. Telegram pe `@BotFather` search karke `/newbot` bhejo aur **Bot Token** copy karo.
2. Bot ko apne group/chat mein add karo aur apna **Chat ID** nikalo (`@userinfobot` ya `getUpdates` se).
3. Dashboard → `Settings & Phone` mein dono paste karke **Send Test Alert** dabao!

---

## 📞 Asli Mobile / Landline Phone Number Kaise Connect Karein?

Is project mein **Plivo**, **Twilio**, aur **Exotel** teeno ke real-time audio bridges ready hain:
1. Apne local server ko HTTPS URL dene ke liye free [Cloudflare Tunnel](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/) chalao:
   ```powershell
   cloudflared tunnel --url http://localhost:8000
   ```
2. Jo `https://xxxx.trycloudflare.com` URL mile, usse Dashboard → `Settings & Phone` → **Public Base URL** mein save karo.
3. Webhook URL copy karke apne provider dashboard mein paste karo:
   - **Plivo (India ke liye best, ₹1,000 free trial):** `<URL>/api/telephony/plivo/answer`
   - **Twilio (30-day free trial):** `<URL>/api/telephony/twilio/voice`
   - **Exotel AgentStream (India virtual numbers):** `wss://<host>/api/telephony/exotel/ws`

---

## 🧪 Run Automated Tests

```powershell
pytest -v
```

---

## 📁 Project Structure

```
ai-hotel-receptionist/
├── backend/
│   ├── config.py          # Settings & env management
│   ├── database.py        # SQLite WAL schema, seed data, dashboard stats
│   ├── tools.py           # A-to-Z hotel tools + Gemini function declarations
│   ├── notifier.py        # WebSocket broadcast hub + free Telegram alerts
│   ├── voice_agent.py     # Gemini Live native audio session + chat fallback
│   ├── telephony.py       # Plivo, Twilio & Exotel bridges (pure-Python µ-law codec)
│   ├── qr_utils.py        # SVG QR code generator for free room intercom
│   └── main.py            # FastAPI server, REST APIs, WebSockets
├── static/
│   ├── index.html         # Live Call Desk UI
│   ├── dashboard.html     # Full Staff Operations Dashboard
│   ├── room.html          # Mobile-first In-Room QR Intercom
│   ├── css/style.css      # Hospitality dark-gold responsive theme
│   └── js/                # app.js, desk.js, dashboard.js, room.js
├── tests/
│   └── test_hotel_system.py
├── run.py
├── start.bat
├── requirements.txt
└── .env.example
```
