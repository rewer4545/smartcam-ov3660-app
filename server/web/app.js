"use strict";
const get = id => document.getElementById(id);
const labels = { person: "Có người", pet_only: "Chỉ có thú nuôi", no_target: "Cảnh trống", uncertain: "Chưa đủ bằng chứng" };
const reason = {
  verify_pet: "kiểm tra thú nuôi",
  pet_disagreement: "hai lượt phân loại thú nuôi chưa khớp",
  unclassified_pir: "ảnh chưa đủ để phân loại",
  restricted_zone: "người trong vùng cấm",
  unknown_person: "người lạ",
  unverified_person: "người chưa xác minh"
};
const states = {
  accepted: "dịch vụ đã nhận", delivered: "đã xác nhận phát", sent: "đã gửi",
  pending: "chờ gửi", sending: "đang gửi", failed: "lỗi",
  unconfirmed: "chưa xác nhận", expired: "hết hạn", cancelled: "đã hủy"
};
const sources = {
  vision: "Hình ảnh", pir: "Cảm biến PIR", retry: "Chụp xác minh",
  serial: "Chụp tay", archive: "Ảnh cũ", replay: "Video thử", legacy: "Firmware cũ"
};
const modeLabels = { disarmed: "Tắt bảo vệ", home: "Ở nhà", away: "Vắng nhà", night: "Ban đêm" };

let modes = {}, latest = [], zones = {}, zoneVersions = {}, editVersion = 0;
let sceneIssues = {}, heartbeats = {}, people = [], peopleLoaded = false;
let recordingsStatus = {}, recData = { status: {}, recordings: [], strangers: [] }, recFilter = "all";
let editing = false, timer = 0, activeTab = "monitor", eventFilter = "all", pickedEvent = null;
let liveMode = false, liveTimer = 0, liveRetryTimer = 0, liveBusy = false, image = null, imageURI = "", drag = null;
let photoQueue = [], badPhotoIndex = null, avatarNonce = Date.now();

const canvas = get("picture"), context = canvas.getContext("2d");
const inputs = ["Trái", "Trên", "Phải", "Dưới"].map(name => {
  const label = document.createElement("label"), input = document.createElement("input");
  label.textContent = name;
  input.type = "number"; input.min = "0"; input.max = "100"; input.step = ".1";
  label.append(input);
  get("coords").append(label);
  input.addEventListener("input", () => { editing = true; drawZone(); });
  return input;
});

function message(text, isError = false) {
  const box = get("status");
  if (!text) { box.hidden = true; box.textContent = ""; return; }
  box.hidden = false;
  box.textContent = text;
  box.className = isError ? "toast error" : "toast";
}

function faceMessage(text, isError = false) {
  const box = get("face-feedback");
  if (!text) { box.hidden = true; box.textContent = ""; return; }
  box.hidden = false;
  box.textContent = text;
  box.className = isError ? "inline-alert error" : "inline-alert";
}

async function api(path, body) {
  const opts = body === undefined
    ? { cache: "no-store" }
    : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  const response = await fetch(path, opts);
  const isJson = response.headers.get("Content-Type")?.includes("json");
  const data = isJson ? await response.json().catch(() => null) : null;
  if (response.status === 401) {
    clearInterval(timer); timer = 0; stopLive();
    get("login").hidden = false; get("workspace").hidden = true; get("topbar-tools").hidden = true;
    throw new Error(path.endsWith("login") ? "Mã bảo mật chưa đúng." : "Nhập mã bảo mật để mở bảng điều khiển.");
  }
  if (response.status === 409 && path === "/console/zone") {
    editing = false; await refresh();
    throw new Error("Vùng cấm vừa được sửa trên thiết bị khác. Kiểm tra lại rồi lưu.");
  }
  if (!response.ok) {
    const err = new Error(data?.detail || ("Yêu cầu không thành công (" + response.status + ")."));
    err.data = data;
    throw err;
  }
  return data;
}

function guarded(fn) {
  return async e => {
    try { await fn(e); } catch (ex) { message(ex.message, true); }
  };
}

function switchTab(name) {
  if (activeTab === "faces" && name !== "faces") stopFaceCam();
  activeTab = name;
  for (const btn of document.querySelectorAll(".tab")) {
    const on = btn.dataset.tab === name;
    btn.classList.toggle("active", on);
    btn.setAttribute("aria-selected", on ? "true" : "false");
  }
  for (const id of ["monitor", "recordings", "faces", "zone", "system"]) {
    get("panel-" + id).hidden = id !== name;
  }
  if (name === "recordings") guarded(refreshRecordings)();
  if (name === "faces") guarded(refreshFaces)();
  if (name === "zone") drawZone();
  if (name === "system") refreshDiagnostics();
}

function coords() {
  return inputs.some(n => n.value === "") ? null : inputs.map(n => n.valueAsNumber / 100);
}

function put(rect) {
  inputs.forEach((n, i) => { n.value = rect ? (100 * rect[i]).toFixed(1) : ""; });
  drawZone();
}

function drawZone() {
  canvas.hidden = !image;
  get("zone-empty").hidden = !!image;
  if (!image) return;
  canvas.width = image.naturalWidth;
  canvas.height = image.naturalHeight;
  context.drawImage(image, 0, 0);
  const rect = coords();
  if (!rect || rect.some(n => !Number.isFinite(n))) return;
  const [x, y, r, b] = rect, w = canvas.width, h = canvas.height;
  context.fillStyle = "rgba(220,38,38,.22)";
  context.strokeStyle = "#facc15";
  context.lineWidth = Math.max(2, Math.round(w / 260));
  context.fillRect(x * w, y * h, (r - x) * w, (b - y) * h);
  context.strokeRect(x * w, y * h, (r - x) * w, (b - y) * h);
}

function point(e) {
  const b = canvas.getBoundingClientRect();
  return [
    Math.max(0, Math.min(1, (e.clientX - b.x) / b.width)),
    Math.max(0, Math.min(1, (e.clientY - b.y) / b.height))
  ];
}

canvas.onpointerdown = e => {
  if (!image) return;
  drag = point(e);
  canvas.setPointerCapture(e.pointerId);
  editing = true;
};
canvas.onpointermove = e => {
  if (!drag) return;
  const [x, y] = point(e);
  put([Math.min(drag[0], x), Math.min(drag[1], y), Math.max(drag[0], x), Math.max(drag[1], y)]);
};
canvas.onpointerup = canvas.onpointercancel = () => { drag = null; };

