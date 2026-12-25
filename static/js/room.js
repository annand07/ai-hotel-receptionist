/* Mobile-first Guest Room QR Intercom controller */

(() => {
  const { esc, api, toast, startRingtone, stopRingtone, LiveVoiceClient } = window.HotelApp;
  const parts = location.pathname.split("/").filter(Boolean);
  const roomNo = decodeURIComponent(parts[parts.length - 1] || "204");

  document.getElementById("roomBadge").textContent = `Room ${roomNo} • Free HD AI Intercom`;
  const orbWrap = document.getElementById("orbWrap");
  const callState = document.getElementById("callState");
  const callTimer = document.getElementById("callTimer");
  const btnCall = document.getElementById("btnCall");
  const btnMute = document.getElementById("btnMute");
  const btnEnd = document.getElementById("btnEnd");
  const box = document.getElementById("roomTranscript");

  let voiceClient = null;
  let timer = null;
  let secs = 0;
  let history = [];
  let activeAi = null;
  let activeGuest = null;

  function addMsg(role, text, stream = false) {
    if (stream) {
      let cur = role === "guest" ? activeGuest : activeAi;
      if (!cur) {
        if (role === "guest") activeAi = null;
        else activeGuest = null;
        cur = document.createElement("div");
        cur.className = `msg ${role}`;
        cur.innerHTML = `<div class="msg-role">${role === "guest" ? "You" : "Aarohi"}</div><span class="txt"></span>`;
        box.appendChild(cur);
        if (role === "guest") activeGuest = cur;
        else activeAi = cur;
      }
      cur.querySelector(".txt").textContent += text;
      box.scrollTop = box.scrollHeight;
      return;
    }
    activeAi = null;
    activeGuest = null;
    const el = document.createElement("div");
    el.className = `msg ${role}`;
    el.innerHTML = `<div class="msg-role">${role === "guest" ? "You" : "Aarohi"}</div>${esc(text)}`;
    box.appendChild(el);
    box.scrollTop = box.scrollHeight;
  }

  api("/api/health").then((h) => {
    if (h.hotel_name) document.getElementById("hotelTitle").textContent = h.hotel_name;
  }).catch(() => {});

  btnCall.addEventListener("click", async () => {
    btnCall.disabled = true;
    btnMute.disabled = true;
    btnEnd.disabled = false;
    orbWrap.classList.add("live");
    callState.textContent = "Ringing Reception...";
    startRingtone();
    voiceClient = new LiveVoiceClient({
      roomNo,
      caller: `Room ${roomNo}`,
      onSpeaking: (s) => orbWrap.classList.toggle("speaking", s),
      onEvent: (evt) => {
        if (evt.type === "status" && evt.state === "connected") {
          stopRingtone();
          btnMute.disabled = false;
          btnMute.textContent = "🔇 Mute";
          callState.textContent = `Connected • Room ${roomNo}`;
          secs = 0;
          clearInterval(timer);
          timer = setInterval(() => {
            secs++;
            callTimer.textContent = `Live HD • ${String(Math.floor(secs / 60)).padStart(2, "0")}:${String(secs % 60).padStart(2, "0")}`;
          }, 1000);
        } else if (evt.type === "status" && evt.state === "disconnected") {
          stopUi();
        } else if (evt.type === "transcript") {
          addMsg(evt.role, evt.text, !evt.final);
        } else if (evt.type === "turn_complete") {
          activeAi = null;
          activeGuest = null;
        } else if (evt.type === "tool_result" && evt.result?.ok) {
          toast(`Done: ${evt.name.replace(/_/g, " ")}`);
        } else if (evt.type === "error") {
          toast(evt.message, "err", 5500);
          stopUi();
        }
      },
    });
    try {
      await voiceClient.start();
    } catch (err) {
      toast(err.message || "Please allow microphone permission.", "err");
      stopUi();
    }
  });

  btnMute.addEventListener("click", () => {
    if (!voiceClient) return;
    voiceClient.setMuted(!voiceClient.muted);
    btnMute.textContent = voiceClient.muted ? "🔊 Unmute" : "🔇 Mute";
  });

  function stopUi() {
    stopRingtone();
    clearInterval(timer);
    orbWrap.classList.remove("live", "speaking");
    btnCall.disabled = false;
    btnMute.disabled = true;
    btnMute.textContent = "🔇 Mute";
    btnEnd.disabled = true;
    callState.textContent = "Tap below to call Reception";
    callTimer.textContent = "Free HD WiFi Call • 00:00";
    voiceClient = null;
  }

  btnEnd.addEventListener("click", () => {
    if (voiceClient) voiceClient.stop(true);
    stopUi();
  });

  // One-tap quick requests directly hit the backend
  document.querySelectorAll(".quick-tile").forEach((tile) => {
    tile.addEventListener("click", async () => {
      try {
        const res = await api("/api/services", {
          method: "POST",
          body: JSON.stringify({
            room_no: roomNo,
            request_type: tile.dataset.req,
            items: [{ item: tile.dataset.item, qty: Number(tile.dataset.qty || 1) }],
          }),
        });
        toast(`Order sent! Ticket ${res.ticket.ticket_no}`);
        addMsg("receptionist", `Got it! Your request for ${res.ticket.summary} has been sent for Room ${roomNo} (Ticket ${res.ticket.ticket_no}). It should arrive in about 10 minutes.`);
      } catch (err) {
        toast(err.message, "err");
      }
    });
  });

  document.getElementById("roomChatForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const inp = document.getElementById("roomChatInput");
    const txt = inp.value.trim();
    if (!txt) return;
    inp.value = "";
    if (voiceClient && voiceClient.connected) {
      voiceClient.sendText(txt);
      return;
    }
    addMsg("guest", txt);
    history.push({ role: "guest", text: txt });
    try {
      const res = await api("/api/chat", {
        method: "POST",
        body: JSON.stringify({ message: txt, history, room_no: roomNo }),
      });
      addMsg("receptionist", res.reply);
      history.push({ role: "receptionist", text: res.reply });
    } catch (err) {
      toast(err.message, "err");
    }
  });
})();
