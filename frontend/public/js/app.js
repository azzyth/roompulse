import { STRINGS } from "./i18n.js";
import { cacheGet, cacheSet } from "./db.js";
import { playVoiceNudge } from "./speech.js";
import { runGGWaveRoomCheck } from "./ggwaveClient.js";

const state = {
  lang: localStorage.getItem("rp_lang") || "id",
  theme: localStorage.getItem("rp_theme") || "light",
  apiToken: new URLSearchParams(window.location.search).get("token") || localStorage.getItem("rp_token") || "",
  card: null,
  pairing: null,
  ntfyPreview: null,
  pomoSeconds: 25 * 60,
  pomoRunning: false,
  pomoTimer: null,
  ws: null,
};

const $ = (id) => document.getElementById(id);

function t(key) {
  return STRINGS[state.lang][key];
}

function showToast(msg) {
  const el = $("toast");
  el.textContent = msg;
  el.classList.add("show");
  clearTimeout(showToast._timer);
  showToast._timer = setTimeout(() => el.classList.remove("show"), 3200);
}

async function apiFetch(path, options = {}) {
  const headers = {
    "Content-Type": "application/json",
    ...(options.headers || {}),
  };
  if (state.apiToken) {
    headers.Authorization = `Bearer ${state.apiToken}`;
  }
  const resp = await fetch(path, { ...options, headers });
  if (!resp.ok) {
    const detail = await resp.text();
    throw new Error(`${resp.status}: ${detail}`);
  }
  return resp.json();
}

function applyTheme() {
  document.documentElement.setAttribute("data-theme", state.theme);
  localStorage.setItem("rp_theme", state.theme);
}

function applyStaticLabels() {
  document.documentElement.lang = state.lang;
  $("subtitle").textContent = t("subtitle");
  $("pair-btn").textContent = t("pairBtn");
  $("theme-btn").textContent = t("themeBtn");
  $("lang-btn").textContent = state.lang === "id" ? "ID → EN" : "EN → ID";
  $("card-section-title").textContent = t("cardSectionTitle");
  $("lbl-battery").textContent = t("batteryLabel");
  $("lbl-idle").textContent = t("idleLabel");
  $("lbl-tabs").textContent = t("tabsLabel");
  $("lbl-category").textContent = t("categoryLabel");
  $("lbl-next-steps").textContent = t("nextStepsTitle");
  $("lbl-why-now").textContent = t("whyNowTitle");
  $("lbl-priority").textContent = t("priorityLabel");
  $("lbl-confidence").textContent = t("confidenceLabel");
  $("lbl-latency").textContent = t("latencyLabel");
  $("act-resume").textContent = t("btnResume");
  $("act-snooze").textContent = t("btnSnooze");
  $("act-voice").textContent = t("btnVoice");
  $("act-lock").textContent = t("btnLock");
  $("act-sleep").textContent = t("btnSleep");
  $("act-helpful").textContent = `👍 ${t("btnHelpful")}`;
  $("act-dismiss").textContent = `👎 ${t("btnDismiss")}`;
  $("lbl-todo-title").textContent = t("todoTitle");
  $("todo-input").placeholder = t("todoPlaceholder");
  $("todo-add-btn").textContent = t("todoAdd");
  $("lbl-pomo-title").textContent = t("pomoTitle");
  $("pomo-work-btn").textContent = t("pomoWork");
  $("pomo-break-btn").textContent = t("pomoBreak");
  $("pomo-toggle").textContent = state.pomoRunning ? t("pomoPause") : t("pomoStart");
  $("pomo-reset").textContent = t("pomoReset");
  $("lbl-presence-title").textContent = t("presenceTitle");
  $("lbl-presence-help").textContent = t("presenceHelp");
  $("btn-heartbeat").textContent = t("btnHeartbeat");
  $("btn-gg-ultra").textContent = t("btnGGUltra");
  $("btn-gg-audible").textContent = t("btnGGAudible");
  $("sim-enter").textContent = t("simEnter");
  $("sim-leave").textContent = t("simLeave");
  $("sim-lowbatt").textContent = t("simLowBatt");
  $("sim-latenight").textContent = t("simLateNight");
  $("sim-media").textContent = t("simMedia");
  $("lbl-ml-title").textContent = t("mlTitle");
  $("lbl-ml-subtitle").textContent = t("mlSubtitle");
  $("lbl-ntfy-title").textContent = t("ntfyTitle");
  $("lbl-audit-title").textContent = t("auditTitle");
  $("lbl-pairing-title").textContent = t("pairingTitle");
  $("lbl-pairing-desc").textContent = t("pairingDesc");
  $("pair-close").textContent = t("pairingClose");
}