function stopLive() {
  liveMode = false; liveBusy = false;
  if (liveTimer) { clearInterval(liveTimer); liveTimer = 0; }
  if (liveRetryTimer) { clearTimeout(liveRetryTimer); liveRetryTimer = 0; }
  const stream = get("live-stream");
  if (stream) { stream.onload = stream.onerror = null; stream.removeAttribute("src"); stream.hidden = true; }
  const btn = get("live");
  if (btn) {
    btn.classList.remove("live-on");
    btn.lastElementChild.textContent = "Xem trực tiếp";
  }
  get("view-title").textContent = "Ảnh sự kiện gần nhất";
}

function pullLiveFrame() {
  if (!liveMode || liveBusy) return;
  const cam = get("camera").value;
  if (!cam) return;
  liveBusy = true;
  const next = new Image();
  next.onload = () => {
    liveBusy = false;
    if (!liveMode || get("camera").value !== cam) return;
    const photo = get("event-photo");
    photo.src = next.src; photo.hidden = false; get("empty").hidden = true;
    const ov = get("frame-overlay");
    ov.textContent = "LIVE · 1 fps · " + new Date().toLocaleTimeString("vi-VN");
    ov.hidden = false;
    get("imageinfo").textContent = "Đang giữ hình 1 fps · tự động nối lại MJPEG…";
  };
  next.onerror = () => {
    liveBusy = false;
    if (liveMode) get("imageinfo").textContent = "Đang chờ khung hình từ ESP32…";
  };
  next.src = "/console/preview?camera=" + encodeURIComponent(cam) + "&t=" + Date.now();
}

function connectMjpeg(cam) {
  if (!liveMode || get("camera").value !== cam) return;
  const stream = get("live-stream"), photo = get("event-photo"), ov = get("frame-overlay");
  stream.onload = () => {
    if (!liveMode || get("camera").value !== cam) return;
    if (liveTimer) { clearInterval(liveTimer); liveTimer = 0; }
    if (liveRetryTimer) { clearTimeout(liveRetryTimer); liveRetryTimer = 0; }
    photo.hidden = true; get("empty").hidden = true; stream.hidden = false;
    ov.textContent = "LIVE · MJPEG"; ov.hidden = false;
    get("view-title").textContent = "Video trực tiếp (MJPEG)";
    get("imageinfo").textContent = "Đang phát trực tiếp (tự nhường camera khi PIR chụp 5 ảnh)";
  };
  stream.onerror = () => {
    if (!liveMode || get("camera").value !== cam) return;
    stream.hidden = true; stream.removeAttribute("src");
    get("view-title").textContent = "Xem trực tiếp (1 fps · đang nối lại)";
    get("imageinfo").textContent = "Đang giữ hình 1 fps và tự động nối lại MJPEG…";
    pullLiveFrame();
    if (!liveTimer) liveTimer = setInterval(pullLiveFrame, 1000);
    if (!liveRetryTimer) {
      liveRetryTimer = setTimeout(() => { liveRetryTimer = 0; connectMjpeg(cam); }, 6000);
    }
  };
  stream.src = "/console/stream?camera=" + encodeURIComponent(cam) + "&t=" + Date.now();
}

function toggleLive() {
  if (liveMode) { stopLive(); imageURI = ""; render(); return; }
  const cam = get("camera").value;
  if (!cam) return;
  liveMode = true;
  const btn = get("live");
  btn.classList.add("live-on");
  btn.lastElementChild.textContent = "Đang trực tiếp · Dừng";
  get("view-title").textContent = "Video trực tiếp (MJPEG)";
  get("imageinfo").textContent = "Đang kết nối luồng video từ ESP32-S3…";
  get("event-photo").hidden = true; get("empty").hidden = true;
  get("live-stream").hidden = false;
  const ov = get("frame-overlay");
  ov.textContent = "LIVE · MJPEG"; ov.hidden = false;
  connectMjpeg(cam);
}

function eventIdentity(row) {
  const report = row.report || {};
  const tracks = report.tracks || [];
  const reasons = report.reasons || [];
  const names = [];
  for (const t of tracks) {
    if (t.identity === "known" && t.name && !names.includes(t.name)) names.push(t.name);
  }
  const inZone = row.reason === "restricted_zone" || reasons.includes("restricted_zone");
  const isStranger = row.reason === "unknown_person" || reasons.includes("unknown_person") || tracks.some(t => t.identity === "unknown");
  const isKnown = row.stage === "known" || names.length > 0 || tracks.some(t => t.identity === "known");
  if (isStranger) return { kind: "stranger", badge: inZone ? "Người lạ · Vùng cấm" : "Người lạ", names, inZone };
  if (isKnown && row.reason !== "unverified_person") {
    const label = names.length ? "Người quen (" + names.join(", ") + ")" : "Người quen";
    return { kind: "known", badge: inZone ? label + " · Vùng cấm" : label, names, inZone };
  }
  if (row.reason === "unverified_person" || report.p2 === "person" || tracks.length > 0) {
    return { kind: "unverified", badge: inZone ? "Vùng cấm · Chưa rõ mặt" : "Chưa rõ mặt", names, inZone };
  }
  return { kind: null, badge: "", names: [], inZone };
}

function eventTitle(row) {
  const report = row.report;
  const id = eventIdentity(row);
  const stages = {
    pet_unchecked: "Thấy thú nuôi, thiếu ảnh xác minh",
    check: "Đang chụp kiểm tra",
    unclassified: "Chuyển động chưa phân loại",
    cleared: "Đã kiểm tra · an toàn",
    verify: "Đang xác minh khuôn mặt",
    pre: "Cảnh báo trước khi bật còi",
    ring: "Đang bật còi báo động",
    known: "Đã hủy báo động",
    stopped: "Chủ nhà đã tắt còi",
    done: "Đã hết thời lượng còi",
    expired: "Hết cửa sổ xử lý"
  };
  if (row.stage) {
    const base = row.source === "vision" && row.stage === "ring" ? "Cảnh báo qua điện thoại" : (stages[row.stage] || row.stage);
    if (id.badge) return id.badge + " · " + base;
    return row.reason && reason[row.reason] ? base + " · " + reason[row.reason] : base;
  }
  if (report) {
    if (id.badge) {
      return !["pir", "retry", "vision"].includes(row.source) && report.alarm
        ? "Mô phỏng · " + id.badge
        : id.badge;
    }
    if (report.alarm && !["pir", "retry", "vision"].includes(row.source)) {
      return "Mô phỏng · " + (report.reasons || []).map(k => reason[k] || k).join(", ");
    }
    return labels[report.p2] || report.p2 || "Đã phân tích";
  }
  return "Đang xử lý…";
}

