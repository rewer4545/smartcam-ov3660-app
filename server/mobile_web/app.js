"use strict";
const $ = id => document.getElementById(id);
const modeInfo = {
  disarmed: { label: "Tắt bảo vệ", hint: "Tắt bảo vệ: chỉ ghi nhận sự kiện, không bật còi." },
  home: { label: "Ở nhà", hint: "Ở nhà: báo khi phát hiện người lạ mặt rõ hoặc vào vùng cấm (2 giây)." },
  away: { label: "Vắng nhà", hint: "Vắng nhà: bảo vệ toàn diện, báo nhanh sau 2 giây rồi kêu còi." },
  night: { label: "Ban đêm", hint: "Ban đêm: phản ứng tức thì, báo sau 1 giây rồi kêu còi." }
};
const stages = {
  pet_unchecked: "Đã thấy thú, thiếu ảnh chụp lại", check: "Đang chụp kiểm tra",
  unclassified: "PIR chưa phân loại", cleared: "Đã kiểm tra", verify: "Đang xác minh",
  pre: "Cảnh báo trước", ring: "Đang cấp lệnh còi", known: "Đã hủy · người quen",
  stopped: "Chủ đã tắt", done: "Đã hết thời lượng"
};
const p2Labels = { person: "Có người", pet_only: "Chỉ có thú nuôi", no_target: "Cảnh trống", uncertain: "Chưa rõ" };
const sources = { pir: "Cảm biến PIR", serial: "Chụp tay", retry: "Chụp kiểm tra", vision: "Hình ảnh" };

const hasAndroid = typeof window.AndroidBridge === "object" && window.AndroidBridge !== null;
let state = {}, activeTab = "home", camera = "cam01", pollTimer = 0;
let liveMode = false, liveTimer = 0, liveRetry = 0, liveBusy = false, liveUrl = "";
let eventFilter = "all", pickedId = null, evSubMode = "videos", mobMedia = { status: {}, recordings: [], strangers: [] };
let people = [], peopleLoaded = false, photoQueue = [], badIdx = null, avatarNonce = Date.now();
let zoneRect = null, zoneVersion = 0, zonePhotoUrl = "", zoneReady = false, drag = null;

function toast(msg, err = false) {
  const el = $("toast");
  if (!msg) { el.hidden = true; return; }
  el.textContent = msg;
  el.className = err ? "sc-toast err" : "sc-toast";
  el.hidden = false;
}

function faceMsg(msg, err = false) {
  const el = $("face-msg");
  if (!msg) { el.hidden = true; return; }
  el.textContent = msg;
  el.className = err ? "sc-inline err" : "sc-inline";
  el.hidden = false;
}

async function api(path, body) {
  const opts = body === undefined
    ? { cache: "no-store" }
    : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  const res = await fetch(path, opts);
  const data = res.headers.get("Content-Type")?.includes("json") ? await res.json().catch(() => null) : null;
  if (res.status === 401) {
    stopPoll(); stopLive();
    showLogin(path.endsWith("/login") ? (data?.detail || "Mã bảo mật chưa đúng.") : "");
    const e = new Error(data?.detail || "Cần đăng nhập.");
    e.status = 401;
    throw e;
  }
  if (!res.ok) {
    const e = new Error(data?.detail || ("Lỗi máy chủ (" + res.status + ")."));
    e.status = res.status; e.data = data;
    throw e;
  }
  return data;
}

function showLogin(errMsg) {
  $("app-view").hidden = true;
  $("login-view").hidden = false;
  $("login-setup-btn").hidden = !hasAndroid;
  const box = $("login-err");
  box.textContent = errMsg || "";
  box.hidden = !errMsg;
}

function showApp() {
  $("login-view").hidden = true;
  $("app-view").hidden = false;
  $("android-switch-btn").hidden = !hasAndroid;
  $("android-setup-row").hidden = !hasAndroid;
  if ($("android-notif-row")) {
    $("android-notif-row").hidden = !(hasAndroid && typeof window.AndroidBridge.isAlertsEnabled === "function");
    refreshAndroidNotifBtn();
  }
  if (hasAndroid) {
    $("server-url-label").textContent = location.origin;
  }
}

function refreshAndroidNotifBtn() {
  if (!(hasAndroid && typeof window.AndroidBridge.isAlertsEnabled === "function")) return;
  const on = !!window.AndroidBridge.isAlertsEnabled();
  const btn = $("btn-toggle-alerts");
  if (btn) {
    btn.textContent = on ? "Đang bật" : "Đang tắt";
    btn.classList.toggle("sc-mini-primary", on);
  }
  const sub = $("notif-status-sub");
  if (sub) sub.textContent = on ? "Đang canh gác nền · tự báo ảnh người lạ & vùng cấm" : "Đã tắt thông báo nền trên điện thoại";
}

function mobIdentity(e) {
  const names = e.known_names || [];
  const reasons = e.reasons || [];
  const inZone = e.reason === "restricted_zone" || reasons.includes("restricted_zone");
  const kind = e.identity || (e.reason === "unknown_person" ? "stranger" : (e.stage === "known" ? "known" : (e.reason === "unverified_person" || e.label === "person" ? "unverified" : null)));
  if (kind === "stranger") return { kind: "stranger", badge: inZone ? "Người lạ · Vùng cấm" : "Người lạ", inZone };
  if (kind === "known") {
    const label = names.length ? "Người quen (" + names.join(", ") + ")" : "Người quen";
    return { kind: "known", badge: inZone ? label + " · Vùng cấm" : label, inZone };
  }
  if (kind === "unverified") return { kind: "unverified", badge: inZone ? "Vùng cấm · Chưa rõ mặt" : "Chưa rõ mặt", inZone };
  return { kind: null, badge: "", inZone };
}

