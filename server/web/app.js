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
  activeTab = name;
  for (const btn of document.querySelectorAll(".tab")) {
    const on = btn.dataset.tab === name;
    btn.classList.toggle("active", on);
    btn.setAttribute("aria-selected", on ? "true" : "false");
  }
  for (const id of ["monitor", "faces", "zone", "system"]) {
    get("panel-" + id).hidden = id !== name;
  }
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

function eventTitle(row) {
  const report = row.report;
  const stages = {
    pet_unchecked: "Thấy thú nuôi, thiếu ảnh xác minh",
    check: "Đang chụp kiểm tra",
    unclassified: "Chuyển động chưa phân loại",
    cleared: "Đã kiểm tra · an toàn",
    verify: "Đang xác minh khuôn mặt",
    pre: "Cảnh báo trước khi bật còi",
    ring: "Đang bật còi báo động",
    known: "Người quen · đã hủy báo động",
    stopped: "Chủ nhà đã tắt còi",
    done: "Đã hết thời lượng còi",
    expired: "Hết cửa sổ xử lý"
  };
  if (row.stage) {
    const base = row.source === "vision" && row.stage === "ring" ? "Cảnh báo qua điện thoại" : (stages[row.stage] || row.stage);
    return row.reason && reason[row.reason] ? base + " · " + reason[row.reason] : base;
  }
  if (report) {
    if (report.alarm && !["pir", "retry", "vision"].includes(row.source)) {
      return "Mô phỏng · " + (report.reasons || []).map(k => reason[k] || k).join(", ");
    }
    return labels[report.p2] || report.p2 || "Đã phân tích";
  }
  return "Đang xử lý…";
}

function eventTone(row) {
  if (["ring", "pre"].includes(row.stage)) return "red";
  if (["verify", "unclassified"].includes(row.stage) || row.report?.p2 === "uncertain") return "amber";
  if (row.stage === "known" || row.report?.p2 === "pet_only") return "green";
  return "slate";
}

function matchesFilter(row) {
  if (eventFilter === "all") return true;
  if (eventFilter === "alert") return ["ring", "pre", "verify", "unclassified"].includes(row.stage) || !!row.report?.alarm;
  if (eventFilter === "person") return row.report?.p2 === "person" || row.stage === "known";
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
    const dot = document.createElement("span");
    dot.className = "tone tone-" + eventTone(row);
    const txt = document.createElement("span");
    txt.textContent = eventTitle(row);
    wrap.append(dot, txt);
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
  photo.src = uri; photo.hidden = false; get("empty").hidden = true;
  if (item) {
    ov.textContent = eventTitle(item); ov.hidden = false;
    get("imageinfo").textContent = "Sự kiện " + item.event + " · " + new Date(item.at * 1000).toLocaleTimeString("vi-VN");
  }
}

async function refresh() {
  const data = await api("/console/events");
  latest = data.events; modes = data.modes; zones = data.zones;
  zoneVersions = data.zone_versions || {}; heartbeats = data.heartbeats; sceneIssues = data.scene_issues || {};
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
  if (activeTab === "system") await refreshDiagnostics();
  if (!timer) timer = setInterval(guarded(refresh), 3500);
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
  let skipped = 0;
  for (const file of files) {
    if (photoQueue.length >= 12) { skipped++; continue; }
    try {
      const dataUrl = await compressImage(file);
      photoQueue.push({ dataUrl, label: file.name || "Ảnh" });
    } catch {
      skipped++;
    }
  }
  renderQueue();
  if (skipped) faceMessage("Tối đa 12 ảnh cho mỗi người (một số ảnh thừa hoặc lỗi đã bỏ qua).", true);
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
  const nameOk = get("face-name").value.trim().length > 0;
  get("enroll-submit").disabled = !(nameOk && photoQueue.length >= 2 && photoQueue.length <= 12);
}

async function captureFromCamera() {
  if (photoQueue.length >= 12) { faceMessage("Đã đủ tối đa 12 ảnh.", true); return; }
  const cam = get("camera").value;
  if (!cam) return;
  const btn = get("snap-camera");
  btn.disabled = true; btn.textContent = "Đang chụp…";
  faceMessage("");
  try {
    const res = await fetch("/console/preview?camera=" + encodeURIComponent(cam) + "&t=" + Date.now(), { cache: "no-store" });
    if (!res.ok) throw new Error("Camera chưa gửi khung hình mới. Hãy đảm bảo ESP32 đang bật và kết nối Wi-Fi.");
    const blob = await res.blob();
    const dataUrl = await compressImage(blob);
    photoQueue.push({ dataUrl, label: "OV3660" });
    badPhotoIndex = null;
    renderQueue();
    faceMessage("Đã thêm 1 ảnh trực tiếp từ camera OV3660 (tổng " + photoQueue.length + " ảnh).");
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

for (const btn of document.querySelectorAll(".filter-pill")) {
  btn.onclick = () => {
    eventFilter = btn.dataset.filter;
    for (const b of document.querySelectorAll(".filter-pill")) b.classList.toggle("active", b === btn);
    render();
  };
}

get("live").onclick = toggleLive;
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
  const res = await fetch("/console/preview?camera=" + encodeURIComponent(cam) + "&t=" + Date.now(), { cache: "no-store" });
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
get("face-name").oninput = updateEnrollButton;
get("pick-photos").onclick = () => get("face-files").click();
get("face-files").onchange = e => { if (e.target.files?.length) addFilesToQueue(e.target.files); e.target.value = ""; };
get("snap-camera").onclick = captureFromCamera;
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
  if (!name || photoQueue.length < 2) return;
  const btn = get("enroll-submit");
  btn.disabled = true; btn.textContent = "Đang kiểm tra & lưu khuôn mặt…";
  faceMessage(""); badPhotoIndex = null; renderQueue();
  try {
    const res = await api("/console/faces", { name, images: photoQueue.map(p => p.dataUrl) });
    people = res.people || [];
    avatarNonce = Date.now();
    photoQueue = [];
    get("face-name").value = "";
    renderQueue();
    renderPeople();
    faceMessage("Đã đăng ký \"" + res.person.name + "\" thành công từ " + res.person.samples + " ảnh! Có hiệu lực ngay.");
    message("Đã thêm người quen \"" + res.person.name + "\".");
  } catch (err) {
    if (err.data?.photo_index) { badPhotoIndex = err.data.photo_index; renderQueue(); }
    faceMessage(err.message, true);
  } finally {
    btn.textContent = "Đăng ký người quen";
    updateEnrollButton();
  }
};

if (location.hash === "#kiem-tra") switchTab("system");
guarded(refresh)();