function eventTone(row) {
  const id = eventIdentity(row);
  if (id.kind === "stranger" || id.inZone || ["ring", "pre"].includes(row.stage)) return "red";
  if (id.kind === "known") return "green";
  if (id.kind === "unverified" || ["verify", "unclassified"].includes(row.stage) || row.report?.p2 === "uncertain") return "amber";
  if (row.report?.p2 === "pet_only") return "green";
  return "slate";
}

function matchesFilter(row) {
  const id = eventIdentity(row);
  if (eventFilter === "all") return true;
  if (eventFilter === "stranger") return id.kind === "stranger" || id.kind === "unverified" || id.inZone;
  if (eventFilter === "known") return id.kind === "known";
  if (eventFilter === "alert") return ["ring", "pre", "verify", "unclassified"].includes(row.stage) || !!row.report?.alarm;
  if (eventFilter === "person") return !!id.kind || row.report?.p2 === "person" || row.stage === "known";
  if (eventFilter === "pet") return row.report?.p2 === "pet_only" || row.stage === "pet_unchecked";
  return true;
}

function render() {
  const cam = get("camera").value;
  const rows = latest.filter(r => r.camera === cam);
  const picked = pickedEvent ? rows.find(r => r.event === pickedEvent && r.report?.preview) : null;
  const item = picked || rows.find(r => r.report && r.report.preview);
  if (!editing) { editVersion = zoneVersions[cam] || 0; put(zones[cam]); }

  const uri = item ? "/files/" + encodeURIComponent(cam) + "/" + encodeURIComponent(item.event) + "/" + item.report.preview : "";
  if (uri !== imageURI) {
    imageURI = uri; image = null; drawZone();
    if (uri) {
      const current = new Image();
      current.onload = () => {
        if (imageURI === uri) {
          image = current; drawZone();
          if (!liveMode) showMonitorPhoto(uri, item);
        }
      };
      current.onerror = () => { if (imageURI === uri) { imageURI = ""; } };
      current.src = uri;
    }
  }
  if (!liveMode) {
    if (uri && image) showMonitorPhoto(uri, item);
    else if (!uri) {
      get("event-photo").hidden = true; get("frame-overlay").hidden = true;
      get("empty").hidden = false; get("imageinfo").textContent = "Chờ ảnh từ camera";
    }
  }

  const currentMode = modes[cam] || "away";
  get("mode-badge").textContent = modeLabels[currentMode] || currentMode;
  for (const btn of document.querySelectorAll(".mode-btn")) {
    const active = btn.dataset.mode === currentMode;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-pressed", active ? "true" : "false");
  }

  const issue = sceneIssues[cam];
  get("scene").hidden = !issue;
  get("scene").textContent = ({
    scene_obscured: "Cảnh báo ống kính: Hình tối hoặc đồng màu kéo dài. Kiểm tra ống kính và đèn.",
    scene_shifted: "Cảnh báo góc quay: Khung cảnh thay đổi kéo dài. Kiểm tra hướng lắp camera."
  })[issue] || "";

  const seen = heartbeats[cam];
  const online = !!(seen && Date.now() / 1000 - seen < 30);
  get("online-pill").classList.toggle("on", online);
  get("online-text").textContent = online ? "Camera trực tuyến" : (seen ? "Camera ngoại tuyến" : "Chưa thấy camera");
  get("signal").textContent = seen
    ? (Date.now() / 1000 - seen < 5 ? "ESP32 đang nhận lệnh trực tiếp" : "Lần hỏi lệnh cuối: " + new Date(seen * 1000).toLocaleTimeString("vi-VN"))
    : "Chưa có tín hiệu từ ESP32";
  get("rule").textContent = zones[cam] ? "Đang bật vùng cấm + nhận diện người quen" : "Chưa đặt vùng cấm · dùng danh sách người quen";

  const log = rows.find(r => r.deliveries.length);
  get("delivery").textContent = log
    ? log.deliveries.map(d => d.channel + " (" + (states[d.status] || d.status) + (d.error ? ": " + d.error : "") + ")").join(" · ")
    : "Chưa có thông báo nào";

  renderRecordingQuickStatus(recordingsStatus[cam]);

  const body = get("events");
  body.replaceChildren();
  const visible = rows.filter(matchesFilter);
  if (!visible.length) {
    const tr = document.createElement("tr"), td = document.createElement("td");
    td.colSpan = 4; td.style.color = "#637b74"; td.textContent = "Không có sự kiện nào trong mục này.";
    tr.append(td); body.append(tr);
    return;
  }
  for (const row of visible) {
    const tr = document.createElement("tr");
    tr.className = "ev-row" + (item && item.event === row.event && !liveMode ? " selected" : "");
    if (row.report?.preview) {
      tr.onclick = () => { stopLive(); pickedEvent = row.event; render(); };
    }
    const tdTime = document.createElement("td");
    tdTime.textContent = new Date(row.at * 1000).toLocaleTimeString("vi-VN");
    const tdSrc = document.createElement("td");
    const srcSpan = document.createElement("span");
    srcSpan.className = "src-tag";
    srcSpan.textContent = sources[row.source] || row.source;
    tdSrc.append(srcSpan);
    const tdRes = document.createElement("td");
    const wrap = document.createElement("span");
    wrap.className = "ev-cell";
    const id = eventIdentity(row);
    const dot = document.createElement("span");
    dot.className = "tone tone-" + eventTone(row);
    wrap.append(dot);
    if (id.badge) {
      const pill = document.createElement("span");
      pill.className = "id-pill id-pill-" + (id.inZone && id.kind !== "known" ? "stranger" : id.kind);
      pill.textContent = id.badge;
      wrap.append(pill);
    }
    const txt = document.createElement("span");
    const fullTitle = eventTitle(row);
    txt.textContent = id.badge && fullTitle.startsWith(id.badge + " · ")
      ? fullTitle.slice(id.badge.length + 3)
      : (id.badge && fullTitle === id.badge ? "" : fullTitle);
    if (txt.textContent) wrap.append(txt);
    tdRes.append(wrap);
    const tdLink = document.createElement("td");
    if (row.report) {
      const a = document.createElement("a");
      a.textContent = "Chi tiết";
      a.href = "/files/" + encodeURIComponent(cam) + "/" + encodeURIComponent(row.event) + "/ket_qua.html";
      a.target = "_blank"; a.rel = "noopener";
      a.onclick = e => e.stopPropagation();
      tdLink.append(a);
    }
    tr.append(tdTime, tdSrc, tdRes, tdLink);
    body.append(tr);
  }
}