function titleOf(e) {
  const id = mobIdentity(e);
  if (e.stage === "ring" && e.source === "vision") return (id.badge ? id.badge + " · " : "") + "Cảnh báo qua điện thoại";
  if (e.stage) {
    const st = e.stage === "known" ? "Đã hủy báo động" : (stages[e.stage] || e.stage);
    return id.badge ? id.badge + " · " + st : st;
  }
  if (id.badge) return id.badge;
  return p2Labels[e.label] || "Đang xử lý";
}
function toneOf(e) {
  const id = mobIdentity(e);
  if (id.kind === "stranger" || id.inZone || ["ring", "pre"].includes(e.stage)) return "red";
  if (id.kind === "known") return "green";
  if (id.kind === "unverified" || ["verify", "unclassified"].includes(e.stage) || e.label === "uncertain") return "amber";
  if (e.label === "pet_only") return "green";
  return "slate";
}
function fmtTime(ts) { return new Date(ts * 1000).toLocaleTimeString("vi-VN"); }

function switchTab(tab) {
  if (tab !== "home" && liveMode) stopLive();
  if (tab !== "faces") stopMobFaceCam();
  activeTab = tab;
  for (const b of document.querySelectorAll(".sc-nav-btn")) b.classList.toggle("active", b.dataset.tab === tab);
  for (const id of ["home", "faces", "events", "settings"]) $("tab-" + id).hidden = id !== tab;
  if (tab === "faces") loadFaces().catch(() => {});
  if (tab === "events") { renderEvents(); loadMobileMedia().catch(() => {}); }
}

window.__ovBack = function () {
  if (activeTab !== "home") { switchTab("home"); return true; }
  return false;
};

/* ---------- LIVE STREAM WITH 6s AUTO-RECONNECT ---------- */
function stopLive() {
  liveMode = false; liveBusy = false;
  if (liveTimer) { clearInterval(liveTimer); liveTimer = 0; }
  if (liveRetry) { clearTimeout(liveRetry); liveRetry = 0; }
  if (liveUrl) { URL.revokeObjectURL(liveUrl); liveUrl = ""; }
  const s = $("live-stream");
  s.onload = s.onerror = null; s.removeAttribute("src"); s.hidden = true;
  $("live-btn").classList.remove("on");
  $("live-btn").lastElementChild.textContent = "Xem trực tiếp";
  $("viewer-label").textContent = "Khung hình gần nhất";
  renderHomePhoto();
}

async function pull1Fps() {
  if (!liveMode || liveBusy) return;
  liveBusy = true;
  try {
    const res = await fetch("/mobile/preview?camera=" + encodeURIComponent(camera) + "&t=" + Date.now(), { cache: "no-store" });
    if (!res.ok || !liveMode) return;
    const next = URL.createObjectURL(await res.blob());
    const prev = liveUrl; liveUrl = next;
    const img = $("home-photo");
    img.src = next; img.hidden = false; $("home-empty").hidden = true;
    const badge = $("frame-badge");
    badge.textContent = "LIVE · 1 fps · " + new Date().toLocaleTimeString("vi-VN");
    badge.className = "sc-frame-badge live"; badge.hidden = false;
    if (prev) URL.revokeObjectURL(prev);
  } catch {} finally { liveBusy = false; }
}

function connectMjpeg() {
  if (!liveMode) return;
  const s = $("live-stream"), img = $("home-photo"), badge = $("frame-badge");
  s.onload = () => {
    if (!liveMode) return;
    if (liveTimer) { clearInterval(liveTimer); liveTimer = 0; }
    if (liveRetry) { clearTimeout(liveRetry); liveRetry = 0; }
    img.hidden = true; $("home-empty").hidden = true; s.hidden = false;
    $("viewer-label").textContent = "Video trực tiếp (MJPEG)";
    badge.textContent = "LIVE · MJPEG"; badge.className = "sc-frame-badge live"; badge.hidden = false;
  };
  s.onerror = () => {
    if (!liveMode) return;
    s.hidden = true; s.removeAttribute("src");
    $("viewer-label").textContent = "Xem trực tiếp (1 fps · đang nối lại)";
    pull1Fps();
    if (!liveTimer) liveTimer = setInterval(pull1Fps, 1000);
    if (!liveRetry) liveRetry = setTimeout(() => { liveRetry = 0; connectMjpeg(); }, 6000);
  };
  s.src = "/mobile/stream?camera=" + encodeURIComponent(camera) + "&t=" + Date.now();
}

function toggleLive() {
  if (liveMode) { stopLive(); return; }
  liveMode = true;
  $("live-btn").classList.add("on");
  $("live-btn").lastElementChild.textContent = "Đang trực tiếp";
  $("viewer-label").textContent = "Đang kết nối MJPEG…";
  $("home-photo").hidden = true; $("home-empty").hidden = false;
  $("home-empty-text").textContent = "Đang kết nối luồng trực tiếp từ ESP32…";
  connectMjpeg();
}

