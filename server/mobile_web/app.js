"use strict";
const $ = id => document.getElementById(id);
const modeInfo = {
  disarmed: { label: "Tắt bảo vệ", hint: "Tắt bảo vệ: chỉ ghi nhận sự kiện, không bật còi." },
  home: { label: "Ở nhà", hint: "Ở nhà: báo khi phát hiện người lạ mặt rõ hoặc vào vùng cấm." },
  away: { label: "Vắng nhà", hint: "Vắng nhà: bảo vệ toàn diện, báo trước 10 giây rồi kêu còi." },
  night: { label: "Ban đêm", hint: "Ban đêm: bảo vệ nhạy hơn, báo trước 5 giây rồi kêu còi." }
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
let eventFilter = "all", pickedId = null;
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
  if (hasAndroid) {
    $("server-url-label").textContent = location.origin;
  }
}

function titleOf(e) {
  if (e.stage === "ring" && e.source === "vision") return "Cảnh báo qua điện thoại";
  return stages[e.stage] || p2Labels[e.label] || "Đang xử lý";
}
function toneOf(e) {
  if (["ring", "pre"].includes(e.stage)) return "red";
  if (["verify", "unclassified"].includes(e.stage) || e.label === "uncertain") return "amber";
  if (e.stage === "known" || e.label === "pet_only") return "green";
  return "slate";
}
function fmtTime(ts) { return new Date(ts * 1000).toLocaleTimeString("vi-VN"); }

function switchTab(tab) {
  if (tab !== "home" && liveMode) stopLive();
  activeTab = tab;
  for (const b of document.querySelectorAll(".sc-nav-btn")) b.classList.toggle("active", b.dataset.tab === tab);
  for (const id of ["home", "faces", "events", "settings"]) $("tab-" + id).hidden = id !== tab;
  if (tab === "faces") loadFaces().catch(() => {});
  if (tab === "events") renderEvents();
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
    const src = "/mobile/photo?camera=" + encodeURIComponent(camera) + "&event=" + encodeURIComponent(ev.id);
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
  if (activeTab === "events") renderEvents();
}

function renderEvents() {
  const all = state.events || [];
  const rows = all.filter(e => {
    if (eventFilter === "all") return true;
    if (eventFilter === "alert") return ["ring", "pre", "verify", "unclassified"].includes(e.stage);
    if (eventFilter === "person") return e.label === "person" || e.stage === "known";
    if (eventFilter === "pet") return e.label === "pet_only" || e.stage === "pet_unchecked";
    return true;
  });
  $("ev-count").textContent = rows.length + " mục";
  const ev = activePhotoEvent();
  if (ev) {
    $("ev-preview-card").hidden = false;
    $("ev-preview-time").textContent = fmtTime(ev.at);
    $("ev-preview-img").src = "/mobile/photo?camera=" + encodeURIComponent(camera) + "&event=" + encodeURIComponent(ev.id);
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
  $("btn-enroll").disabled = !($("face-name").value.trim() && n >= 2 && n <= 12);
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
    let res = await fetch("/mobile/preview?camera=" + encodeURIComponent(camera) + "&t=" + Date.now(), { cache: "no-store" });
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

$("face-name").oninput = renderQueue;
$("btn-pick-files").onclick = () => $("face-picker").click();
$("face-picker").onchange = async e => {
  faceMsg(""); badIdx = null;
  for (const f of [...(e.target.files || [])]) {
    if (photoQueue.length >= 12) break;
    try { photoQueue.push(await compressBlob(f)); } catch {}
  }
  e.target.value = ""; renderQueue();
};
$("btn-snap-cam").onclick = async () => {
  if (photoQueue.length >= 12) { faceMsg("Đã đủ 12 ảnh.", true); return; }
  const btn = $("btn-snap-cam"); btn.disabled = true; btn.textContent = "Đang chụp…"; faceMsg("");
  try {
    const res = await fetch("/mobile/preview?camera=" + encodeURIComponent(camera) + "&t=" + Date.now(), { cache: "no-store" });
    if (!res.ok) throw new Error("Camera chưa có ảnh mới.");
    photoQueue.push(await compressBlob(await res.blob()));
    badIdx = null; renderQueue(); faceMsg("Đã chụp thêm 1 ảnh từ OV3660 (" + photoQueue.length + " ảnh).");
  } catch (e) { faceMsg(e.message, true); } finally { btn.disabled = false; btn.textContent = "Chụp từ OV3660"; }
};
$("btn-clear-q").onclick = () => { photoQueue = []; badIdx = null; faceMsg(""); renderQueue(); };
$("btn-enroll").onclick = async () => {
  const name = $("face-name").value.trim();
  if (!name || photoQueue.length < 2) return;
  const btn = $("btn-enroll"); btn.disabled = true; btn.textContent = "Đang kiểm tra & lưu…"; faceMsg(""); badIdx = null; renderQueue();
  try {
    const res = await api("/mobile/faces", { name, images: photoQueue });
    people = res.people || []; avatarNonce = Date.now(); photoQueue = []; $("face-name").value = "";
    renderQueue(); renderPeople();
    faceMsg("Đã lưu \"" + res.person.name + "\" (" + res.person.samples + " ảnh). Có hiệu lực ngay!");
  } catch (e) {
    if (e.data?.photo_index) { badIdx = e.data.photo_index; renderQueue(); }
    faceMsg(e.message, true);
  } finally { btn.textContent = "Đăng ký người quen"; renderQueue(); }
};
$("btn-reload-faces").onclick = () => loadFaces().catch(e => toast(e.message, true));

if (hasAndroid) {
  $("android-switch-btn").onclick = () => window.AndroidBridge.openSetup();
  $("btn-open-setup").onclick = () => window.AndroidBridge.openSetup();
  $("login-setup-btn").onclick = () => window.AndroidBridge.openSetup();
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