function showMonitorPhoto(uri, item) {
  const photo = get("event-photo"), ov = get("frame-overlay");
  photo.src = uri + (uri.includes("?") ? "&annotated=1" : "?annotated=1");
  photo.hidden = false; get("empty").hidden = true;
  if (item) {
    ov.textContent = eventTitle(item); ov.hidden = false;
    get("imageinfo").textContent = "Sự kiện " + item.event + " · " + new Date(item.at * 1000).toLocaleTimeString("vi-VN");
  }
}

async function refresh() {
  const data = await api("/console/events");
  latest = data.events; modes = data.modes; zones = data.zones;
  zoneVersions = data.zone_versions || {}; heartbeats = data.heartbeats; sceneIssues = data.scene_issues || {};
  recordingsStatus = data.recordings_status || {};
  get("login").hidden = true; get("workspace").hidden = false; get("topbar-tools").hidden = false;
  const count = typeof data.people_count === "number" ? data.people_count : people.length;
  get("faces-badge").textContent = String(count);
  get("onboarding-banner").hidden = count > 0;
  const select = get("camera"), prior = select.value;
  const cams = Object.keys(zones);
  if (JSON.stringify([...select.options].map(o => o.value)) !== JSON.stringify(cams)) {
    select.replaceChildren(...cams.map(c => new Option(c, c)));
    if (cams.includes(prior)) select.value = prior;
  }
  render();
  if (!peopleLoaded) { peopleLoaded = true; refreshFaces().catch(() => {}); }
  if (activeTab === "recordings") await refreshRecordings().catch(() => {});
  if (activeTab === "system") await refreshDiagnostics();
  if (!timer) timer = setInterval(guarded(refresh), 3500);
}

/* ---------- CONTINUOUS RECORDINGS & STRANGER PHOTOS ---------- */
const recTriggers = { motion: "Chuyển động", pir: "Cảm biến PIR", stranger: "Người lạ", manual: "Thủ công" };

function fmtDuration(sec) {
  const s = Math.max(0, Math.round(sec || 0));
  const m = Math.floor(s / 60), r = s % 60;
  return m > 0 ? m + "p " + String(r).padStart(2, "0") + "s" : r + "s";
}
function fmtSize(bytes) {
  if (!bytes) return "—";
  if (bytes >= 1024 * 1024) return (bytes / (1024 * 1024)).toFixed(1) + " MB";
  return Math.max(1, Math.round(bytes / 1024)) + " KB";
}

function renderRecordingQuickStatus(st) {
  const recOn = !!(st && st.recording);
  const autoOn = st ? !!st.auto_record : true;
  const tabDot = get("rec-tab-dot");
  if (tabDot) tabDot.hidden = !recOn;
  const quickBtn = get("quick-rec");
  if (quickBtn) {
    quickBtn.classList.toggle("rec-on", recOn);
    quickBtn.lastElementChild.textContent = recOn ? "Dừng ghi" : "Ghi hình";
  }
  const quickText = get("rec-quick-status");
  if (quickText) {
    if (!st) quickText.textContent = "Đang đồng bộ…";
    else if (recOn) quickText.textContent = "● Đang ghi hình (" + fmtDuration(st.active_duration_s) + ")";
    else if (autoOn && st.streaming) quickText.textContent = "Sẵn sàng (tự ghi khi có chuyển động)";
    else if (autoOn) quickText.textContent = "Bật · đang chờ luồng từ ESP32";
    else quickText.textContent = "Đã tắt tự ghi";
  }
}

function openVideoPlayer(cam, rec) {
  const url = "/console/recordings/video?camera=" + encodeURIComponent(cam) + "&id=" + encodeURIComponent(rec.id);
  const video = get("rec-video"), img = get("rec-photo-view"), wrap = get("rec-player-wrap");
  img.hidden = true; img.removeAttribute("src");
  video.hidden = false;
  video.src = url;
  video.play().catch(() => {});
  get("rec-player-title").textContent = "Video · " + new Date(rec.started_at * 1000).toLocaleString("vi-VN") + " (" + fmtDuration(rec.duration_s) + ")";
  get("rec-download-link").href = url + "&download=1";
  wrap.hidden = false;
}

function openPhotoPreview(cam, filename, titleText) {
  const url = "/console/recordings/photo?camera=" + encodeURIComponent(cam) + "&file=" + encodeURIComponent(filename);
  const video = get("rec-video"), img = get("rec-photo-view"), wrap = get("rec-player-wrap");
  video.pause(); video.removeAttribute("src"); video.hidden = true;
  img.hidden = false;
  img.src = url;
  get("rec-player-title").textContent = titleText || "Ảnh chụp người lạ";
  get("rec-download-link").href = url + "&download=1";
  wrap.hidden = false;
}