/* ---------- STATE RENDERING ---------- */
function activePhotoEvent() {
  const events = state.events || [];
  if (pickedId) {
    const f = events.find(e => e.id === pickedId && e.photo);
    if (f) return f;
  }
  return events.find(e => e.photo) || null;
}

function renderHomePhoto() {
  if (liveMode) return;
  const ev = activePhotoEvent();
  const img = $("home-photo"), empty = $("home-empty"), badge = $("frame-badge");
  if (ev) {
    const src = "/mobile/photo?camera=" + encodeURIComponent(camera) + "&event=" + encodeURIComponent(ev.id) + "&annotated=1";
    if (img.dataset.src !== src) { img.dataset.src = src; img.src = src; }
    img.hidden = false; empty.hidden = true;
    badge.textContent = titleOf(ev); badge.className = "sc-frame-badge"; badge.hidden = false;
  } else {
    img.hidden = true; empty.hidden = false; badge.hidden = true;
    $("home-empty-text").textContent = "Chưa có ảnh sự kiện";
  }
}

function renderState() {
  const cams = state.cameras || [camera];
  const sel = $("cam-select");
  if (JSON.stringify([...sel.options].map(o => o.value)) !== JSON.stringify(cams)) {
    sel.replaceChildren(...cams.map(c => new Option(c, c)));
    if (cams.includes(camera)) sel.value = camera;
    else camera = sel.value || "cam01";
  }
  const m = state.mode || "away";
  const info = modeInfo[m] || modeInfo.away;
  $("header-sub").textContent = info.label + " · Trực tiếp PC";
  $("mode-pill").textContent = info.label;
  $("mode-hint").textContent = info.hint;
  for (const b of document.querySelectorAll(".sc-mode-btn")) b.classList.toggle("active", b.dataset.mode === m);

  $("online-pill").classList.toggle("on", !!state.online);
  $("online-text").textContent = state.online ? "Trực tuyến" : "Ngoại tuyến";

  const active = state.active;
  const danger = !!(active && ["pre", "ring"].includes(active.stage));
  const warn = !!(active && !danger);
  $("alert-bar").className = "sc-alert-bar " + (danger ? "danger" : warn ? "warn" : "safe");
  $("alert-title").textContent = active ? (danger ? "Cảnh báo đang hoạt động" : "Đang kiểm tra sự kiện") : "Hệ thống ổn định";
  $("alert-desc").textContent = active ? titleOf(active) : "Chưa có cảnh báo đang hoạt động.";

  const issue = state.scene?.issue || "";
  $("scene-warn").hidden = !issue;
  if (issue) {
    $("scene-warn-text").textContent = issue === "scene_obscured"
      ? "Ảnh tối hoặc đồng màu kéo dài. Kiểm tra ống kính và đèn."
      : "Khung cảnh đã thay đổi kéo dài. Kiểm tra hướng camera.";
  }

  const count = typeof state.people_count === "number" ? state.people_count : people.length;
  $("nudge-faces").hidden = count > 0;
  const navBadge = $("nav-faces-badge");
  navBadge.textContent = String(count);
  navBadge.hidden = count === 0;

  renderHomePhoto();
  renderMobRecBar(state.recording);
  if (activeTab === "events") {
    renderEvents();
    if (evSubMode !== "events") loadMobileMedia().catch(() => {});
  }
}