function renderPresence(presenceState, dryRun) {
  const pill = $("presence-pill");
  const txt = $("presence-text");
  pill.classList.remove("good", "warn", "danger");
  if (presenceState === "in_room") {
    pill.classList.add("good");
    txt.textContent = t("statusInRoom");
  } else if (presenceState === "away") {
    pill.classList.add("warn");
    txt.textContent = t("statusAway");
  } else {
    txt.textContent = t("statusCandidate");
  }
  const safety = $("safety-pill");
  safety.textContent = dryRun ? t("dryRunBadge") : t("livePowerBadge");
}

function renderCard(card) {
  if (!card) return;
  state.card = card;
  cacheSet("last_card", card);
  renderPresence(card.presence_state, card.dry_run);

  const trigMap = {
    enter_room: t("triggerEnter"),
    leave_room: t("triggerLeave"),
    manual_check: t("triggerManual"),
  };
  $("trigger-pill").textContent = trigMap[card.trigger] || card.trigger;
  $("verify-pill").textContent = card.verified_same_room
    ? `🔊 ${t("verifiedSameRoom")}`
    : `📶 ${t("wifiOnly")}`;
  $("verify-pill").className = card.verified_same_room ? "pill good" : "pill";

  $("card-headline").textContent = card.summary.headline;
  $("card-body").textContent = card.summary.body;

  const redEl = $("redacted-note");
  if (card.summary.redacted_count > 0) {
    redEl.textContent = t("redactedNote")(card.summary.redacted_count);
    redEl.style.display = "block";
  } else {
    redEl.style.display = "none";
  }

  const plugStr = card.system.is_plugged ? t("pluggedText") : t("unpluggedText");
  $("val-battery").textContent = `${card.system.battery_percent}% · ${plugStr}`;
  $("val-idle").textContent = `${Math.max(1, Math.round(card.system.idle_seconds / 60))}m`;
  $("val-tabs").textContent = String(card.system.open_tabs_count);
  $("val-category").textContent = card.summary.category;

  const stepsList = $("next-steps-list");
  stepsList.innerHTML = "";
  for (const step of card.summary.next_steps) {
    const li = document.createElement("li");
    li.textContent = step;
    stepsList.appendChild(li);
  }

  $("val-priority").textContent = `${card.prediction.recommended_ntfy_priority} / 5`;
  $("val-confidence").textContent = `${Math.round(card.prediction.probability * 100)}%`;
  $("val-latency").textContent = `${card.prediction.inference_ms.toFixed(3)} ms`;

  const reasonsWrap = $("ml-reasons");
  reasonsWrap.innerHTML = "";
  for (const r of card.prediction.reasons || []) {
    const row = document.createElement("div");
    row.className = "reason-row";
    const sign = r.impact >= 0 ? "+" : "−";
    const label = state.lang === "id" ? r.label_id : r.label_en;
    const widthPct = Math.min(100, Math.max(14, Math.round(Math.abs(r.impact) * 55)));
    row.innerHTML = `<span>${sign} ${label}</span><div class="reason-bar-wrap"><div class="reason-bar" style="width:${widthPct}%"></div></div>`;
    reasonsWrap.appendChild(row);
  }

  const kwWrap = $("card-keywords");
  kwWrap.innerHTML = "";
  for (const kw of card.summary.keywords || []) {
    const span = document.createElement("span");
    span.className = "tag";
    span.textContent = `#${kw}`;
    kwWrap.appendChild(span);
  }
}