function renderRecordings() {
  const cam = get("camera").value || "cam01";
  const st = recData.status || {};
  renderRecordingQuickStatus(st);
  get("rec-disk-pill").textContent = (st.disk_mb || 0) + " MB / " + (st.max_gb || 5) + " GB";
  const autoBtn = get("rec-auto-btn");
  autoBtn.textContent = st.auto_record ? "Tự ghi: Đang bật" : "Tự ghi: Đang tắt";
  autoBtn.classList.toggle("btn-primary", !!st.auto_record);
  const manBtn = get("rec-manual-btn");
  manBtn.classList.toggle("rec-on", !!st.recording);
  manBtn.lastElementChild.textContent = st.recording ? "Dừng ghi (" + fmtDuration(st.active_duration_s) + ")" : "Ghi ngay";
  get("rec-summary").textContent = st.recording
    ? "Đang ghi hình liên tục (" + fmtDuration(st.active_duration_s) + ") · tự lưu ảnh nếu xác nhận có người lạ."
    : (st.streaming ? "Stream Hub đang hoạt động · giữ sẵn 5s đệm RAM, tự ghi MP4 khi phát hiện chuyển động." : "Đang chờ kết nối luồng trực tiếp từ ESP32-S3.");

  const listWrap = get("rec-list-wrap"), grid = get("stranger-grid");
  if (recFilter === "photos") {
    listWrap.hidden = true; grid.hidden = false;
    grid.replaceChildren();
    const snaps = recData.strangers || [];
    if (!snaps.length) {
      const p = document.createElement("p"); p.className = "muted"; p.textContent = "Chưa có ảnh người lạ nào được chụp.";
      grid.append(p); return;
    }
    for (const s of snaps) {
      const card = document.createElement("div"); card.className = "stranger-card";
      const im = document.createElement("img");
      im.src = "/console/recordings/photo?camera=" + encodeURIComponent(cam) + "&file=" + encodeURIComponent(s.filename);
      im.alt = s.label || "Ảnh người lạ";
      im.onclick = () => openPhotoPreview(cam, s.filename, (s.label || "Người lạ") + " · " + new Date(s.created_at * 1000).toLocaleString("vi-VN"));
      const body = document.createElement("div"); body.className = "stranger-card-body";
      const badge = document.createElement("span"); badge.className = "rec-badge-stranger"; badge.textContent = s.label || "Người lạ";
      const meta = document.createElement("div"); meta.className = "stranger-card-meta"; meta.textContent = new Date(s.created_at * 1000).toLocaleString("vi-VN");
      const acts = document.createElement("div"); acts.className = "stranger-card-actions";
      const dl = document.createElement("a"); dl.className = "btn btn-outline btn-sm"; dl.textContent = "Tải ảnh";
      dl.href = im.src + "&download=1"; dl.download = s.filename;
      const del = document.createElement("button"); del.type = "button"; del.className = "btn btn-ghost btn-sm"; del.textContent = "Xóa";
      del.onclick = guarded(async () => {
        if (!window.confirm("Xóa ảnh chụp người lạ này?")) return;
        await api("/console/recordings/delete", { camera: cam, photo_id: s.id });
        await refreshRecordings();
      });
      acts.append(dl, del);
      body.append(badge, meta, acts);
      card.append(im, body);
      grid.append(card);
    }
    return;
  }

  listWrap.hidden = false; grid.hidden = true;
  const tbody = get("rec-tbody");
  tbody.replaceChildren();
  const recs = (recData.recordings || []).filter(r => recFilter === "all" || !!r.stranger);
  if (!recs.length) {
    const tr = document.createElement("tr"), td = document.createElement("td");
    td.colSpan = 5; td.style.color = "#637b74";
    td.textContent = recFilter === "stranger" ? "Chưa có video nào ghi nhận người lạ." : "Chưa có video ghi hình nào.";
    tr.append(td); tbody.append(tr); return;
  }
  for (const r of recs) {
    const tr = document.createElement("tr");
    const tdTime = document.createElement("td"); tdTime.textContent = new Date(r.started_at * 1000).toLocaleString("vi-VN");
    const tdTrig = document.createElement("td");
    const tag = document.createElement("span"); tag.className = "src-tag"; tag.textContent = recTriggers[r.trigger] || r.trigger;
    tdTrig.append(tag);
    const tdDur = document.createElement("td");
    tdDur.textContent = r.status === "recording" ? "Đang quay…" : fmtDuration(r.duration_s) + " · " + fmtSize(r.size_bytes);
    const tdSt = document.createElement("td");
    if (r.status === "recording") {
      const b = document.createElement("span"); b.className = "rec-badge-live"; b.textContent = "● Đang ghi";
      tdSt.append(b);
    } else if (r.stranger) {
      const b = document.createElement("span"); b.className = "rec-badge-stranger"; b.textContent = "Có người lạ";
      tdSt.append(b);
    } else {
      tdSt.textContent = "Chuyển động";
    }
    const tdAct = document.createElement("td");
    const acts = document.createElement("div"); acts.className = "rec-actions";
    if (r.status === "ready") {
      const play = document.createElement("button"); play.type = "button"; play.className = "btn btn-primary btn-sm"; play.textContent = "Phát";
      play.onclick = () => openVideoPlayer(cam, r);
      const dl = document.createElement("a"); dl.className = "btn btn-outline btn-sm"; dl.textContent = "Tải";
      dl.href = "/console/recordings/video?camera=" + encodeURIComponent(cam) + "&id=" + encodeURIComponent(r.id) + "&download=1";
      dl.download = r.filename;
      acts.append(play, dl);
    }
    if (r.stranger_photo) {
      const ph = document.createElement("button"); ph.type = "button"; ph.className = "btn btn-outline btn-sm"; ph.textContent = "Ảnh người lạ";
      ph.onclick = () => openPhotoPreview(cam, r.stranger_photo, "Ảnh người lạ · " + new Date(r.started_at * 1000).toLocaleString("vi-VN"));
      acts.append(ph);
    }
    if (r.status !== "recording") {
      const del = document.createElement("button"); del.type = "button"; del.className = "btn btn-ghost btn-sm"; del.textContent = "Xóa";
      del.onclick = guarded(async () => {
        if (!window.confirm("Xóa video ghi hình này?")) return;
        await api("/console/recordings/delete", { camera: cam, id: r.id });
        await refreshRecordings();
      });
      acts.append(del);
    }
    tdAct.append(acts);
    tr.append(tdTime, tdTrig, tdDur, tdSt, tdAct);
    tbody.append(tr);
  }
}

async function refreshRecordings() {
  const cam = get("camera").value || "cam01";
  recData = await api("/console/recordings?camera=" + encodeURIComponent(cam));
  recordingsStatus[cam] = recData.status || {};
  renderRecordings();
}

async function controlRecording(action) {
  const cam = get("camera").value || "cam01";
  const res = await api("/console/recordings/control", { camera: cam, action });
  recordingsStatus[cam] = res.status || {};
  renderRecordingQuickStatus(res.status);
  if (activeTab === "recordings") await refreshRecordings();
}

/* ---------- FAMILIAR FACES ---------- */
function compressImage(sourceBlob) {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(sourceBlob);
    const img = new Image();
    img.onload = () => {
      try {
        const maxSide = 1280;
        let w = img.naturalWidth, h = img.naturalHeight;
        if (Math.max(w, h) > maxSide) {
          const scale = maxSide / Math.max(w, h);
          w = Math.max(1, Math.round(w * scale));
          h = Math.max(1, Math.round(h * scale));
        }
        const c = document.createElement("canvas");
        c.width = w; c.height = h;
        c.getContext("2d").drawImage(img, 0, 0, w, h);
        const dataUrl = c.toDataURL("image/jpeg", 0.88);
        URL.revokeObjectURL(url);
        resolve(dataUrl);
      } catch (err) {
        URL.revokeObjectURL(url);
        reject(err);
      }
    };
    img.onerror = () => { URL.revokeObjectURL(url); reject(new Error("Không đọc được tệp ảnh.")); };
    img.src = url;
  });
}