/* ---------- MOBILE RECORDINGS & STRANGER GALLERY ---------- */
const mobTriggers = { motion: "Chuyển động", pir: "PIR", stranger: "Người lạ", manual: "Thủ công" };
function fmtDur(sec) {
  const s = Math.max(0, Math.round(sec || 0)), m = Math.floor(s / 60), r = s % 60;
  return m > 0 ? m + "p" + String(r).padStart(2, "0") + "s" : r + "s";
}
function fmtBytes(b) {
  if (!b) return "";
  return b >= 1048576 ? (b / 1048576).toFixed(1) + " MB" : Math.max(1, Math.round(b / 1024)) + " KB";
}
function renderMobRecBar(st) {
  const recOn = !!(st && st.recording);
  const autoOn = st ? !!st.auto_record : true;
  const el = $("mob-rec-status");
  el.classList.toggle("on", recOn);
  el.lastElementChild.textContent = recOn
    ? "Đang ghi (" + fmtDur(st.active_duration_s) + ")"
    : (autoOn ? "Tự ghi chuyển động" : "Tự ghi: Đang tắt");
  $("mob-auto-btn").textContent = autoOn ? "Tự ghi: Bật" : "Tự ghi: Tắt";
  const btn = $("mob-rec-btn");
  btn.classList.toggle("on", recOn);
  btn.textContent = recOn ? "Dừng ghi" : "Ghi ngay";
}
function switchEvSubMode(mode) {
  evSubMode = mode;
  for (const b of document.querySelectorAll(".sc-seg-btn")) b.classList.toggle("active", b.dataset.evMode === mode);
  $("sub-media").hidden = mode === "events";
  $("sub-events").hidden = mode !== "events";
  if (mode === "events") {
    renderEvents();
  } else {
    renderMobileMedia();
    loadMobileMedia().catch(() => {});
  }
}
function openMobVideo(r) {
  const url = "/mobile/recordings/video?camera=" + encodeURIComponent(camera) + "&id=" + encodeURIComponent(r.id);
  const v = $("mob-video"), im = $("mob-stranger-img");
  im.hidden = true; im.removeAttribute("src");
  v.hidden = false; v.src = url; v.play().catch(() => {});
  $("mob-player-title").textContent = fmtTime(r.started_at) + " · " + fmtDur(r.duration_s);
  $("mob-dl-link").href = url + "&download=1";
  $("mob-player-card").hidden = false;
}
function openMobPhoto(filename, titleText) {
  const url = "/mobile/recordings/photo?camera=" + encodeURIComponent(camera) + "&file=" + encodeURIComponent(filename);
  const v = $("mob-video"), im = $("mob-stranger-img");
  v.pause(); v.removeAttribute("src"); v.hidden = true;
  im.hidden = false; im.src = url;
  $("mob-player-title").textContent = titleText || "Ảnh người lạ";
  $("mob-dl-link").href = url + "&download=1";
  $("mob-player-card").hidden = false;
}
function renderMobileMedia() {
  const st = mobMedia.status || {};
  renderMobRecBar(st);
  $("mob-disk-info").textContent = "Đã dùng " + (st.disk_mb || 0) + " MB / " + (st.max_gb || 5) + " GB · " +
    (st.streaming ? "Stream Hub đang hoạt động" : "Đang chờ luồng từ ESP32");
  const vList = $("mob-video-list"), sGrid = $("mob-stranger-grid");
  if (evSubMode === "strangers") {
    $("mob-media-heading").textContent = "Ảnh chụp người lạ (" + (mobMedia.strangers || []).length + ")";
    vList.hidden = true; sGrid.hidden = false;
    sGrid.replaceChildren();
    const snaps = mobMedia.strangers || [];
    if (!snaps.length) {
      const p = document.createElement("p"); p.className = "sc-empty-list"; p.textContent = "Chưa có ảnh người lạ nào.";
      sGrid.append(p); return;
    }
    for (const s of snaps) {
      const item = document.createElement("div"); item.className = "sc-stranger-item";
      const im = document.createElement("img");
      im.src = "/mobile/recordings/photo?camera=" + encodeURIComponent(camera) + "&file=" + encodeURIComponent(s.filename);
      im.alt = s.label || "Ảnh người lạ";
      im.onclick = () => openMobPhoto(s.filename, (s.label || "Người lạ") + " · " + fmtTime(s.created_at));
      const cap = document.createElement("div"); cap.className = "sc-stranger-cap";
      const tag = document.createElement("div"); tag.className = "sc-stranger-tag"; tag.textContent = s.label || "Người lạ";
      const tm = document.createElement("div"); tm.className = "sc-stranger-time"; tm.textContent = new Date(s.created_at * 1000).toLocaleString("vi-VN");
      cap.append(tag, tm); item.append(im, cap); sGrid.append(item);
    }
    return;
  }
  $("mob-media-heading").textContent = "Video ghi hình (" + (mobMedia.recordings || []).length + ")";
  vList.hidden = false; sGrid.hidden = true;
  vList.replaceChildren();
  const recs = mobMedia.recordings || [];
  if (!recs.length) {
    const p = document.createElement("p"); p.className = "sc-empty-list";
    p.textContent = "Chưa có video nào. Hệ thống sẽ tự quay MP4 ngay khi có chuyển động.";
    vList.append(p); return;
  }
  for (const r of recs) {
    const li = document.createElement("li"); li.className = "sc-ev-row";
    const dot = document.createElement("span");
    dot.className = "sc-ev-dot " + (r.status === "recording" ? "amber" : (r.stranger ? "red" : "green"));
    const body = document.createElement("div"); body.className = "sc-ev-body";
    const t = document.createElement("div"); t.className = "sc-ev-title";
    t.textContent = new Date(r.started_at * 1000).toLocaleString("vi-VN");
    const meta = document.createElement("div"); meta.className = "sc-ev-meta";
    meta.textContent = (mobTriggers[r.trigger] || r.trigger) + " · " +
      (r.status === "recording" ? "Đang quay…" : fmtDur(r.duration_s) + " · " + fmtBytes(r.size_bytes));
    body.append(t, meta);
    li.append(dot, body);
    if (r.stranger) {
      const chip = document.createElement("span"); chip.className = "sc-rec-chip"; chip.textContent = "Người lạ";
      li.append(chip);
    }
    if (r.status === "ready") {
      li.onclick = () => openMobVideo(r);
      const tag = document.createElement("span"); tag.className = "sc-ev-tag"; tag.textContent = "Phát";
      li.append(tag);
    }
    vList.append(li);
  }
}
async function loadMobileMedia() {
  mobMedia = await api("/mobile/recordings?camera=" + encodeURIComponent(camera));
  renderMobileMedia();
}
async function mobRecControl(action) {
  const res = await api("/mobile/recordings/control", { camera, action });
  state.recording = res.status;
  renderMobRecBar(res.status);
  if (activeTab === "events") loadMobileMedia().catch(() => {});
}

