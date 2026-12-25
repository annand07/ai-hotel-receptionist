/* Live Call Desk controller */

(() => {
  const { esc, inr, api, toast, playChime, startRingtone, stopRingtone, LiveVoiceClient, connectDashboardWs } = window.HotelApp;

  let callMode = "external";
  let voiceClient = null;
  let timerHandle = null;
  let callSeconds = 0;
  let chatHistory = [];
  let activeAiEl = null;
  let activeGuestEl = null;

  const orbWrap = document.getElementById("orbWrap");
  const callState = document.getElementById("callState");
  const callTimer = document.getElementById("callTimer");
  const btnStart = document.getElementById("btnStartCall");
  const btnMute = document.getElementById("btnMute");
  const btnHangup = document.getElementById("btnHangup");
  const roomPickerWrap = document.getElementById("roomPickerWrap");
  const roomSelect = document.getElementById("roomSelect");
  const transcriptBox = document.getElementById("transcriptBox");

  function fmtTime(sec) {
    const m = String(Math.floor(sec / 60)).padStart(2, "0");
    const s = String(sec % 60).padStart(2, "0");
    return `${m}:${s}`;
  }

  function startTimer() {
    callSeconds = 0;
    callTimer.textContent = "00:00";
    clearInterval(timerHandle);
    timerHandle = setInterval(() => {
      callSeconds++;
      callTimer.textContent = fmtTime(callSeconds);
    }, 1000);
  }

  function stopTimer() {
    clearInterval(timerHandle);
    timerHandle = null;
  }

  function scrollBottom() {
    transcriptBox.scrollTop = transcriptBox.scrollHeight;
  }

  function appendMsg(role, text, stream = false) {
    if (stream) {
      let cur = role === "guest" ? activeGuestEl : activeAiEl;
      if (!cur) {
        if (role === "guest") activeAiEl = null;
        else activeGuestEl = null;
        cur = document.createElement("div");
        cur.className = `msg ${role}`;
        cur.innerHTML = `<div class="msg-role">${role === "guest" ? "Guest" : "Aarohi • Reception"}</div><span class="txt"></span>`;
        transcriptBox.appendChild(cur);
        if (role === "guest") activeGuestEl = cur;
        else activeAiEl = cur;
      }
      cur.querySelector(".txt").textContent += text;
      scrollBottom();
      return;
    }
    activeAiEl = null;
    activeGuestEl = null;
    const el = document.createElement("div");
    el.className = `msg ${role}`;
    el.innerHTML = `<div class="msg-role">${role === "guest" ? "Guest" : "Aarohi • Reception"}</div>${esc(text)}`;
    transcriptBox.appendChild(el);
    scrollBottom();
  }

  function appendToolChip(label, status = "info") {
    activeAiEl = null;
    activeGuestEl = null;
    const el = document.createElement("div");
    el.className = `tool-chip ${status}`;
    el.textContent = label;
    transcriptBox.appendChild(el);
    scrollBottom();
  }

  function setCallUi(state) {
    if (state === "live") {
      orbWrap.classList.add("live");
      btnStart.disabled = true;
      btnMute.disabled = false;
      btnHangup.disabled = false;
      btnMute.textContent = "🔇 Mute";
    } else if (state === "connecting") {
      orbWrap.classList.add("live");
      btnStart.disabled = true;
      btnHangup.disabled = false;
      btnMute.disabled = true;
      callState.textContent = "Ringing Aarohi...";
      startRingtone();
    } else {
      stopRingtone();
      orbWrap.classList.remove("live", "speaking");
      btnStart.disabled = false;
      btnMute.disabled = true;
      btnHangup.disabled = true;
      callState.textContent = "Ready to Answer";
      stopTimer();
    }
  }

  async function loadHealth() {
    try {
      const h = await api("/api/health");
      document.getElementById("hotelNameTitle").textContent = h.hotel_name;
      document.getElementById("recSubtitle").textContent = `${h.receptionist_name} — Live AI Voice Receptionist`;
      document.getElementById("voiceInfo").textContent = `${h.voice} • ${h.live_model}`;
      const dot = document.getElementById("aiStatusDot");
      const txt = document.getElementById("aiStatusText");
      const banner = document.getElementById("keyBanner");
      if (h.gemini_key_configured) {
        dot.className = "dot green";
        txt.textContent = "Gemini Live Ready";
        banner.classList.add("hidden");
      } else {
        dot.className = "dot amber";
        txt.textContent = "Demo Mode (No Key)";
        banner.classList.remove("hidden");
      }
    } catch {}
  }

  async function loadStatsAndQueue() {
    try {
      const [{ stats }, { services }] = await Promise.all([
        api("/api/stats"),
        api("/api/services?status=all"),
      ]);
      document.getElementById("kpiAvailable").textContent = stats.available_rooms;
      document.getElementById("kpiTotalRooms").textContent = `of ${stats.total_rooms} rooms`;
      document.getElementById("kpiBookings").textContent = stats.active_bookings;
      document.getElementById("kpiCheckins").textContent = `${stats.today_checkins} today check-ins`;
      document.getElementById("kpiPending").textContent = stats.pending_requests;
      document.getElementById("kpiEscalations").textContent = stats.open_escalations;
      document.getElementById("kpiRevenue").textContent = inr(stats.projected_revenue);
      document.getElementById("kpiCalls").textContent = `${stats.total_calls} calls handled`;

      const feed = document.getElementById("liveQueueFeed");
      const active = (services || []).filter((s) => s.status !== "cancelled").slice(0, 6);
      if (!active.length) {
        feed.innerHTML = `<div style="color:var(--text-muted); font-size:13px;">Koi service request nahi hai abhi.</div>`;
        return;
      }
      feed.innerHTML = active
        .map(
          (s) => `
        <div class="feed-item">
          <div>
            <div style="font-weight:600; font-size:13.5px;">Room ${esc(s.room_no)} — ${esc(s.summary)}</div>
            <div style="font-size:12px; color:var(--text-muted);">${esc(s.ticket_no)} • ${esc(s.request_type.replace("_", " "))}${s.amount > 0 ? " • " + inr(s.amount) : " • Free"}</div>
          </div>
          <div style="display:flex; gap:6px; align-items:center;">
            <span class="badge ${esc(s.status)}">${esc(s.status.replace("_", " "))}</span>
            ${s.status === "pending" ? `<button class="btn btn-sm btn-green" data-deliver="${esc(s.ticket_no)}">Done</button>` : ""}
          </div>
        </div>`
        )
        .join("");
    } catch {}
  }

  async function loadRooms() {
    try {
      const { rooms } = await api("/api/rooms");
      roomSelect.innerHTML = rooms
        .map((r) => `<option value="${esc(r.room_no)}" ${r.room_no === "204" ? "selected" : ""}>Room ${esc(r.room_no)} — ${esc(r.room_type)} (${esc(r.status)})</option>`)
        .join("");
    } catch {}
  }

  document.getElementById("liveQueueFeed").addEventListener("click", async (e) => {
    const btn = e.target.closest("[data-deliver]");
    if (!btn) return;
    try {
      await api(`/api/services/${btn.dataset.deliver}/status`, {
        method: "PATCH",
        body: JSON.stringify({ status: "delivered" }),
      });
      toast(`Ticket ${btn.dataset.deliver} marked Delivered!`);
      loadStatsAndQueue();
    } catch (err) {
      toast(err.message, "err");
    }
  });

  document.getElementById("modeExternal").addEventListener("click", () => {
    callMode = "external";
    document.getElementById("modeExternal").classList.add("active");
    document.getElementById("modeIntercom").classList.remove("active");
    roomPickerWrap.style.display = "none";
  });

  document.getElementById("modeIntercom").addEventListener("click", () => {
    callMode = "intercom";
    document.getElementById("modeIntercom").classList.add("active");
    document.getElementById("modeExternal").classList.remove("active");
    roomPickerWrap.style.display = "block";
  });

  btnStart.addEventListener("click", async () => {
    const roomNo = callMode === "intercom" ? roomSelect.value : "";
    setCallUi("connecting");
    appendToolChip(roomNo ? `📞 Calling from Room ${roomNo} Intercom...` : "📞 Connecting live voice call...");
    voiceClient = new LiveVoiceClient({
      roomNo,
      caller: roomNo ? `Room ${roomNo}` : "Web Desk Caller",
      onSpeaking: (isSpeaking) => {
        orbWrap.classList.toggle("speaking", isSpeaking);
      },
      onEvent: (evt) => {
        if (evt.type === "status") {
          if (evt.state === "connected") {
            stopRingtone();
            setCallUi("live");
            callState.textContent = `Connected (${evt.voice || "Aoede"})`;
            startTimer();
            appendToolChip(`✅ Live audio connected (${evt.model})`, "ok");
          } else if (evt.state === "disconnected") {
            setCallUi("idle");
            voiceClient = null;
            loadStatsAndQueue();
          }
        } else if (evt.type === "transcript") {
          appendMsg(evt.role, evt.text, !evt.final);
        } else if (evt.type === "turn_complete") {
          activeAiEl = null;
          activeGuestEl = null;
        } else if (evt.type === "tool_start") {
          appendToolChip(`⚙️ Running ${evt.name}...`);
        } else if (evt.type === "tool_result") {
          const ok = evt.result && evt.result.ok;
          let detail = evt.name;
          if (evt.name === "create_service_request" && ok) detail = `Order created: ${evt.result.ticket.summary} → Room ${evt.result.ticket.room_no} (${evt.result.ticket.ticket_no})`;
          else if (evt.name === "book_room" && ok) detail = `Booked: ${evt.result.booking.booking_id} • Room ${evt.result.booking.room_no} • ${inr(evt.result.booking.total_amount)}`;
          else if (evt.name === "cancel_booking" && ok) detail = `Cancelled: ${evt.result.booking.booking_id}`;
          else if (evt.name === "transfer_to_human" && ok) detail = "🚨 Escalated to human manager";
          appendToolChip(`${ok ? "✓" : "✕"} ${detail}`, ok ? "ok" : "err");
          loadStatsAndQueue();
        } else if (evt.type === "error") {
          toast(evt.message, "err", 6000);
          appendToolChip(`⚠️ ${evt.message}`, "err");
          setCallUi("idle");
          voiceClient = null;
        }
      },
    });
    try {
      await voiceClient.start();
    } catch (err) {
      toast(err.message || "Microphone access denied ya server error.", "err", 5000);
      appendToolChip(`⚠️ ${err.message}`, "err");
      setCallUi("idle");
      voiceClient = null;
    }
  });

  btnMute.addEventListener("click", () => {
    if (!voiceClient) return;
    voiceClient.setMuted(!voiceClient.muted);
    btnMute.textContent = voiceClient.muted ? "🔊 Unmute" : "🔇 Mute";
  });

  btnHangup.addEventListener("click", () => {
    if (voiceClient) {
      voiceClient.stop(true);
      voiceClient = null;
    }
    setCallUi("idle");
    appendToolChip("Call ended.");
    loadStatsAndQueue();
  });

  async function sendTextMessage(text) {
    const clean = text.trim();
    if (!clean) return;
    if (voiceClient && voiceClient.connected) {
      voiceClient.sendText(clean);
      return;
    }
    appendMsg("guest", clean);
    chatHistory.push({ role: "guest", text: clean });
    const roomNo = callMode === "intercom" ? roomSelect.value : "";
    try {
      const res = await api("/api/chat", {
        method: "POST",
        body: JSON.stringify({ message: clean, history: chatHistory, room_no: roomNo }),
      });
      for (const act of res.actions || []) {
        const ok = act.result && act.result.ok;
        appendToolChip(`${ok ? "✓" : "✕"} ${act.tool}`, ok ? "ok" : "err");
      }
      appendMsg("receptionist", res.reply);
      chatHistory.push({ role: "receptionist", text: res.reply });
      loadStatsAndQueue();
    } catch (err) {
      toast(err.message, "err");
    }
  }

  document.getElementById("chatForm").addEventListener("submit", (e) => {
    e.preventDefault();
    const inp = document.getElementById("chatInput");
    const txt = inp.value;
    inp.value = "";
    sendTextMessage(txt);
  });

  document.querySelectorAll(".chip-btn").forEach((b) => {
    b.addEventListener("click", () => sendTextMessage(b.dataset.prompt));
  });

  document.getElementById("btnClearChat").addEventListener("click", () => {
    chatHistory = [];
    transcriptBox.innerHTML = "";
    appendMsg("receptionist", "Transcript clear ho gaya. Bataiye, kya madad karun?");
  });

  connectDashboardWs((msg) => {
    if (["service_created", "booking_created", "escalation_created"].includes(msg.type)) {
      playChime();
      if (msg.type === "service_created") toast(`New Order: Room ${msg.data.room_no} — ${msg.data.summary}`);
      if (msg.type === "booking_created") toast(`New Booking: ${msg.data.guest_name} (Room ${msg.data.room_no})`);
      if (msg.type === "escalation_created") toast(`🚨 Human Transfer: ${msg.data.reason}`, "err", 7000);
    }
    loadStatsAndQueue();
  });

  loadHealth();
  loadRooms();
  loadStatsAndQueue();
})();