function renderNtfyPreview(ntfyObj) {
  const box = $("ntfy-preview");
  if (!ntfyObj || !ntfyObj.payload) {
    box.textContent = t("ntfyEmpty");
    return;
  }
  const p = ntfyObj.payload;
  const btns = (p.actions || [])
    .map((a) => `<span class="pill">${a.label}</span>`)
    .join("");
  box.innerHTML = `
    <div style="display:flex;justify-content:space-between;gap:8px;margin-bottom:4px;">
      <strong>${p.title}</strong>
      <span class="tag">P${p.priority} · ${ntfyObj.mode}</span>
    </div>
    <div style="color:var(--muted);margin-bottom:6px;">${p.message}</div>
    <div class="ntfy-actions">${btns}</div>
  `;
}

async function loadMlReport() {
  try {
    const report = await apiFetch("/api/v1/ml/report");
    $("ml-selected-badge").textContent = `Winner: ${report.selected_model}`;
    const tbody = $("ml-table-body");
    const bars = $("ml-bars");
    tbody.innerHTML = "";
    bars.innerHTML = "";

    for (const m of report.models || []) {
      const isWinner = m.name === report.selected_model;
      const tr = document.createElement("tr");
      tr.innerHTML = `
        <td><strong>${m.name}</strong></td>
        <td>${m.val.pr_auc.toFixed(3)}</td>
        <td>${m.test.pr_auc.toFixed(3)}</td>
        <td>${m.test.f1.toFixed(3)}</td>
        <td>${m.test.ece.toFixed(3)}</td>
        <td>${m.latency_p95_ms.toFixed(3)}</td>
      `;
      tbody.appendChild(tr);

      const pct = Math.round(m.test.pr_auc * 100);
      const barItem = document.createElement("div");
      barItem.style.marginBottom = "8px";
      barItem.innerHTML = `
        <div style="display:flex;justify-content:space-between;font-size:12px;margin-bottom:3px;">
          <span>${m.name} <span style="color:var(--muted)">(${m.engine})</span></span>
          <span>Test PR-AUC: <strong>${pct}%</strong></span>
        </div>
        <div class="bar-track"><div class="bar-fill ${isWinner ? "winner" : ""}" style="width:${pct}%"></div></div>
      `;
      bars.appendChild(barItem);
    }
  } catch (err) {
    console.error("Failed to load ML report:", err);
  }
}

async function loadTodos() {
  try {
    const items = await apiFetch("/api/v1/todos");
    cacheSet("todos", items);
    renderTodos(items);
  } catch {
    const cached = await cacheGet("todos");
    if (cached) renderTodos(cached);
  }
}

function renderTodos(items) {
  const list = $("todo-list");
  list.innerHTML = "";
  for (const item of items) {
    const li = document.createElement("li");
    li.className = `todo-item${item.done ? " done" : ""}`;

    const cb = document.createElement("input");
    cb.type = "checkbox";
    cb.checked = Boolean(item.done);
    cb.addEventListener("change", async () => {
      await apiFetch(`/api/v1/todos/${item.id}`, {
        method: "PATCH",
        body: JSON.stringify({ done: cb.checked }),
      });
      await loadTodos();
    });

    const span = document.createElement("span");
    span.textContent = item.text;

    const del = document.createElement("button");
    del.className = "btn sm";
    del.type = "button";
    del.textContent = "×";
    del.addEventListener("click", async () => {
      await apiFetch(`/api/v1/todos/${item.id}`, { method: "DELETE" });
      await loadTodos();
    });

    li.append(cb, span, del);
    list.appendChild(li);
  }
}

async function loadAudit() {
  try {
    const [evRes, audRes] = await Promise.all([
      apiFetch("/api/v1/events?limit=8"),
      apiFetch("/api/v1/audit?limit=8"),
    ]);
    const lines = [];
    for (const a of audRes.audit || []) {
      lines.push(`[${a.ts.slice(11, 19)}] ACTION ${a.action} (${a.mode}) — ${a.message}`);
    }
    for (const e of evRes.events || []) {
      lines.push(`[${e.ts.slice(11, 19)}] ${e.event_type}: ${e.prev_state} → ${e.new_state} (${e.verification_method})`);
    }
    $("audit-log").innerHTML = lines.map((l) => `<div>${l}</div>`).join("") || "<div>—</div>";
  } catch {
    // Ignore transient log errors
  }
}