function renderEvents() {
  const all = state.events || [];
  const rows = all.filter(e => {
    const id = mobIdentity(e);
    if (eventFilter === "all") return true;
    if (eventFilter === "stranger") return id.kind === "stranger" || id.kind === "unverified" || id.inZone;
    if (eventFilter === "known") return id.kind === "known";
    if (eventFilter === "alert") return ["ring", "pre", "verify", "unclassified"].includes(e.stage);
    if (eventFilter === "person") return !!id.kind || e.label === "person" || e.stage === "known";
    if (eventFilter === "pet") return e.label === "pet_only" || e.stage === "pet_unchecked";
    return true;
  });
  $("ev-count").textContent = rows.length + " mục";
  const ev = activePhotoEvent();
  if (ev) {
    $("ev-preview-card").hidden = false;
    $("ev-preview-time").textContent = fmtTime(ev.at);
    $("ev-preview-img").src = "/mobile/photo?camera=" + encodeURIComponent(camera) + "&event=" + encodeURIComponent(ev.id) + "&annotated=1";
    $("ev-preview-badge").textContent = titleOf(ev);
  } else {
    $("ev-preview-card").hidden = true;
  }
  const ul = $("ev-list");
  ul.replaceChildren();
  if (!rows.length) {
    const p = document.createElement("p");
    p.className = "sc-empty-list"; p.textContent = "Không có sự kiện nào trong mục này.";
    ul.append(p); return;
  }
  for (const e of rows) {
    const li = document.createElement("li");
    li.className = "sc-ev-row" + (ev && ev.id === e.id ? " selected" : "");
    if (e.photo) li.onclick = () => { pickedId = e.id; renderEvents(); renderHomePhoto(); };
    const dot = document.createElement("span");
    dot.className = "sc-ev-dot " + toneOf(e);
    const body = document.createElement("div");
    body.className = "sc-ev-body";
    const t = document.createElement("div");
    t.className = "sc-ev-title"; t.textContent = titleOf(e);
    const meta = document.createElement("div");
    meta.className = "sc-ev-meta"; meta.textContent = fmtTime(e.at) + " · " + (sources[e.source] || e.source);
    body.append(t, meta);
    li.append(dot, body);
    const id = mobIdentity(e);
    if (id.kind) {
      const chip = document.createElement("span");
      chip.className = "sc-id-chip sc-id-" + (id.inZone && id.kind !== "known" ? "stranger" : id.kind);
      chip.textContent = id.kind === "stranger" ? "Người lạ" : (id.kind === "known" ? "Người quen" : "Chưa rõ");
      li.append(chip);
    }
    if (e.photo) {
      const tag = document.createElement("span");
      tag.className = "sc-ev-tag"; tag.textContent = "Ảnh";
      li.append(tag);
    }
    ul.append(li);
  }
}

async function poll() {
  try {
    state = await api("/mobile/state?camera=" + encodeURIComponent(camera));
    showApp();
    renderState();
    if (!peopleLoaded) { peopleLoaded = true; loadFaces().catch(() => {}); }
  } catch (err) {
    if (err.status !== 401) toast("Mất kết nối tạm thời tới PC — đang thử lại…", true);
  }
}

function startPoll() {
  stopPoll();
  poll();
  pollTimer = setInterval(poll, 3000);
}
function stopPoll() { if (pollTimer) { clearInterval(pollTimer); pollTimer = 0; } }

/* ---------- FAMILIAR FACES ---------- */
function compressBlob(blob) {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(blob);
    const img = new Image();
    img.onload = () => {
      try {
        const maxSide = 1280;
        let w = img.naturalWidth, h = img.naturalHeight;
        if (Math.max(w, h) > maxSide) {
          const s = maxSide / Math.max(w, h);
          w = Math.max(1, Math.round(w * s)); h = Math.max(1, Math.round(h * s));
        }
        const c = document.createElement("canvas");
        c.width = w; c.height = h;
        c.getContext("2d").drawImage(img, 0, 0, w, h);
        const out = c.toDataURL("image/jpeg", 0.88);
        URL.revokeObjectURL(url);
        resolve(out);
      } catch (e) { URL.revokeObjectURL(url); reject(e); }
    };
    img.onerror = () => { URL.revokeObjectURL(url); reject(new Error("Không đọc được ảnh.")); };
    img.src = url;
  });
}

function renderQueue() {
  const n = photoQueue.length;
  $("q-count").textContent = n + " / 12 ảnh";
  $("btn-clear-q").hidden = n === 0;
  $("btn-enroll").disabled = false;
  const grid = $("q-grid");
  grid.replaceChildren();
  photoQueue.forEach((src, i) => {
    const box = document.createElement("div");
    box.className = "sc-q-item" + (badIdx === i + 1 ? " bad" : "");
    const im = document.createElement("img"); im.src = src; im.alt = "Ảnh #" + (i + 1);
    const num = document.createElement("span"); num.className = "sc-q-num"; num.textContent = "#" + (i + 1);
    const del = document.createElement("button"); del.type = "button"; del.className = "sc-q-del"; del.textContent = "×";
    del.onclick = () => { photoQueue.splice(i, 1); badIdx = null; renderQueue(); };
    box.append(im, num, del); grid.append(box);
  });
}