async function addFilesToQueue(fileList) {
  faceMessage("");
  badPhotoIndex = null;
  const files = [...fileList].filter(f => f && (!f.type || f.type.startsWith("image/")));
  if (!files.length) { faceMessage("Hãy chọn tệp ảnh JPG hoặc PNG.", true); return; }
  let added = 0, rejectedMsg = "";
  for (const file of files) {
    if (photoQueue.length >= 12) break;
    try {
      const dataUrl = await compressImage(file);
      const chk = await api("/console/faces/check", { image: dataUrl });
      if (!chk.ok) {
        rejectedMsg = (file.name ? file.name + ": " : "") + (chk.detail || "Ảnh chưa đạt chuẩn khuôn mặt.");
        continue;
      }
      photoQueue.push({ dataUrl, label: file.name || "Ảnh" });
      added++;
    } catch (err) {
      rejectedMsg = err.message || "Không đọc được tệp ảnh.";
    }
  }
  renderQueue();
  if (added > 0 && !rejectedMsg) {
    faceMessage("Đã thêm " + added + " ảnh đạt chuẩn khuôn mặt (tổng " + photoQueue.length + " ảnh).");
  } else if (added > 0 && rejectedMsg) {
    faceMessage("Đã thêm " + added + " ảnh đạt chuẩn · Bỏ qua ảnh chưa đạt: " + rejectedMsg, true);
  } else if (rejectedMsg) {
    faceMessage(rejectedMsg, true);
  }
}

function renderQueue() {
  const box = get("photo-queue");
  box.replaceChildren();
  const n = photoQueue.length;
  get("queue-count").textContent = "Đã chọn " + n + " / 12 ảnh" + (n < 2 ? " (cần tối thiểu 2)" : " · Sẵn sàng đăng ký");
  get("queue-count").className = n >= 2 ? "pill pill-emerald" : "pill";
  get("clear-queue").hidden = n === 0;
  updateEnrollButton();
  photoQueue.forEach((item, idx) => {
    const card = document.createElement("div");
    card.className = "q-item" + (badPhotoIndex === idx + 1 ? " bad" : "");
    const img = document.createElement("img");
    img.src = item.dataUrl; img.alt = "Ảnh mẫu #" + (idx + 1);
    const num = document.createElement("span");
    num.className = "q-num"; num.textContent = "#" + (idx + 1);
    const del = document.createElement("button");
    del.type = "button"; del.className = "q-del"; del.title = "Bỏ ảnh này"; del.textContent = "×";
    del.onclick = () => { photoQueue.splice(idx, 1); badPhotoIndex = null; renderQueue(); };
    card.append(img, num, del);
    box.append(card);
  });
}

function updateEnrollButton() {
  const btn = get("enroll-submit");
  if (!btn) return;
  btn.disabled = false;
}

let faceCamOn = false;
function stopFaceCam() {
  faceCamOn = false;
  const im = get("face-cam-stream"), wrap = get("face-cam-wrap"), btn = get("toggle-face-cam");
  if (im) { im.onerror = null; im.removeAttribute("src"); }
  if (wrap) wrap.hidden = true;
  if (btn) btn.textContent = "Mở khung ngắm cam";
}
function toggleFaceCam() {
  if (faceCamOn) { stopFaceCam(); return; }
  const cam = get("camera").value || "cam01";
  faceCamOn = true;
  const im = get("face-cam-stream"), wrap = get("face-cam-wrap"), btn = get("toggle-face-cam");
  wrap.hidden = false;
  btn.textContent = "Đóng khung ngắm";
  im.onerror = () => { if (faceCamOn) faceMessage("Đang chờ luồng camera OV3660 — đảm bảo ESP32 đang online.", true); };
  im.src = "/console/stream?camera=" + encodeURIComponent(cam) + "&t=" + Date.now();
}

async function captureFromCamera() {
  if (photoQueue.length >= 12) { faceMessage("Đã đủ tối đa 12 ảnh.", true); return; }
  const cam = get("camera").value || "cam01";
  const btn = get("snap-camera");
  btn.disabled = true; btn.textContent = "Đang chụp & kiểm tra…";
  faceMessage("");
  try {
    const res = await fetch("/console/preview?camera=" + encodeURIComponent(cam) + "&raw=1&t=" + Date.now(), { cache: "no-store" });
    if (!res.ok) throw new Error("Camera chưa gửi khung hình mới. Hãy đảm bảo ESP32 đang bật và kết nối Wi-Fi.");
    const blob = await res.blob();
    const dataUrl = await compressImage(blob);
    const chk = await api("/console/faces/check", { image: dataUrl });
    if (!chk.ok) {
      faceMessage("Chưa lưu ảnh vừa chụp — " + (chk.detail || "Ảnh chưa đạt chuẩn khuôn mặt."), true);
      return;
    }
    photoQueue.push({ dataUrl, label: "OV3660" });
    badPhotoIndex = null;
    renderQueue();
    faceMessage("✓ " + (chk.detail || "Ảnh đạt chuẩn") + " (tổng " + photoQueue.length + " ảnh).");
  } catch (err) {
    faceMessage(err.message, true);
  } finally {
    btn.disabled = false; btn.textContent = "Chụp từ camera OV3660";
  }
}

function renderPeople() {
  const list = get("people-list");
  list.replaceChildren();
  get("people-total").textContent = people.length + " người";
  get("faces-badge").textContent = String(people.length);
  get("onboarding-banner").hidden = people.length > 0;
  if (!people.length) {
    const empty = document.createElement("div");
    empty.className = "empty-people";
    empty.textContent = "Chưa có người quen nào. Hãy nhập tên và chọn 2–12 ảnh rõ mặt ở khung bên trái để đăng ký.";
    list.append(empty);
    return;
  }
  for (const p of people) {
    const card = document.createElement("div");
    card.className = "person-card";
    const av = document.createElement("div");
    av.className = "avatar";
    if (p.avatar) {
      const img = document.createElement("img");
      img.src = "/console/faces/avatar?name=" + encodeURIComponent(p.name) + "&v=" + avatarNonce;
      img.alt = p.name;
      img.onerror = () => { av.textContent = p.name.slice(0, 1).toUpperCase(); };
      av.append(img);
    } else {
      av.textContent = p.name.slice(0, 1).toUpperCase();
    }
    const info = document.createElement("div");
    info.className = "person-info";
    const nm = document.createElement("div");
    nm.className = "person-name"; nm.textContent = p.name;
    const meta = document.createElement("div");
    meta.className = "person-meta"; meta.textContent = p.samples + " ảnh khuôn mặt mẫu";
    info.append(nm, meta);

    const actions = document.createElement("div");
    actions.className = "person-actions";
    const upd = document.createElement("button");
    upd.type = "button"; upd.className = "btn btn-outline btn-sm"; upd.textContent = "Cập nhật";
    upd.onclick = () => {
      get("face-name").value = p.name;
      get("face-name").focus();
      updateEnrollButton();
      faceMessage("Đã chọn \"" + p.name + "\" — thêm 2–12 ảnh mới để cập nhật hồ sơ khuôn mặt.");
    };
    const del = document.createElement("button");
    del.type = "button"; del.className = "btn btn-ghost btn-sm"; del.textContent = "Xóa";
    del.onclick = guarded(async () => {
      if (!window.confirm("Xóa người quen \"" + p.name + "\" khỏi hệ thống?")) return;
      const res = await api("/console/faces/delete", { name: p.name });
      people = res.people || [];
      renderPeople();
      message("Đã xóa \"" + p.name + "\" khỏi danh sách người quen.");
    });
    actions.append(upd, del);
    card.append(av, info, actions);
    list.append(card);
  }
}