function updatePomoUI() {
  const m = String(Math.floor(state.pomoSeconds / 60)).padStart(2, "0");
  const s = String(state.pomoSeconds % 60).padStart(2, "0");
  $("pomo-display").textContent = `${m}:${s}`;
  $("pomo-toggle").textContent = state.pomoRunning ? t("pomoPause") : t("pomoStart");
}

function startPomodoro(minutes = 25) {
  clearInterval(state.pomoTimer);
  state.pomoSeconds = minutes * 60;
  state.pomoRunning = true;
  updatePomoUI();
  state.pomoTimer = setInterval(() => {
    if (state.pomoSeconds > 0) {
      state.pomoSeconds -= 1;
      updatePomoUI();
    } else {
      clearInterval(state.pomoTimer);
      state.pomoRunning = false;
      updatePomoUI();
      showToast(state.lang === "id" ? "Sesi fokus selesai! Istirahat 5 menit." : "Focus session done! Take a 5-min break.");
    }
  }, 1000);
}

function connectWs() {
  if (!state.apiToken) return;
  const proto = window.location.protocol === "https:" ? "wss" : "ws";
  const url = `${proto}://${window.location.host}/ws/events?token=${encodeURIComponent(state.apiToken)}`;
  const ws = new WebSocket(url);
  state.ws = ws;
  ws.onmessage = (evt) => {
    try {
      const msg = JSON.parse(evt.data);
      if (msg.data?.card) renderCard(msg.data.card);
      if (msg.data?.ntfy) renderNtfyPreview(msg.data.ntfy);
    } catch {
      // Ignore malformed frame
    }
  };
  ws.onclose = () => {
    setTimeout(connectWs, 4000);
  };
}

async function sendAction(action) {
  const res = await apiFetch("/api/v1/action", {
    method: "POST",
    body: JSON.stringify({
      action,
      snooze_minutes: 15,
      card_id: state.card?.card_id || null,
      trigger: state.card?.trigger || null,
    }),
  });
  if (action === "start_pomodoro") {
    startPomodoro(25);
  }
  const msg =
    (state.lang === "id" ? res.message_id : res.message_en) ||
    res.message ||
    t("feedbackSaved");
  showToast(msg);
  await loadAudit();
}