function renderPeople() {
  $("btn-reload-faces").textContent = people.length + " người · Làm mới";
  const badge = $("nav-faces-badge");
  badge.textContent = String(people.length); badge.hidden = people.length === 0;
  $("nudge-faces").hidden = people.length > 0;
  const box = $("people-box");
  box.replaceChildren();
  if (!people.length) {
    const p = document.createElement("p"); p.className = "sc-empty-list";
    p.textContent = "Chưa có người quen nào. Hãy thêm 2–12 ảnh ở khung trên.";
    box.append(p); return;
  }
  const ul = document.createElement("ul"); ul.className = "sc-people";
  for (const p of people) {
    const li = document.createElement("li"); li.className = "sc-person";
    const av = document.createElement("div"); av.className = "sc-avatar";
    if (p.avatar) {
      const im = document.createElement("img");
      im.src = "/mobile/faces/avatar?name=" + encodeURIComponent(p.name) + "&v=" + avatarNonce;
      im.alt = p.name;
      im.onerror = () => { av.textContent = p.name.slice(0, 1).toUpperCase(); };
      av.append(im);
    } else av.textContent = p.name.slice(0, 1).toUpperCase();
    const info = document.createElement("div"); info.className = "sc-person-info";
    const nm = document.createElement("div"); nm.className = "sc-person-name"; nm.textContent = p.name;
    const mt = document.createElement("div"); mt.className = "sc-person-meta"; mt.textContent = p.samples + " ảnh mẫu · Đang kích hoạt";
    info.append(nm, mt);
    const edit = document.createElement("button"); edit.type = "button"; edit.className = "sc-mini-btn"; edit.textContent = "Sửa";
    edit.onclick = () => { $("face-name").value = p.name; renderQueue(); faceMsg("Đã chọn \"" + p.name + "\" — thêm ảnh mới để cập nhật."); };
    const del = document.createElement("button"); del.type = "button"; del.className = "sc-mini-btn sc-mini-del"; del.textContent = "Xóa";
    del.onclick = async () => {
      if (!window.confirm("Xóa người quen \"" + p.name + "\"?")) return;
      try {
        const res = await api("/mobile/faces/delete", { name: p.name });
        people = res.people || []; renderPeople(); toast("Đã xóa \"" + p.name + "\".");
      } catch (e) { toast(e.message, true); }
    };
    li.append(av, info, edit, del); ul.append(li);
  }
  box.append(ul);
}

async function loadFaces() {
  const data = await api("/mobile/faces");
  people = data.people || [];
  renderPeople();
}

/* ---------- ZONE EDITOR ---------- */
function drawZoneBox() {
  const el = $("zone-rect");
  if (!zoneRect) { el.hidden = true; return; }
  const [x, y, r, b] = zoneRect;
  el.style.left = (x * 100) + "%"; el.style.top = (y * 100) + "%";
  el.style.width = ((r - x) * 100) + "%"; el.style.height = ((b - y) * 100) + "%";
  el.hidden = false;
  $("btn-save-zone").disabled = false;
}
function closeZone() {
  $("zone-editor").hidden = true; $("zone-desc").hidden = false; $("btn-open-zone").hidden = false;
  if (zonePhotoUrl) { URL.revokeObjectURL(zonePhotoUrl); zonePhotoUrl = ""; }
  drag = null; zoneReady = false;
}
async function openZone() {
  try {
    const z = (await api("/mobile/zone?camera=" + encodeURIComponent(camera))).zone;
    let res = await fetch("/mobile/preview?camera=" + encodeURIComponent(camera) + "&raw=1&t=" + Date.now(), { cache: "no-store" });
    if (!res.ok) {
      const ev = activePhotoEvent();
      if (ev) res = await fetch("/mobile/photo?camera=" + encodeURIComponent(camera) + "&event=" + encodeURIComponent(ev.id), { cache: "no-store" });
    }
    if (!res.ok) throw new Error("Chưa có ảnh mẫu từ camera.");
    if (zonePhotoUrl) URL.revokeObjectURL(zonePhotoUrl);
    zonePhotoUrl = URL.createObjectURL(await res.blob());
    zoneRect = z.rect ? z.rect.slice() : null;
    zoneVersion = z.version || 0;
    zoneReady = false;
    const im = $("zone-img");
    im.onload = () => { zoneReady = true; drawZoneBox(); };
    im.src = zonePhotoUrl;
    $("zone-desc").hidden = true; $("btn-open-zone").hidden = true; $("zone-editor").hidden = false;
    drawZoneBox();
  } catch (e) { toast(e.message, true); }
}
function zPoint(e) {
  const b = $("zone-draw").getBoundingClientRect();
  return [Math.max(0, Math.min(1, (e.clientX - b.left) / b.width)), Math.max(0, Math.min(1, (e.clientY - b.top) / b.height))];
}
$("zone-draw").onpointerdown = e => {
  if (!zoneReady) return;
  e.preventDefault(); $("zone-draw").setPointerCapture(e.pointerId);
  drag = { start: zPoint(e), prior: zoneRect }; zoneRect = null; drawZoneBox();
};
$("zone-draw").onpointermove = e => {
  if (!drag) return;
  const [x, y] = drag.start, [a, b] = zPoint(e);
  zoneRect = [Math.min(x, a), Math.min(y, b), Math.max(x, a), Math.max(y, b)];
  drawZoneBox();
};
$("zone-draw").onpointerup = $("zone-draw").onpointercancel = () => {
  if (!drag) return;
  if (!zoneRect || zoneRect[2] - zoneRect[0] < .01 || zoneRect[3] - zoneRect[1] < .01) zoneRect = drag.prior;
  drag = null; drawZoneBox();
};