async function refreshFaces() {
  const data = await api("/console/faces");
  people = data.people || [];
  renderPeople();
}

/* ---------- DIAGNOSTICS ---------- */
function checkRow(name, level, state, hint, link) {
  const row = document.createElement("div"), title = document.createElement("dt");
  const value = document.createElement("dd"), tag = document.createElement("strong");
  const advice = document.createElement("span");
  title.textContent = name; tag.textContent = state; tag.className = "check-" + level;
  advice.textContent = hint; value.append(tag, advice);
  if (link) {
    const a = document.createElement("a");
    a.href = link; a.target = "_blank"; a.rel = "noopener"; a.textContent = "Mở ảnh";
    value.append(a);
  }
  row.append(title, value);
  return row;
}

async function refreshDiagnostics() {
  const camera = get("camera").value;
  if (!camera) return;
  let data;
  try {
    data = await api("/console/system?camera=" + encodeURIComponent(camera));
  } catch (err) {
    if (get("camera").value === camera) {
      get("checks").replaceChildren();
      get("diag-error").textContent = "Chưa đọc được trạng thái. " + err.message;
      get("diag-error").hidden = false;
    }
    return;
  }
  if (get("camera").value !== camera) return;
  get("diag-error").hidden = true;
  get("diag-camera").textContent = "Trạng thái hệ thống trên PC · " + camera;
  const when = t => new Date(t * 1000).toLocaleString("vi-VN");
  const delay = data.seen ? "Lần hỏi lệnh cuối lúc " + when(data.seen) + "." : "Nạp firmware, kiểm tra Wi-Fi 2,4 GHz và IP của PC.";
  const photo = data.photo;
  const missing = Object.keys(data.models).filter(k => !data.models[k]);
  const gib = data.disk_free == null ? null : data.disk_free / (1024 ** 3);
  const mqtt = data.mqtt;
  get("checks").replaceChildren(
    checkRow("Camera ESP32", data.online ? "ok" : data.seen ? "bad" : "wait",
      data.online ? "Đang online" : data.seen ? "Mất liên lạc" : "Chưa thấy", delay),
    checkRow("Thư viện người quen", people.length ? "ok" : "wait",
      people.length ? people.length + " người đã đăng ký" : "Chưa đăng ký",
      people.length ? "Đang bật nhận diện người quen tự động." : "Vào thẻ Người quen để thêm ảnh chủ nhà."),
    checkRow("Ảnh gần nhất", photo ? "ok" : "wait",
      photo ? (({ probe: "Ảnh định kỳ", ...sources })[photo.source] || "Ảnh lưu") : "Chờ JPEG",
      photo ? photo.name + " · " + when(photo.at) : "Đứng trước PIR hoặc gửi lệnh c qua Serial.", photo?.url),
    checkRow("Mô hình AI", missing.length ? "bad" : "ok", missing.length ? "Thiếu mô hình" : "Đã nạp 3/3",
      missing.length ? "Thiếu " + missing.join(", ") + "." : Object.keys(data.models).join(" · ")),
    checkRow("Ổ lưu ảnh", gib == null || gib < 1 ? "bad" : "ok",
      gib == null ? "Lỗi đọc ổ" : (gib < 1 ? "Sắp đầy" : "Còn trống"),
      gib == null ? "Kiểm tra quyền ghi thư mục captures." : gib.toLocaleString("vi-VN", { maximumFractionDigits: 1 }) + " GiB trống."),
    checkRow("Telegram", data.telegram ? "ok" : "wait", data.telegram ? "Đã cấu hình" : "Chưa cấu hình",
      data.telegram ? "Gửi tin kèm ảnh bằng chứng tự động." : "Điền bot token và chat ID nếu muốn nhận tin."),
    checkRow("Mosquitto MQTT", mqtt === "connected" ? "ok" : mqtt === "disabled" ? "wait" : "bad",
      mqtt === "connected" ? "Đã kết nối" : mqtt === "disabled" ? "Chưa bật" : "Mất kết nối",
      mqtt === "connected" ? "Đang đồng bộ thời gian thực với ứng dụng điện thoại." : "Kiểm tra broker MQTT và cấu hình tài khoản.")
  );
}

/* ---------- EVENT BINDINGS ---------- */
get("toggle-token").onclick = () => {
  const inp = get("token-input");
  const show = inp.type === "password";
  inp.type = show ? "text" : "password";
  get("toggle-token").textContent = show ? "Ẩn" : "Hiện";
};

get("login-form").onsubmit = guarded(async e => {
  e.preventDefault();
  await api("/console/login", { token: get("token-input").value });
  get("token-input").value = "";
  message("");
  await refresh();
});

for (const btn of document.querySelectorAll(".tab")) {
  btn.onclick = () => switchTab(btn.dataset.tab);
}
get("go-faces-btn").onclick = () => switchTab("faces");
get("jump-zone").onclick = () => switchTab("zone");

get("camera").onchange = guarded(async () => {
  editing = false; pickedEvent = null; get("stopinfo").textContent = "";
  if (liveMode) stopLive();
  render();
  if (activeTab === "recordings") await refreshRecordings();
  if (activeTab === "system") await refreshDiagnostics();
});

for (const btn of document.querySelectorAll(".mode-btn")) {
  btn.onclick = guarded(async () => {
    const mode = btn.dataset.mode;
    await api("/console/mode", { camera: get("camera").value, mode });
    message("Đã chuyển sang chế độ: " + (modeLabels[mode] || mode) + ".");
    await refresh();
  });
}

