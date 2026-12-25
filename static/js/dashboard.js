/* Staff Dashboard controller */

(() => {
  const { esc, inr, api, toast, playChime, connectDashboardWs } = window.HotelApp;

  const modalBackdrop = document.getElementById("modalBackdrop");
  const modalTitle = document.getElementById("modalTitle");
  const modalBody = document.getElementById("modalBody");

  function openModal(title, html) {
    modalTitle.textContent = title;
    modalBody.innerHTML = html;
    modalBackdrop.classList.add("open");
  }
  function closeModal() {
    modalBackdrop.classList.remove("open");
  }
  document.getElementById("modalClose").addEventListener("click", closeModal);
  modalBackdrop.addEventListener("click", (e) => {
    if (e.target === modalBackdrop) closeModal();
  });

  // Tab switching with hash support
  function activateTab(tabName) {
    document.querySelectorAll(".tab-btn").forEach((b) => b.classList.toggle("active", b.dataset.tab === tabName));
    document.querySelectorAll(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === `tab-${tabName}`));
    if (location.hash !== `#${tabName}`) history.replaceState(null, "", `#${tabName}`);
    if (tabName === "services") loadServices();
    if (tabName === "bookings") loadBookings();
    if (tabName === "rooms") loadRooms();
    if (tabName === "calls") loadCalls();
    if (tabName === "escalations") loadEscalations();
    if (tabName === "menu") loadMenu();
    if (tabName === "qrcodes") loadQRCodes();
    if (tabName === "settings") loadSettings();
  }

  document.querySelectorAll(".tab-btn").forEach((b) => {
    b.addEventListener("click", () => activateTab(b.dataset.tab));
  });

  // ==========================================================
  // SERVICE QUEUE
  // ==========================================================
  async function loadServices() {
    const status = document.getElementById("serviceFilter").value;
    const { services } = await api(`/api/services?status=${encodeURIComponent(status)}`);
    const body = document.getElementById("servicesBody");
    if (!services.length) {
      body.innerHTML = `<tr><td colspan="8" style="text-align:center;color:var(--text-muted);">No service requests found.</td></tr>`;
      return;
    }
    body.innerHTML = services
      .map(
        (s) => `
      <tr>
        <td><code>${esc(s.ticket_no)}</code></td>
        <td><strong>${esc(s.room_no)}</strong><div style="font-size:11.5px;color:var(--text-muted);">${esc(s.guest_name)}</div></td>
        <td>${esc(s.request_type.replace("_", " "))}</td>
        <td>${esc(s.summary)}${s.notes ? `<div style="font-size:11.5px;color:var(--text-muted);">Note: ${esc(s.notes)}</div>` : ""}</td>
        <td>${s.amount > 0 ? inr(s.amount) : "Free"}</td>
        <td><span class="badge ${esc(s.priority)}">${esc(s.priority)}</span></td>
        <td><span class="badge ${esc(s.status)}">${esc(s.status.replace("_", " "))}</span></td>
        <td style="white-space:nowrap;">
          ${s.status === "pending" ? `<button class="btn btn-sm" data-svc="${esc(s.ticket_no)}" data-st="in_progress">Start</button>` : ""}
          ${s.status !== "delivered" && s.status !== "cancelled" ? `<button class="btn btn-sm btn-green" data-svc="${esc(s.ticket_no)}" data-st="delivered">Delivered</button>` : ""}
          ${s.status === "pending" ? `<button class="btn btn-sm btn-danger" data-svc="${esc(s.ticket_no)}" data-st="cancelled">Cancel</button>` : ""}
        </td>
      </tr>`
      )
      .join("");
  }

  document.getElementById("serviceFilter").addEventListener("change", loadServices);
  document.getElementById("servicesBody").addEventListener("click", async (e) => {
    const btn = e.target.closest("[data-svc]");
    if (!btn) return;
    try {
      await api(`/api/services/${btn.dataset.svc}/status`, {
        method: "PATCH",
        body: JSON.stringify({ status: btn.dataset.st }),
      });
      toast(`Ticket ${btn.dataset.svc} updated to ${btn.dataset.st}`);
      loadServices();
    } catch (err) {
      toast(err.message, "err");
    }
  });

  document.getElementById("btnNewService").addEventListener("click", () => {
    openModal(
      "Create Service Request",
      `<form id="newServiceForm" style="display:grid;gap:12px;">
        <div><label class="field-label">Room No</label><input class="input" name="room_no" required placeholder="204" /></div>
        <div><label class="field-label">Type</label>
          <select name="request_type">
            <option value="room_service">Room Service</option>
            <option value="housekeeping">Housekeeping</option>
            <option value="maintenance">Maintenance</option>
            <option value="special">Special Request</option>
            <option value="concierge">Concierge / Cab</option>
          </select>
        </div>
        <div><label class="field-label">Request (e.g. '2 water bottles' or 'Extra towel')</label><input class="input" name="desc" required /></div>
        <div><label class="field-label">Notes</label><input class="input" name="notes" /></div>
        <button class="btn btn-gold" type="submit">Create Ticket</button>
      </form>`
    );
    document.getElementById("newServiceForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      try {
        await api("/api/services", {
          method: "POST",
          body: JSON.stringify({
            room_no: fd.get("room_no"),
            request_type: fd.get("request_type"),
            request_description: fd.get("desc"),
            notes: fd.get("notes"),
          }),
        });
        toast("Service ticket created!");
        closeModal();
        loadServices();
      } catch (err) {
        toast(err.message, "err");
      }
    });
  });

  // ==========================================================
  // BOOKINGS
  // ==========================================================
  async function loadBookings() {
    const q = document.getElementById("bookingSearch").value.trim();
    const { bookings } = await api(`/api/bookings?q=${encodeURIComponent(q)}`);
    const body = document.getElementById("bookingsBody");
    if (!bookings.length) {
      body.innerHTML = `<tr><td colspan="8" style="text-align:center;color:var(--text-muted);">No bookings found.</td></tr>`;
      return;
    }
    body.innerHTML = bookings
      .map(
        (b) => `
      <tr>
        <td><code>${esc(b.booking_id)}</code></td>
        <td><strong>${esc(b.guest_name)}</strong><div style="font-size:11.5px;color:var(--text-muted);">${esc(b.guest_phone)}</div></td>
        <td>Room ${esc(b.room_no)}<div style="font-size:11.5px;color:var(--text-muted);">${esc(b.room_type)}</div></td>
        <td>${esc(b.check_in)} → ${esc(b.check_out)}<div style="font-size:11.5px;color:var(--text-muted);">${b.nights} night(s), ${b.guests} guest(s)</div></td>
        <td><strong>${inr(b.total_amount)}</strong></td>
        <td>${esc(b.source)}</td>
        <td><span class="badge ${esc(b.status)}">${esc(b.status.replace("_", " "))}</span></td>
        <td style="white-space:nowrap;">
          ${b.status === "confirmed" ? `<button class="btn btn-sm btn-green" data-bact="checkin" data-bid="${esc(b.booking_id)}">Check-in</button>` : ""}
          ${b.status === "checked_in" ? `<button class="btn btn-sm btn-gold" data-bact="checkout" data-bid="${esc(b.booking_id)}">Check-out</button>` : ""}
          <button class="btn btn-sm" data-bact="bill" data-room="${esc(b.room_no)}">Bill</button>
          ${["confirmed", "checked_in"].includes(b.status) ? `<button class="btn btn-sm btn-danger" data-bact="cancel" data-bid="${esc(b.booking_id)}">Cancel</button>` : ""}
        </td>
      </tr>`
      )
      .join("");
  }

  document.getElementById("bookingSearch").addEventListener("input", () => loadBookings());
  document.getElementById("bookingsBody").addEventListener("click", async (e) => {
    const btn = e.target.closest("[data-bact]");
    if (!btn) return;
    const act = btn.dataset.bact;
    try {
      if (act === "checkin") {
        await api(`/api/bookings/${btn.dataset.bid}/checkin`, { method: "POST" });
        toast("Guest checked in!");
      } else if (act === "checkout") {
        const res = await api(`/api/bookings/${btn.dataset.bid}/checkout`, { method: "POST" });
        toast(`Checked out! Final bill: ${inr(res.bill.grand_total)}`);
      } else if (act === "cancel") {
        if (!confirm(`Cancel booking ${btn.dataset.bid}?`)) return;
        await api(`/api/bookings/${btn.dataset.bid}/cancel`, {
          method: "POST",
          body: JSON.stringify({ reason: "Cancelled by staff" }),
        });
        toast("Booking cancelled!");
      } else if (act === "bill") {
        const bill = await api(`/api/rooms/${btn.dataset.room}/bill`);
        openModal(
          `Room ${bill.room_no} Bill`,
          `<div style="display:grid;gap:10px;font-size:14px;">
            <div><strong>Guest:</strong> ${esc(bill.guest_name || "—")} (${esc(bill.booking_id || "—")})</div>
            <div><strong>Room Charges (incl. GST):</strong> ${inr(bill.room_charges_with_gst)}</div>
            <div><strong>Room Service Charges:</strong> ${inr(bill.service_charges)}</div>
            ${bill.service_items.length ? `<ul style="margin:0;padding-left:18px;font-size:13px;color:var(--text-muted);">${bill.service_items.map((x) => `<li>${esc(x.summary)} — ${inr(x.amount)}</li>`).join("")}</ul>` : ""}
            <div style="font-size:20px;font-weight:700;color:var(--emerald);padding-top:8px;border-top:1px solid var(--border);">Grand Total: ${inr(bill.grand_total)}</div>
          </div>`
        );
        return;
      }
      loadBookings();
    } catch (err) {
      toast(err.message, "err");
    }
  });

  document.getElementById("btnNewBooking").addEventListener("click", () => {
    const today = new Date().toISOString().slice(0, 10);
    const tmr = new Date(Date.now() + 86400000).toISOString().slice(0, 10);
    openModal(
      "Create New Booking",
      `<form id="newBookForm" style="display:grid;gap:12px;">
        <div class="form-grid">
          <div><label class="field-label">Guest Name</label><input class="input" name="guest_name" required /></div>
          <div><label class="field-label">Phone</label><input class="input" name="guest_phone" required /></div>
          <div><label class="field-label">Room Type</label>
            <select name="room_type"><option>Standard</option><option selected>Deluxe</option><option>Family</option><option>Executive Suite</option></select>
          </div>
          <div><label class="field-label">Guests</label><input class="input" name="guests" type="number" min="1" value="2" /></div>
          <div><label class="field-label">Check-in</label><input class="input" name="check_in" type="date" value="${today}" required /></div>
          <div><label class="field-label">Check-out</label><input class="input" name="check_out" type="date" value="${tmr}" required /></div>
        </div>
        <div><label class="field-label">Special Requests</label><input class="input" name="special_requests" /></div>
        <button class="btn btn-gold" type="submit">Confirm Booking</button>
      </form>`
    );
    document.getElementById("newBookForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      try {
        const res = await api("/api/bookings", {
          method: "POST",
          body: JSON.stringify({
            guest_name: fd.get("guest_name"),
            guest_phone: fd.get("guest_phone"),
            room_type: fd.get("room_type"),
            guests: Number(fd.get("guests")),
            check_in: fd.get("check_in"),
            check_out: fd.get("check_out"),
            special_requests: fd.get("special_requests"),
          }),
        });
        toast(`Booked ${res.booking.booking_id} (Room ${res.booking.room_no})!`);
        closeModal();
        loadBookings();
      } catch (err) {
        toast(err.message, "err");
      }
    });
  });

  // ==========================================================
  // ROOMS
  // ==========================================================
  async function loadRooms() {
    const { rooms } = await api("/api/rooms");
    document.getElementById("roomsGrid").innerHTML = rooms
      .map(
        (r) => `
      <div class="room-tile ${esc(r.status)}">
        <div style="display:flex;justify-content:space-between;align-items:center;">
          <div class="room-no">Room ${esc(r.room_no)}</div>
          <span class="badge ${esc(r.status)}">${esc(r.status)}</span>
        </div>
        <div style="font-size:13px;font-weight:600;color:var(--gold);">${esc(r.room_type)} • ${inr(r.price_per_night)}/night</div>
        <div style="font-size:12px;color:var(--text-muted);">Floor ${r.floor} • Max ${r.max_guests} • ${esc(r.bed_type)}</div>
        ${r.current_booking ? `<div style="font-size:12px;background:rgba(255,255,255,0.04);padding:6px 8px;border-radius:8px;">Guest: <strong>${esc(r.current_booking.guest_name)}</strong></div>` : ""}
        <select data-room-st="${esc(r.room_no)}" style="margin-top:auto;">
          ${["available", "occupied", "cleaning", "maintenance"].map((s) => `<option value="${s}" ${r.status === s ? "selected" : ""}>${s}</option>`).join("")}
        </select>
      </div>`
      )
      .join("");
  }

  document.getElementById("roomsGrid").addEventListener("change", async (e) => {
    const sel = e.target.closest("[data-room-st]");
    if (!sel) return;
    try {
      await api(`/api/rooms/${sel.dataset.roomSt}/status`, {
        method: "PATCH",
        body: JSON.stringify({ status: sel.value }),
      });
      toast(`Room ${sel.dataset.roomSt} → ${sel.value}`);
      loadRooms();
    } catch (err) {
      toast(err.message, "err");
    }
  });

  document.getElementById("btnNewRoom").addEventListener("click", () => {
    openModal(
      "Add / Update Room",
      `<form id="newRoomForm" style="display:grid;gap:12px;">
        <div class="form-grid">
          <div><label class="field-label">Room No</label><input class="input" name="room_no" required placeholder="401" /></div>
          <div><label class="field-label">Floor</label><input class="input" name="floor" type="number" value="4" /></div>
          <div><label class="field-label">Type</label><input class="input" name="room_type" value="Deluxe" /></div>
          <div><label class="field-label">Price / Night (₹)</label><input class="input" name="price_per_night" type="number" value="3500" /></div>
          <div><label class="field-label">Max Guests</label><input class="input" name="max_guests" type="number" value="2" /></div>
          <div><label class="field-label">Bed Type</label><input class="input" name="bed_type" value="King Bed" /></div>
        </div>
        <div><label class="field-label">Amenities</label><input class="input" name="amenities" value="AC, Free WiFi, LED TV" /></div>
        <button class="btn btn-gold" type="submit">Save Room</button>
      </form>`
    );
    document.getElementById("newRoomForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      try {
        await api("/api/rooms", {
          method: "POST",
          body: JSON.stringify({
            room_no: fd.get("room_no"),
            floor: Number(fd.get("floor")),
            room_type: fd.get("room_type"),
            price_per_night: Number(fd.get("price_per_night")),
            max_guests: Number(fd.get("max_guests")),
            bed_type: fd.get("bed_type"),
            amenities: fd.get("amenities"),
          }),
        });
        toast("Room saved!");
        closeModal();
        loadRooms();
      } catch (err) {
        toast(err.message, "err");
      }
    });
  });

  // ==========================================================
  // CALL LOGS
  // ==========================================================
  let cachedCalls = [];
  async function loadCalls() {
    const { calls } = await api("/api/calls");
    cachedCalls = calls;
    const body = document.getElementById("callsBody");
    if (!calls.length) {
      body.innerHTML = `<tr><td colspan="7" style="text-align:center;color:var(--text-muted);">No live calls recorded yet.</td></tr>`;
      return;
    }
    body.innerHTML = calls
      .map(
        (c, idx) => `
      <tr>
        <td><code>${esc(c.call_id)}</code></td>
        <td>${esc(c.channel)}</td>
        <td>${esc(c.room_no ? "Room " + c.room_no : c.caller_ref || "Guest")}</td>
        <td>${c.duration_sec}s</td>
        <td>${esc(c.summary || "—")}</td>
        <td style="font-size:12px;color:var(--text-muted);">${esc(c.started_at)}</td>
        <td><button class="btn btn-sm" data-call-idx="${idx}">Transcript</button></td>
      </tr>`
      )
      .join("");
  }

  document.getElementById("callsBody").addEventListener("click", (e) => {
    const btn = e.target.closest("[data-call-idx]");
    if (!btn) return;
    const c = cachedCalls[Number(btn.dataset.callIdx)];
    if (!c) return;
    const lines = (c.transcript || []).length
      ? c.transcript.map((m) => `<div class="msg ${esc(m.role)}"><div class="msg-role">${esc(m.role)}</div>${esc(m.text)}</div>`).join("")
      : `<div style="color:var(--text-muted);font-size:13px;">No transcript text saved.</div>`;
    openModal(
      `Call ${c.call_id}`,
      `<div style="display:flex;flex-direction:column;gap:8px;max-height:420px;overflow-y:auto;">${lines}</div>`
    );
  });

  // ==========================================================
  // ESCALATIONS
  // ==========================================================
  async function loadEscalations() {
    const { escalations } = await api("/api/escalations");
    const body = document.getElementById("escalationsBody");
    if (!escalations.length) {
      body.innerHTML = `<tr><td colspan="7" style="text-align:center;color:var(--text-muted);">No human escalations. The AI receptionist is handling everything.</td></tr>`;
      return;
    }
    body.innerHTML = escalations
      .map(
        (x) => `
      <tr>
        <td>#${x.id}</td>
        <td>${esc(x.room_no ? "Room " + x.room_no : "")} ${esc(x.caller_name)} ${esc(x.caller_phone)}</td>
        <td>${esc(x.reason)}</td>
        <td><span class="badge ${esc(x.urgency)}">${esc(x.urgency)}</span></td>
        <td><span class="badge ${esc(x.status)}">${esc(x.status)}</span></td>
        <td style="font-size:12px;color:var(--text-muted);">${esc(x.created_at)}</td>
        <td>${x.status === "open" ? `<button class="btn btn-sm btn-green" data-esc="${x.id}">Resolve</button>` : "—"}</td>
      </tr>`
      )
      .join("");
  }

  document.getElementById("escalationsBody").addEventListener("click", async (e) => {
    const btn = e.target.closest("[data-esc]");
    if (!btn) return;
    await api(`/api/escalations/${btn.dataset.esc}/resolve`, { method: "POST" });
    toast("Escalation marked resolved.");
    loadEscalations();
  });

  // ==========================================================
  // MENU
  // ==========================================================
  async function loadMenu() {
    const { items } = await api("/api/menu");
    document.getElementById("menuBody").innerHTML = items
      .map(
        (m) => `
      <tr>
        <td><strong>${esc(m.name)}</strong><div style="font-size:11.5px;color:var(--text-muted);">${esc(m.description)}</div></td>
        <td>${esc(m.category)}</td>
        <td>${m.price > 0 ? inr(m.price) : "Free"}</td>
        <td>${esc(m.unit)}</td>
        <td style="font-size:12px;color:var(--text-muted);">${esc(m.aliases)}</td>
        <td><button class="btn btn-sm btn-danger" data-del-menu="${m.id}">Delete</button></td>
      </tr>`
      )
      .join("");
  }

  document.getElementById("menuBody").addEventListener("click", async (e) => {
    const btn = e.target.closest("[data-del-menu]");
    if (!btn) return;
    if (!confirm("Delete this menu item?")) return;
    await api(`/api/menu/${btn.dataset.delMenu}`, { method: "DELETE" });
    toast("Item removed.");
    loadMenu();
  });

  document.getElementById("btnNewMenu").addEventListener("click", () => {
    openModal(
      "Add Menu / Housekeeping Item",
      `<form id="newMenuForm" style="display:grid;gap:12px;">
        <div class="form-grid">
          <div><label class="field-label">Item Name</label><input class="input" name="name" required /></div>
          <div><label class="field-label">Category</label>
            <select name="category"><option>Beverages</option><option>Food</option><option>Housekeeping</option></select>
          </div>
          <div><label class="field-label">Price (₹, 0 = Free)</label><input class="input" name="price" type="number" value="0" /></div>
          <div><label class="field-label">Unit</label><input class="input" name="unit" value="item" /></div>
        </div>
        <div><label class="field-label">Aliases (comma separated, English or Hinglish)</label><input class="input" name="aliases" placeholder="water,bottle,paani,mineral water" /></div>
        <div><label class="field-label">Description</label><input class="input" name="description" /></div>
        <button class="btn btn-gold" type="submit">Add Item</button>
      </form>`
    );
    document.getElementById("newMenuForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      await api("/api/menu", {
        method: "POST",
        body: JSON.stringify({
          name: fd.get("name"),
          category: fd.get("category"),
          price: Number(fd.get("price")),
          unit: fd.get("unit"),
          aliases: fd.get("aliases"),
          description: fd.get("description"),
        }),
      });
      toast("Menu item added!");
      closeModal();
      loadMenu();
    });
  });

  // ==========================================================
  // QR CODES
  // ==========================================================
  async function loadQRCodes() {
    const { rooms } = await api("/api/rooms");
    const grid = document.getElementById("qrGrid");
    grid.innerHTML = `<div style="color:var(--text-muted);">Generating QR codes...</div>`;
    const cards = await Promise.all(
      rooms.map(async (r) => {
        const res = await fetch(`/api/rooms/${encodeURIComponent(r.room_no)}/qr`);
        const svg = await res.text();
        return `
          <div class="qr-card">
            <div style="font-weight:800;font-size:18px;">Room ${esc(r.room_no)}</div>
            <div style="font-size:12px;color:#4b5563;">Scan for Free AI Reception</div>
            ${svg}
            <a href="/room/${esc(r.room_no)}" target="_blank" style="font-size:12px;color:#b45309;font-weight:600;">Open Intercom ↗</a>
          </div>`;
      })
    );
    grid.innerHTML = cards.join("");
  }

  // ==========================================================
  // SETTINGS
  // ==========================================================
  async function loadSettings() {
    const { settings, voices, live_models } = await api("/api/settings");
    document.getElementById("dashHotelName").textContent = settings.hotel_name;

    const voiceSel = document.getElementById("set_gemini_voice");
    voiceSel.innerHTML = voices
      .map((v) => `<option value="${esc(v.id)}" ${settings.gemini_voice === v.id ? "selected" : ""}>${esc(v.label)}</option>`)
      .join("");

    const modelSel = document.getElementById("set_gemini_live_model");
    const modelOpts = Array.from(new Set([settings.gemini_live_model, ...live_models].filter(Boolean)));
    modelSel.innerHTML = modelOpts
      .map((m) => `<option value="${esc(m)}" ${settings.gemini_live_model === m ? "selected" : ""}>${esc(m)}</option>`)
      .join("");

    const fields = [
      "receptionist_name", "hotel_name", "hotel_city", "check_in_time", "check_out_time",
      "gst_percent", "wifi_name", "wifi_password", "public_base_url", "hotel_address",
      "hotel_phone", "cancellation_policy", "custom_instructions", "telegram_chat_id",
      "livekit_url", "livekit_api_key", "livekit_phone_number",
    ];
    for (const f of fields) {
      const el = document.getElementById(`set_${f}`);
      if (el) el.value = settings[f] ?? "";
    }

    document.getElementById("geminiKeyHint").textContent = settings.gemini_api_key_set
      ? `Saved: ${settings.gemini_api_key_masked}`
      : "Not set yet — get free key from aistudio.google.com/apikey";
    document.getElementById("tgHint").textContent = settings.telegram_bot_token_set
      ? `Saved: ${settings.telegram_bot_token_masked}`
      : "Optional — leave blank if not using Telegram";
    const lkHint = document.getElementById("lkSecretHint");
    if (lkHint) {
      lkHint.textContent = settings.livekit_api_secret_set
        ? `Saved: ${settings.livekit_api_secret_masked}`
        : "From LiveKit Cloud → Project Settings → Keys";
    }

    const base = (settings.public_base_url || location.origin).replace(/\/$/, "");
    const wsBase = base.replace(/^https:\/\//, "wss://").replace(/^http:\/\//, "ws://");
    document.getElementById("whPlivo").textContent = `${base}/api/telephony/plivo/answer`;
    document.getElementById("whTwilio").textContent = `${base}/api/telephony/twilio/voice`;
    document.getElementById("whExotel").textContent = `${wsBase}/api/telephony/exotel/ws?sample-rate=16000`;
  }

  document.getElementById("settingsForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const ids = [
      "gemini_api_key", "gemini_voice", "gemini_live_model", "receptionist_name",
      "hotel_name", "hotel_city", "check_in_time", "check_out_time", "gst_percent",
      "wifi_name", "wifi_password", "public_base_url", "hotel_address", "hotel_phone",
      "cancellation_policy", "custom_instructions", "telegram_bot_token", "telegram_chat_id",
      "livekit_url", "livekit_api_key", "livekit_api_secret", "livekit_phone_number",
    ];
    const payload = {};
    for (const id of ids) {
      payload[id] = document.getElementById(`set_${id}`).value;
    }
    try {
      await api("/api/settings", { method: "PUT", body: JSON.stringify(payload) });
      document.getElementById("set_gemini_api_key").value = "";
      document.getElementById("set_telegram_bot_token").value = "";
      document.getElementById("set_livekit_api_secret").value = "";
      toast("Settings saved successfully!");
      loadSettings();
    } catch (err) {
      toast(err.message, "err");
    }
  });

  document.getElementById("btnTestTelegram").addEventListener("click", async () => {
    try {
      const res = await api("/api/settings/test-telegram", { method: "POST" });
      toast(res.message);
    } catch (err) {
      toast(err.message, "err", 5000);
    }
  });

  // Live WebSocket auto-refresh
  connectDashboardWs((msg) => {
    if (["service_created", "booking_created", "escalation_created"].includes(msg.type)) {
      playChime();
      toast(`Live Update: ${msg.type.replace("_", " ")}`);
    }
    const activeTab = document.querySelector(".tab-btn.active")?.dataset.tab;
    if (activeTab === "services" && msg.type.startsWith("service")) loadServices();
    if (activeTab === "bookings" && (msg.type.startsWith("booking") || msg.type.startsWith("room"))) loadBookings();
    if (activeTab === "rooms" && (msg.type.startsWith("room") || msg.type.startsWith("booking"))) loadRooms();
    if (activeTab === "escalations" && msg.type.startsWith("escalation")) loadEscalations();
    if (activeTab === "calls" && msg.type.startsWith("call")) loadCalls();
  });

  const initialTab = location.hash ? location.hash.slice(1) : "services";
  const validTabs = ["services", "bookings", "rooms", "calls", "escalations", "menu", "qrcodes", "settings"];
  activateTab(validTabs.includes(initialTab) ? initialTab : "services");
})();
