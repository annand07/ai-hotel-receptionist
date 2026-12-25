/* Shared frontend helpers for Aarohi AI Hotel Receptionist */

window.HotelApp = (() => {
  function esc(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function inr(num) {
    const n = Number(num || 0);
    return "₹" + n.toLocaleString("en-IN", { maximumFractionDigits: 0 });
  }

  async function api(url, opts = {}) {
    const headers = Object.assign({ "Content-Type": "application/json" }, opts.headers || {});
    const res = await fetch(url, Object.assign({}, opts, { headers }));
    let data = {};
    try { data = await res.json(); } catch {}
    if (!res.ok) {
      throw new Error(data.detail || data.error || `Request failed (${res.status})`);
    }
    return data;
  }

  function toast(message, kind = "ok", duration = 3800) {
    let wrap = document.querySelector(".toast-wrap");
    if (!wrap) {
      wrap = document.createElement("div");
      wrap.className = "toast-wrap";
      document.body.appendChild(wrap);
    }
    const el = document.createElement("div");
    el.className = `toast ${kind}`;
    el.textContent = message;
    wrap.appendChild(el);
    setTimeout(() => el.remove(), duration);
  }

  function playChime() {
    try {
      const ctx = new (window.AudioContext || window.webkitAudioContext)();
      const o = ctx.createOscillator();
      const g = ctx.createGain();
      o.type = "sine";
      o.frequency.setValueAtTime(660, ctx.currentTime);
      o.frequency.setValueAtTime(880, ctx.currentTime + 0.12);
      g.gain.setValueAtTime(0.08, ctx.currentTime);
      g.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.45);
      o.connect(g);
      g.connect(ctx.destination);
      o.start();
      o.stop(ctx.currentTime + 0.46);
    } catch {}
  }

  /* Realistic Indian-style phone ringback tone ("Tring... Tring...") while connecting */
  let ringCtx = null;
  let ringInterval = null;
  function startRingtone() {
    stopRingtone();
    try {
      ringCtx = new (window.AudioContext || window.webkitAudioContext)();
      const burst = () => {
        if (!ringCtx) return;
        const now = ringCtx.currentTime;
        [0, 0.55].forEach((offset) => {
          const g = ringCtx.createGain();
          g.gain.setValueAtTime(0.001, now + offset);
          g.gain.exponentialRampToValueAtTime(0.06, now + offset + 0.03);
          g.gain.setValueAtTime(0.06, now + offset + 0.36);
          g.gain.exponentialRampToValueAtTime(0.001, now + offset + 0.4);
          g.connect(ringCtx.destination);
          [400, 450].forEach((freq) => {
            const o = ringCtx.createOscillator();
            o.type = "sine";
            o.frequency.setValueAtTime(freq, now + offset);
            o.connect(g);
            o.start(now + offset);
            o.stop(now + offset + 0.42);
          });
        });
      };
      burst();
      ringInterval = setInterval(burst, 2600);
    } catch {}
  }

  function stopRingtone() {
    if (ringInterval) {
      clearInterval(ringInterval);
      ringInterval = null;
    }
    if (ringCtx) {
      try { ringCtx.close(); } catch {}
      ringCtx = null;
    }
  }

  function wsUrl(path) {
    const proto = location.protocol === "https:" ? "wss:" : "ws:";
    return `${proto}//${location.host}${path}`;
  }

  /* Real-time PCM16 bidirectional voice client (16kHz mic -> WS -> 24kHz speaker) */
  class LiveVoiceClient {
    constructor({ roomNo = "", caller = "", onEvent = () => {}, onSpeaking = () => {} }) {
      this.roomNo = roomNo;
      this.caller = caller;
      this.onEvent = onEvent;
      this.onSpeaking = onSpeaking;
      this.ws = null;
      this.inputCtx = null;
      this.outputCtx = null;
      this.mediaStream = null;
      this.processor = null;
      this.nextPlayTime = 0;
      this.activeSources = [];
      this.muted = false;
      this.connected = false;
    }

    async start() {
      const params = new URLSearchParams();
      if (this.roomNo) params.set("room_no", this.roomNo);
      if (this.caller) params.set("caller", this.caller);

      this.mediaStream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
          channelCount: 1,
        },
      });

      this.outputCtx = new (window.AudioContext || window.webkitAudioContext)({ sampleRate: 24000 });
      if (this.outputCtx.state === "suspended") await this.outputCtx.resume();
      this.nextPlayTime = this.outputCtx.currentTime;

      this.ws = new WebSocket(wsUrl(`/ws/voice?${params.toString()}`));
      this.ws.binaryType = "arraybuffer";

      this.ws.onopen = () => {
        this.connected = true;
        this._startMicStreaming();
      };

      this.ws.onmessage = (evt) => {
        if (typeof evt.data === "string") {
          let payload = {};
          try { payload = JSON.parse(evt.data); } catch { return; }
          if (payload.type === "interrupted") {
            this._clearPlayback();
          }
          this.onEvent(payload);
        } else if (evt.data instanceof ArrayBuffer) {
          this._playPcm24k(evt.data);
        }
      };

      this.ws.onerror = () => {
        this.onEvent({ type: "error", message: "WebSocket connection error occurred." });
      };

      this.ws.onclose = () => {
        this.stop(false);
        this.onEvent({ type: "status", state: "disconnected" });
      };
    }

    _startMicStreaming() {
      this.inputCtx = new (window.AudioContext || window.webkitAudioContext)();
      const src = this.inputCtx.createMediaStreamSource(this.mediaStream);
      const bufferSize = 2048;
      this.processor = this.inputCtx.createScriptProcessor(bufferSize, 1, 1);
      const srcRate = this.inputCtx.sampleRate;

      this.processor.onaudioprocess = (e) => {
        if (!this.connected || this.muted || !this.ws || this.ws.readyState !== WebSocket.OPEN) return;
        const float32 = e.inputBuffer.getChannelData(0);
        const pcm16 = downsampleToPcm16(float32, srcRate, 16000);
        this.ws.send(pcm16.buffer);
      };

      src.connect(this.processor);
      this.processor.connect(this.inputCtx.destination);
    }

    _playPcm24k(arrayBuffer) {
      if (!this.outputCtx) return;
      const int16 = new Int16Array(arrayBuffer);
      if (int16.length === 0) return;
      const float32 = new Float32Array(int16.length);
      for (let i = 0; i < int16.length; i++) {
        float32[i] = int16[i] / 32768;
      }
      const audioBuf = this.outputCtx.createBuffer(1, float32.length, 24000);
      audioBuf.copyToChannel(float32, 0);

      const src = this.outputCtx.createBufferSource();
      src.buffer = audioBuf;
      src.connect(this.outputCtx.destination);

      const now = this.outputCtx.currentTime;
      if (this.nextPlayTime < now) this.nextPlayTime = now + 0.02;
      src.start(this.nextPlayTime);
      this.nextPlayTime += audioBuf.duration;

      this.activeSources.push(src);
      this.onSpeaking(true);
      src.onended = () => {
        this.activeSources = this.activeSources.filter((s) => s !== src);
        if (this.activeSources.length === 0) this.onSpeaking(false);
      };
    }

    _clearPlayback() {
      for (const s of this.activeSources) {
        try { s.stop(); } catch {}
      }
      this.activeSources = [];
      if (this.outputCtx) this.nextPlayTime = this.outputCtx.currentTime;
      this.onSpeaking(false);
    }

    sendText(text) {
      if (this.ws && this.ws.readyState === WebSocket.OPEN) {
        this.ws.send(JSON.stringify({ type: "text", text }));
      }
    }

    setMuted(flag) {
      this.muted = !!flag;
    }

    stop(sendHangup = true) {
      this.connected = false;
      this._clearPlayback();
      if (sendHangup && this.ws && this.ws.readyState === WebSocket.OPEN) {
        try { this.ws.send(JSON.stringify({ type: "hangup" })); } catch {}
      }
      if (this.processor) {
        try { this.processor.disconnect(); } catch {}
        this.processor = null;
      }
      if (this.mediaStream) {
        this.mediaStream.getTracks().forEach((t) => t.stop());
        this.mediaStream = null;
      }
      if (this.inputCtx) {
        try { this.inputCtx.close(); } catch {}
        this.inputCtx = null;
      }
      if (this.outputCtx) {
        try { this.outputCtx.close(); } catch {}
        this.outputCtx = null;
      }
      if (this.ws) {
        try { this.ws.close(); } catch {}
        this.ws = null;
      }
    }
  }

  function downsampleToPcm16(float32, srcRate, dstRate) {
    if (srcRate === dstRate) {
      const out = new Int16Array(float32.length);
      for (let i = 0; i < float32.length; i++) {
        const s = Math.max(-1, Math.min(1, float32[i]));
        out[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
      }
      return out;
    }
    const ratio = srcRate / dstRate;
    const outLen = Math.round(float32.length / ratio);
    const out = new Int16Array(outLen);
    let offsetResult = 0;
    let offsetBuffer = 0;
    while (offsetResult < outLen) {
      const nextOffsetBuffer = Math.round((offsetResult + 1) * ratio);
      let accum = 0;
      let count = 0;
      for (let i = offsetBuffer; i < nextOffsetBuffer && i < float32.length; i++) {
        accum += float32[i];
        count++;
      }
      const sample = count > 0 ? accum / count : 0;
      const s = Math.max(-1, Math.min(1, sample));
      out[offsetResult] = s < 0 ? s * 0x8000 : s * 0x7fff;
      offsetResult++;
      offsetBuffer = nextOffsetBuffer;
    }
    return out;
  }

  function connectDashboardWs(onMessage) {
    let ws;
    let closed = false;
    function open() {
      if (closed) return;
      ws = new WebSocket(wsUrl("/ws/dashboard"));
      ws.onmessage = (e) => {
        try { onMessage(JSON.parse(e.data)); } catch {}
      };
      ws.onclose = () => {
        if (!closed) setTimeout(open, 2500);
      };
    }
    open();
    return () => {
      closed = true;
      if (ws) try { ws.close(); } catch {}
    };
  }

  return { esc, inr, api, toast, playChime, startRingtone, stopRingtone, wsUrl, LiveVoiceClient, connectDashboardWs };
})();