for (const btn of document.querySelectorAll("#event-filters .filter-pill")) {
  btn.onclick = () => {
    eventFilter = btn.dataset.filter;
    for (const b of document.querySelectorAll("#event-filters .filter-pill")) b.classList.toggle("active", b === btn);
    render();
  };
}
for (const btn of document.querySelectorAll(".rec-filter")) {
  btn.onclick = () => {
    recFilter = btn.dataset.recFilter;
    for (const b of document.querySelectorAll(".rec-filter")) b.classList.toggle("active", b === btn);
    renderRecordings();
  };
}

get("live").onclick = toggleLive;
get("quick-rec").onclick = guarded(async () => {
  const cam = get("camera").value || "cam01";
  const on = !!(recordingsStatus[cam] && recordingsStatus[cam].recording);
  await controlRecording(on ? "stop" : "start");
  message(on ? "Đã dừng ghi hình và lưu video." : "Đã bắt đầu ghi hình trực tiếp.");
});
get("rec-manual-btn").onclick = guarded(async () => {
  const on = !!(recData.status && recData.status.recording);
  await controlRecording(on ? "stop" : "start");
  message(on ? "Đã dừng ghi hình và lưu video." : "Đã bắt đầu ghi hình trực tiếp.");
});
get("rec-auto-btn").onclick = guarded(async () => {
  const on = !!(recData.status && recData.status.auto_record);
  await controlRecording(on ? "auto_off" : "auto_on");
  message(on ? "Đã tắt tự ghi khi có chuyển động." : "Đã bật tự ghi liên tục khi có chuyển động.");
});
get("rec-refresh-btn").onclick = guarded(refreshRecordings);
get("rec-player-close").onclick = () => {
  const v = get("rec-video"); v.pause(); v.removeAttribute("src"); v.hidden = true;
  const i = get("rec-photo-view"); i.removeAttribute("src"); i.hidden = true;
  get("rec-player-wrap").hidden = true;
};
get("stop").onclick = guarded(async () => {
  await api("/console/silence", { camera: get("camera").value });
  get("stopinfo").textContent = "Đã gửi lệnh tắt còi & đèn. ESP32 thực thi ngay ở lượt hỏi tiếp theo.";
  message("Đã gửi lệnh tắt còi và đèn.");
});
get("test").onclick = guarded(async () => {
  await api("/console/test", { camera: get("camera").value });
  message("Đã gửi lệnh thử còi 3 giây.");
});

get("zone-refresh-img").onclick = guarded(async () => {
  const cam = get("camera").value;
  const res = await fetch("/console/preview?camera=" + encodeURIComponent(cam) + "&raw=1&t=" + Date.now(), { cache: "no-store" });
  if (!res.ok) throw new Error("Chưa có khung hình mới từ camera.");
  const url = URL.createObjectURL(await res.blob());
  const next = new Image();
  next.onload = () => { image = next; drawZone(); URL.revokeObjectURL(url); message("Đã cập nhật ảnh mới nhất để vẽ vùng cấm."); };
  next.onerror = () => { URL.revokeObjectURL(url); message("Không mở được ảnh từ camera.", true); };
  next.src = url;
});

get("save").onclick = guarded(async () => {
  const rect = coords();
  if (!rect || rect.some(n => !Number.isFinite(n) || n < 0 || n > 1) || rect[2] - rect[0] < .01 || rect[3] - rect[1] < .01) {
    throw new Error("Vùng chưa hợp lệ. Hãy kéo từ một góc đến góc đối diện trên ảnh.");
  }
  await api("/console/zone", { camera: get("camera").value, rect, version: editVersion });
  editing = false;
  message("Đã lưu vùng cấm cho camera.");
  await refresh();
});

get("clear").onclick = guarded(async () => {
  await api("/console/zone", { camera: get("camera").value, rect: null, version: editVersion });
  editing = false;
  message("Đã xóa vùng cấm.");
  await refresh();
});

get("diag-refresh").onclick = () => refreshDiagnostics();

/* Face enrollment bindings */
get("face-name").oninput = get("face-name").onchange = updateEnrollButton;
get("pick-photos").onclick = () => get("face-files").click();
get("face-files").onchange = e => { if (e.target.files?.length) addFilesToQueue(e.target.files); e.target.value = ""; };
get("snap-camera").onclick = captureFromCamera;
get("toggle-face-cam").onclick = toggleFaceCam;
get("clear-queue").onclick = () => { photoQueue = []; badPhotoIndex = null; faceMessage(""); renderQueue(); };

const dropZone = get("drop-zone");
["dragenter", "dragover"].forEach(ev => dropZone.addEventListener(ev, e => { e.preventDefault(); dropZone.classList.add("dragover"); }));
["dragleave", "drop"].forEach(ev => dropZone.addEventListener(ev, e => { e.preventDefault(); dropZone.classList.remove("dragover"); }));
dropZone.addEventListener("drop", e => {
  if (e.dataTransfer?.files?.length) addFilesToQueue(e.dataTransfer.files);
});

get("face-form").onsubmit = async e => {
  e.preventDefault();
  const name = get("face-name").value.trim();
  if (!name) {
    faceMessage("Hãy nhập tên người quen vào ô phía trên trước khi đăng ký.", true);
    get("face-name").focus();
    return;
  }
  if (photoQueue.length < 2) {
    faceMessage("Cần ít nhất 2 ảnh đạt chuẩn khuôn mặt để đăng ký (hiện có " + photoQueue.length + " ảnh).", true);
    return;
  }
  const btn = get("enroll-submit");
  btn.disabled = true; btn.textContent = "Đang kiểm tra & lưu khuôn mặt…";
  faceMessage(""); badPhotoIndex = null;
  try {
    const res = await api("/console/faces", { name, images: photoQueue.map(p => p.dataUrl) });
    people = res.people || [];
    avatarNonce = Date.now();
    photoQueue = [];
    get("face-name").value = "";
    stopFaceCam();
    renderQueue();
    renderPeople();
    faceMessage("Đã đăng ký \"" + res.person.name + "\" thành công từ " + res.person.samples + " ảnh! Có hiệu lực ngay.");
    message("Đã thêm người quen \"" + res.person.name + "\".");
  } catch (err) {
    if (err.data?.photo_index) { badPhotoIndex = err.data.photo_index; renderQueue(); }
    faceMessage(err.message, true);
  } finally {
    btn.disabled = false;
    btn.textContent = "Đăng ký người quen";
  }
};

if (location.hash === "#kiem-tra") switchTab("system");
guarded(refresh)();