/* ---------- BINDINGS ---------- */
for (const b of document.querySelectorAll(".sc-nav-btn")) b.onclick = () => switchTab(b.dataset.tab);
for (const b of document.querySelectorAll(".sc-mode-btn")) {
  b.onclick = async () => {
    try {
      await api("/mobile/mode", { camera, mode: b.dataset.mode });
      toast("Đã chuyển chế độ: " + (modeInfo[b.dataset.mode]?.label || b.dataset.mode));
      poll();
    } catch (e) { toast(e.message, true); }
  };
}
for (const b of document.querySelectorAll(".sc-filter")) {
  b.onclick = () => {
    eventFilter = b.dataset.filter;
    for (const x of document.querySelectorAll(".sc-filter")) x.classList.toggle("active", x === b);
    renderEvents();
  };
}
for (const b of document.querySelectorAll(".sc-seg-btn")) b.onclick = () => switchEvSubMode(b.dataset.evMode);
$("mob-rec-btn").onclick = async () => {
  try {
    const on = !!(state.recording && state.recording.recording);
    await mobRecControl(on ? "stop" : "start");
    toast(on ? "Đã dừng ghi hình và lưu video." : "Đã bắt đầu ghi hình trực tiếp.");
  } catch (e) { toast(e.message, true); }
};
$("mob-auto-btn").onclick = async () => {
  try {
    const on = state.recording ? !!state.recording.auto_record : true;
    await mobRecControl(on ? "auto_off" : "auto_on");
    toast(on ? "Đã tắt tự ghi chuyển động." : "Đã bật tự ghi chuyển động.");
  } catch (e) { toast(e.message, true); }
};
$("mob-media-refresh").onclick = () => loadMobileMedia().catch(e => toast(e.message, true));
$("mob-player-close").onclick = () => {
  const v = $("mob-video"); v.pause(); v.removeAttribute("src"); v.hidden = true;
  const im = $("mob-stranger-img"); im.removeAttribute("src"); im.hidden = true;
  $("mob-player-card").hidden = true;
};
$("cam-select").onchange = () => { camera = $("cam-select").value; pickedId = null; if (liveMode) stopLive(); poll(); };
$("nudge-faces").onclick = () => switchTab("faces");
$("live-btn").onclick = toggleLive;
$("btn-silence").onclick = async () => { try { await api("/mobile/silence", { camera }); toast("Đã gửi lệnh tắt còi & đèn."); } catch (e) { toast(e.message, true); } };
$("btn-test").onclick = async () => { try { await api("/mobile/test", { camera }); toast("Đã gửi lệnh thử còi 3 giây."); } catch (e) { toast(e.message, true); } };
$("btn-go-zone").onclick = () => { switchTab("settings"); openZone(); };
$("btn-open-zone").onclick = openZone;
$("btn-close-zone").onclick = closeZone;
$("btn-save-zone").onclick = async () => {
  if (!zoneRect) return;
  try { await api("/mobile/zone", { camera, rect: zoneRect, version: zoneVersion }); closeZone(); toast("Đã lưu vùng cấm."); poll(); }
  catch (e) { toast(e.status === 409 ? "Vùng vừa đổi trên máy khác, hãy mở lại." : e.message, true); }
};
$("btn-del-zone").onclick = async () => {
  try { await api("/mobile/zone", { camera, rect: null, version: zoneVersion }); closeZone(); toast("Đã xóa vùng cấm."); poll(); }
  catch (e) { toast(e.message, true); }
};
async function doResetRef() {
  if (!window.confirm("Dùng khung hình hiện tại làm cảnh chuẩn mới?")) return;
  try { await api("/mobile/reference", { camera, reset: true }); toast("Đã yêu cầu học lại khung cảnh chuẩn."); }
  catch (e) { toast(e.message, true); }
}
$("scene-reset-quick").onclick = doResetRef;
$("btn-reset-ref").onclick = doResetRef;

let mobFaceCamOn = false;
function stopMobFaceCam() {
  mobFaceCamOn = false;
  const im = $("mob-face-cam"), wrap = $("mob-face-cam-wrap"), btn = $("btn-face-cam");
  if (im) { im.onerror = null; im.removeAttribute("src"); }
  if (wrap) wrap.hidden = true;
  if (btn) btn.textContent = "Mở khung ngắm OV3660";
}
$("btn-face-cam").onclick = () => {
  if (mobFaceCamOn) { stopMobFaceCam(); return; }
  mobFaceCamOn = true;
  $("mob-face-cam-wrap").hidden = false;
  $("btn-face-cam").textContent = "Đóng khung ngắm";
  const im = $("mob-face-cam");
  im.onerror = () => { if (mobFaceCamOn) faceMsg("Đang chờ luồng từ OV3660…", true); };
  im.src = "/mobile/stream?camera=" + encodeURIComponent(camera) + "&t=" + Date.now();
};