function bindEvents() {
  $("theme-btn").addEventListener("click", () => {
    state.theme = state.theme === "light" ? "dark" : "light";
    applyTheme();
  });

  $("lang-btn").addEventListener("click", async () => {
    state.lang = state.lang === "id" ? "en" : "id";
    localStorage.setItem("rp_lang", state.lang);
    applyStaticLabels();
    const card = await apiFetch(`/api/v1/card/current?lang=${state.lang}`);
    renderCard(card);
  });

  $("pair-btn").addEventListener("click", () => {
    if (state.pairing) {
      $("pairing-qr").src = state.pairing.qr_svg_url;
      $("pair-url").textContent = `${state.pairing.dashboard_url}/?token=${state.pairing.api_token}`;
      $("pair-alert-topic").textContent = state.pairing.ntfy_subscribe_url || state.pairing.ntfy_alert_topic;
      $("pair-cmd-topic").textContent = state.pairing.ntfy_cmd_topic;
    }
    $("pairing-modal").showModal();
  });
  $("pair-close").addEventListener("click", () => $("pairing-modal").close());

  $("act-resume").addEventListener("click", () => sendAction("start_pomodoro"));
  $("act-snooze").addEventListener("click", () => sendAction("snooze"));
  $("act-lock").addEventListener("click", () => sendAction("lock"));
  $("act-sleep").addEventListener("click", () => sendAction("sleep"));
  $("act-helpful").addEventListener("click", () => sendAction("feedback_helpful"));
  $("act-dismiss").addEventListener("click", () => sendAction("feedback_dismiss"));

  $("act-voice").addEventListener("click", async () => {
    const nudge = await apiFetch(`/api/v1/tts/nudge?lang=${state.lang}`, { method: "POST" });
    await playVoiceNudge(nudge);
    showToast(nudge.mode === "velvetvoice_wav" ? "VelvetVoice CPU" : t("voiceFallbackNote"));
  });

  $("btn-heartbeat").addEventListener("click", async () => {
    const res = await apiFetch(`/api/v1/presence/heartbeat?lang=${state.lang}`, {
      method: "POST",
      body: JSON.stringify({ device_id: "pwa-browser" }),
    });
    if (res.card) renderCard(res.card);
    if (res.ntfy) renderNtfyPreview(res.ntfy);
    showToast(`Wi-Fi Heartbeat → state: ${res.state}`);
    await loadAudit();
  });

  $("btn-gg-ultra").addEventListener("click", async () => {
    const out = await runGGWaveRoomCheck({ apiFetch, mode: "ultrasonic" });
    if (out.heartbeat.card) renderCard(out.heartbeat.card);
    showToast(t("ggwaveIssued")(out.token, out.mode));
    await loadAudit();
  });

  $("btn-gg-audible").addEventListener("click", async () => {
    const out = await runGGWaveRoomCheck({ apiFetch, mode: "audible" });
    if (out.heartbeat.card) renderCard(out.heartbeat.card);
    showToast(t("ggwaveIssued")(out.token, out.mode));
    await loadAudit();
  });

  document.querySelectorAll(".sim-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const scenario = btn.getAttribute("data-scenario");
      const res = await apiFetch("/api/v1/presence/simulate", {
        method: "POST",
        body: JSON.stringify({ scenario, lang: state.lang }),
      });
      if (res.card) renderCard(res.card);
      if (res.ntfy) renderNtfyPreview(res.ntfy);
      await loadAudit();
    });
  });

  $("todo-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const input = $("todo-input");
    const text = input.value.trim();
    if (!text) return;
    await apiFetch("/api/v1/todos", {
      method: "POST",
      body: JSON.stringify({ text, context_tag: state.card?.summary?.category || "general" }),
    });
    input.value = "";
    await loadTodos();
  });

  $("pomo-toggle").addEventListener("click", () => {
    if (state.pomoRunning) {
      clearInterval(state.pomoTimer);
      state.pomoRunning = false;
      updatePomoUI();
    } else {
      startPomodoro(Math.max(1, Math.ceil(state.pomoSeconds / 60)));
    }
  });
  $("pomo-reset").addEventListener("click", () => {
    clearInterval(state.pomoTimer);
    state.pomoRunning = false;
    state.pomoSeconds = 25 * 60;
    updatePomoUI();
  });
  $("pomo-work-btn").addEventListener("click", () => {
    clearInterval(state.pomoTimer);
    state.pomoRunning = false;
    state.pomoSeconds = 25 * 60;
    updatePomoUI();
  });
  $("pomo-break-btn").addEventListener("click", () => {
    clearInterval(state.pomoTimer);
    state.pomoRunning = false;
    state.pomoSeconds = 5 * 60;
    updatePomoUI();
  });
}

async function init() {
  applyTheme();
  applyStaticLabels();
  bindEvents();
  updatePomoUI();

  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  }

  try {
    const pairing = await fetch("/api/v1/pairing").then((r) => r.json());
    state.pairing = pairing;
    if (!state.apiToken && pairing.api_token) {
      state.apiToken = pairing.api_token;
      localStorage.setItem("rp_token", state.apiToken);
    }
    const card = await apiFetch(`/api/v1/card/current?lang=${state.lang}`);
    renderCard(card);
    renderNtfyPreview(null);
    await Promise.all([loadMlReport(), loadTodos(), loadAudit()]);
    connectWs();
  } catch (err) {
    const cached = await cacheGet("last_card");
    if (cached) renderCard(cached);
    console.error("Bootstrap error:", err);
  }
}

init();