$("face-name").oninput = $("face-name").onchange = renderQueue;
$("btn-pick-files").onclick = () => $("face-picker").click();
$("face-picker").onchange = async e => {
  faceMsg(""); badIdx = null;
  let added = 0, rej = "";
  for (const f of [...(e.target.files || [])]) {
    if (photoQueue.length >= 12) break;
    try {
      const dataUrl = await compressBlob(f);
      const chk = await api("/mobile/faces/check", { image: dataUrl });
      if (!chk.ok) { rej = chk.detail || "Ảnh chưa đạt chuẩn khuôn mặt."; continue; }
      photoQueue.push(dataUrl); added++;
    } catch (err) { rej = err.message || "Không đọc được ảnh."; }
  }
  e.target.value = ""; renderQueue();
  if (added > 0 && !rej) faceMsg("✓ Đã thêm " + added + " ảnh đạt chuẩn (tổng " + photoQueue.length + " ảnh).");
  else if (added > 0 && rej) faceMsg("Đã thêm " + added + " ảnh đạt · Bỏ qua ảnh chưa đạt: " + rej, true);
  else if (rej) faceMsg(rej, true);
};
$("btn-snap-cam").onclick = async () => {
  if (photoQueue.length >= 12) { faceMsg("Đã đủ 12 ảnh.", true); return; }
  const btn = $("btn-snap-cam"); btn.disabled = true; btn.textContent = "Đang chụp…"; faceMsg("");
  try {
    const res = await fetch("/mobile/preview?camera=" + encodeURIComponent(camera) + "&raw=1&t=" + Date.now(), { cache: "no-store" });
    if (!res.ok) throw new Error("Camera chưa có ảnh mới.");
    const dataUrl = await compressBlob(await res.blob());
    const chk = await api("/mobile/faces/check", { image: dataUrl });
    if (!chk.ok) { faceMsg("Chưa lưu ảnh vừa chụp — " + (chk.detail || "Ảnh chưa đạt chuẩn."), true); return; }
    photoQueue.push(dataUrl);
    badIdx = null; renderQueue(); faceMsg("✓ " + (chk.detail || "Ảnh đạt chuẩn") + " (" + photoQueue.length + " ảnh).");
  } catch (e) { faceMsg(e.message, true); } finally { btn.disabled = false; btn.textContent = "Chụp từ OV3660"; }
};
$("btn-clear-q").onclick = () => { photoQueue = []; badIdx = null; faceMsg(""); renderQueue(); };
$("btn-enroll").onclick = async () => {
  const name = $("face-name").value.trim();
  if (!name) { faceMsg("Hãy nhập tên người quen vào ô phía trên trước khi đăng ký.", true); $("face-name").focus(); return; }
  if (photoQueue.length < 2) { faceMsg("Cần ít nhất 2 ảnh đạt chuẩn khuôn mặt (hiện có " + photoQueue.length + " ảnh).", true); return; }
  const btn = $("btn-enroll"); btn.disabled = true; btn.textContent = "Đang kiểm tra & lưu…"; faceMsg(""); badIdx = null;
  try {
    const res = await api("/mobile/faces", { name, images: photoQueue });
    people = res.people || []; avatarNonce = Date.now(); photoQueue = []; $("face-name").value = "";
    stopMobFaceCam();
    renderQueue(); renderPeople();
    faceMsg("Đã lưu \"" + res.person.name + "\" (" + res.person.samples + " ảnh). Có hiệu lực ngay!");
  } catch (e) {
    if (e.data?.photo_index) { badIdx = e.data.photo_index; renderQueue(); }
    faceMsg(e.message, true);
  } finally { btn.disabled = false; btn.textContent = "Đăng ký người quen"; renderQueue(); }
};
$("btn-reload-faces").onclick = () => loadFaces().catch(e => toast(e.message, true));

if (hasAndroid) {
  $("android-switch-btn").onclick = () => window.AndroidBridge.openSetup();
  $("btn-open-setup").onclick = () => window.AndroidBridge.openSetup();
  $("login-setup-btn").onclick = () => window.AndroidBridge.openSetup();
  if ($("btn-toggle-alerts") && typeof window.AndroidBridge.setAlertsEnabled === "function") {
    $("btn-toggle-alerts").onclick = () => {
      const next = !window.AndroidBridge.isAlertsEnabled();
      window.AndroidBridge.setAlertsEnabled(next);
      refreshAndroidNotifBtn();
      toast(next ? "Đã bật thông báo đẩy nền trên điện thoại." : "Đã tắt thông báo đẩy nền.");
    };
  }
  if ($("btn-test-notif") && typeof window.AndroidBridge.testNotification === "function") {
    $("btn-test-notif").onclick = () => {
      window.AndroidBridge.testNotification();
      toast("Đã gửi thông báo thử lên thanh trạng thái Android.");
    };
  }
}
$("btn-logout").onclick = async () => {
  await fetch("/mobile/logout", { method: "POST" }).catch(() => {});
  stopPoll(); stopLive();
  if (hasAndroid) window.AndroidBridge.openSetup();
  else showLogin("");
};
$("login-form").onsubmit = async e => {
  e.preventDefault();
  try {
    await api("/mobile/login", { token: $("login-token").value });
    $("login-token").value = "";
    showApp(); startPoll();
  } catch (err) { showLogin(err.message); }
};

async function boot() {
  if (hasAndroid) {
    const saved = window.AndroidBridge.getToken();
    if (saved) {
      try {
        await api("/mobile/login", { token: saved });
        showApp(); startPoll(); return;
      } catch (err) { showLogin(err.message); return; }
    }
  }
  try {
    state = await api("/mobile/state?camera=" + encodeURIComponent(camera));
    showApp(); renderState(); startPoll();
  } catch { showLogin(""); }
}
boot();
