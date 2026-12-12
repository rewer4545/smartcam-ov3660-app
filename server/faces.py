"""Local face enrollment and conservative comparison for VGA/QVGA images."""
import argparse
import base64
import binascii
import hashlib
import json
import os
import re
import threading
from pathlib import Path

import cv2
import numpy as np

from p2 import atomic_text

MODELS = Path(__file__).resolve().parents[1] / "models"
YUNET = ("face_detection_yunet_2023mar.onnx", "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4")
SFACE = ("face_recognition_sface_2021dec_int8.onnx", "2b0e941e6f16cc048c20aee0c8e31f569118f65d702914540f7bfdc14048d78a")
MIN_FACE = 56
MIN_DETAIL = 35.0
KNOWN = .45
UNKNOWN = .25
GALLERY_FILE = "nguoi_quen.json"
AVATAR_DIR = "avatars"
NAME_PATTERN = re.compile(r"[\w .-]{1,40}")
MAX_ENROLL_BYTES = 8 * 1024 * 1024

REASON_VI = {
    "small_or_clipped": "Khuôn mặt quá nhỏ hoặc bị cắt sát mép ảnh (cần chụp gần hơn, rõ mặt).",
    "pose_or_occlusion": "Mặt bị nghiêng nhiều, khuất mắt/mũi/miệng hoặc đeo khẩu trang.",
    "blur_or_low_contrast": "Ảnh bị mờ hoặc thiếu sáng, độ nét chưa đạt chuẩn.",
    "alignment_failed": "Không căn chỉnh được khuôn mặt từ ảnh này.",
    "low_quality": "Chất lượng khuôn mặt chưa đạt chuẩn.",
}


class EnrollmentError(ValueError):
    def __init__(self, message, *, photo_index=None, reason="invalid"):
        super().__init__(message)
        self.photo_index = photo_index
        self.reason = reason


def weights(model):
    data = (MODELS / model[0]).read_bytes()
    if hashlib.sha256(data).hexdigest() != model[1]:
        raise ValueError(f"Sai mã kiểm tra của mô hình {model[0]}")
    return "onnx", np.frombuffer(data, np.uint8), np.empty(0, np.uint8)


def decode(data):
    return cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR) if data else None


class Faces:
    def __init__(self):
        self.detector = cv2.FaceDetectorYN.create(*weights(YUNET), (320, 240), .80, .3, 100)
        self.encoder = cv2.FaceRecognizerSF.create(*weights(SFACE))
        self._lock = threading.Lock()

    def try_observe(self, image):
        """Non-blocking observe for live stream overlay; yields immediately if alarm verification is busy."""
        if image is None or not self._lock.acquire(blocking=False):
            return None
        try:
            return self._observe_unlocked(image, calibrate=False)
        finally:
            self._lock.release()

    def aligned_quality(self, image, row):
        aligned = self.encoder.alignCrop(image, row)
        gray = cv2.cvtColor(aligned, cv2.COLOR_BGR2GRAY)[17:96, 16:96]
        return aligned, float(cv2.Laplacian(gray,cv2.CV_32F).var()), float(gray.std())

    def observe(self, image, *, calibrate=False):
        """Detect once per image. Measure size in original pixels and sharpness on the aligned face."""
        if image is None:
            return []
        with self._lock:
            return self._observe_unlocked(image, calibrate=calibrate)

    def _observe_unlocked(self, image, *, calibrate=False):
        h, w = image.shape[:2]
        self.detector.setInputSize((w, h))
        _, found = self.detector.detect(image)
        observations = []
        for row in ([] if found is None else found):
            x, y, fw, fh = (float(v) for v in row[:4])
            box = [max(0, round(x)), max(0, round(y)), min(w, round(x + fw)), min(h, round(y + fh))]
            x1, y1, x2, y2 = box
            item = {"box": box, "reason": "low_quality"}
            observations.append(item)
            # Measure original pixels even when the enrollment quality gate rejects this face.
            item["width_px"], item["height_px"] = x2-x1,y2-y1
            if x2>x1 and y2>y1:
                crop = cv2.cvtColor(image[y1:y2,x1:x2],cv2.COLOR_BGR2GRAY)
                item["raw_detail"] = round(float(cv2.Laplacian(crop,cv2.CV_32F).var()),2)
            aligned = None
            if calibrate:
                try:
                    aligned, detail, contrast = self.aligned_quality(image,row)
                    item["aligned_detail"] = round(detail,2)
                except cv2.error:
                    item["reason"] = "alignment_failed"
                    continue
            if min(x2-x1, y2-y1) < MIN_FACE or x < -2 or y < -2 or x+fw > w+2 or y+fh > h+2:
                item["reason"] = "small_or_clipped"
                continue
            points = row[4:14].reshape(5, 2)
            eyes = points[:2]
            nose = points[2]
            eye_gap = float(np.linalg.norm(eyes[0]-eyes[1]))
            if (float(row[-1]) < .85 or eye_gap < .23*fw
                    or abs(float(eyes[0,1]-eyes[1,1])) > .36*eye_gap
                    or not min(eyes[:,0]) <= nose[0] <= max(eyes[:,0])):
                item["reason"] = "pose_or_occlusion"
                continue
            mouth = points[3:5].mean(axis=0)
            eye_center = eyes.mean(axis=0)
            if (not eye_center[1] < nose[1] < mouth[1] or mouth[1]-eye_center[1] < .20*fh or
                    abs(mouth[0]-eye_center[0]) > .28*fw):
                item["reason"] = "pose_or_occlusion"
                continue
            if aligned is None:
                aligned, detail, contrast = self.aligned_quality(image,row)
                item["aligned_detail"] = round(detail,2)
            if detail < MIN_DETAIL or contrast < 16:
                item["reason"] = "blur_or_low_contrast"
                continue
            feat = self.encoder.feature(aligned).flatten()
            length = np.linalg.norm(feat)
            if np.isfinite(length) and length > 0:
                item.update(reason="clear", vector=feat / length)
        return observations


def read_gallery(root):
    path = root / GALLERY_FILE
    if not path.exists():
        return {}, "empty"
    data = path.read_bytes()
    payload = json.loads(data)
    if payload.get("model") != SFACE[1]:
        raise ValueError("Mô hình không khớp. Đăng ký lại thư viện người quen.")
    gallery = {}
    for name, rows in payload["people"].items():
        a = np.asarray(rows, dtype=np.float32)
        if a.ndim != 2 or a.shape[1] != 128 or len(a) < 2 or not np.isfinite(a).all():
            raise ValueError(f"Dữ liệu người quen không hợp lệ: {name}")
        norms = np.linalg.norm(a, axis=1, keepdims=True)
        if np.any(norms < .001):
            raise ValueError("Vector khuôn mặt không hợp lệ")
        gallery[name] = a / norms
    return gallery, hashlib.sha256(data).hexdigest()


def compare(vector, gallery):
    if not gallery:
        return {"vote": "uncertain", "reason": "empty_gallery"}
    scores = sorted(((float(np.max(ref @ vector)), name) for name, ref in gallery.items()), reverse=True)
    best, name = scores[0]
    vote = {"score": round(best, 4)}
    if best >= KNOWN and (len(scores) == 1 or best - scores[1][0] >= .06):
        vote.update(vote="known", name=name)
    elif best < UNKNOWN:
        vote.update(vote="unknown")
    else:
        vote.update(vote="uncertain", reason="borderline")
    return vote


def avatar_path(root, name):
    digest = hashlib.sha256(name.encode("utf-8")).hexdigest()[:24]
    return Path(root) / AVATAR_DIR / f"{digest}.jpg"


def _write_avatar(root, name, image, box):
    h, w = image.shape[:2]
    x1, y1, x2, y2 = box
    bw, bh = max(1, x2 - x1), max(1, y2 - y1)
    side = int(max(bw, bh) * 1.55)
    cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
    left = max(0, cx - side // 2)
    top = max(0, cy - side // 2)
    right = min(w, left + side)
    bottom = min(h, top + side)
    left = max(0, right - side)
    top = max(0, bottom - side)
    crop = image[top:bottom, left:right]
    if crop.size == 0:
        return False
    thumb = cv2.resize(crop, (160, 160), interpolation=cv2.INTER_AREA)
    ok, encoded = cv2.imencode(".jpg", thumb, [cv2.IMWRITE_JPEG_QUALITY, 84])
    if not ok:
        return False
    target = avatar_path(root, name)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f".{target.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_bytes(encoded.tobytes())
    os.replace(tmp, target)
    return True


def decode_image_item(item, index):
    if isinstance(item, (bytes, bytearray)):
        return bytes(item)
    if not isinstance(item, str) or not item.strip():
        raise EnrollmentError(f"Ảnh #{index} không hợp lệ.", photo_index=index, reason="invalid_image")
    text = item.strip()
    if text.startswith("data:"):
        _, sep, payload = text.partition(",")
        if not sep:
            raise EnrollmentError(f"Ảnh #{index} sai định dạng dữ liệu.", photo_index=index, reason="invalid_image")
        text = payload
    try:
        raw = base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError):
        raise EnrollmentError(f"Ảnh #{index} không giải mã được.", photo_index=index, reason="invalid_image")
    if not raw or len(raw) > 4 * 1024 * 1024:
        raise EnrollmentError(f"Ảnh #{index} quá lớn (tối đa 4 MB mỗi ảnh).", photo_index=index, reason="too_large")
    return raw


def list_people(root):
    root = Path(root)
    gallery, _ = read_gallery(root)
    return [
        {"name": name, "samples": int(len(rows)), "avatar": avatar_path(root, name).is_file()}
        for name, rows in sorted(gallery.items(), key=lambda item: item[0].casefold())
    ]


def enroll_person(root, name, images, *, face=None, save_avatar=True):
    root = Path(root)
    clean_name = name.strip() if isinstance(name, str) else ""
    if not NAME_PATTERN.fullmatch(clean_name):
        raise EnrollmentError("Tên người quen dài 1–40 ký tự (chữ, số, khoảng trắng, dấu . hoặc -).", reason="invalid_name")
    if not isinstance(images, (list, tuple)) or not 2 <= len(images) <= 12:
        raise EnrollmentError("Cần từ 2 đến 12 ảnh khác nhau của cùng một người.", reason="invalid_count")
    engine = face or Faces()
    samples, pixels = [], set()
    first_crop = None
    for idx, item in enumerate(images, start=1):
        raw = decode_image_item(item, idx)
        image = decode(raw)
        if image is None:
            raise EnrollmentError(f"Ảnh #{idx} không đọc được (hãy chọn ảnh JPG/PNG).", photo_index=idx, reason="decode_failed")
        digest = hashlib.sha256(image.tobytes()).digest()
        if digest in pixels:
            raise EnrollmentError(f"Ảnh #{idx} bị trùng lặp với ảnh trước đó.", photo_index=idx, reason="duplicate")
        pixels.add(digest)
        h, w = image.shape[:2]
        if max(h, w) > 1920:
            scale = 1600.0 / max(h, w)
            image = cv2.resize(image, (max(1, round(w * scale)), max(1, round(h * scale))), interpolation=cv2.INTER_AREA)
        observations = engine.observe(image)
        if len(observations) == 0:
            raise EnrollmentError(f"Ảnh #{idx}: Không tìm thấy khuôn mặt nào.", photo_index=idx, reason="no_face")
        if len(observations) > 1:
            raise EnrollmentError(f"Ảnh #{idx}: Có {len(observations)} khuôn mặt (chỉ chọn ảnh 1 người).", photo_index=idx, reason="multiple_faces")
        obs = observations[0]
        if "vector" not in obs:
            reason_code = obs.get("reason", "low_quality")
            detail = REASON_VI.get(reason_code, "Ảnh chưa đủ rõ.")
            raise EnrollmentError(f"Ảnh #{idx}: {detail}", photo_index=idx, reason=reason_code)
        vector = obs["vector"]
        if samples and max(float(s @ vector) for s in samples) < KNOWN:
            raise EnrollmentError(
                f"Ảnh #{idx}: Khuôn mặt không khớp với ảnh trước đó của \"{clean_name}\".",
                photo_index=idx,
                reason="mismatch",
            )
        if first_crop is None:
            first_crop = (image, obs["box"])
        samples.append(vector)
    root.mkdir(parents=True, exist_ok=True)
    from p2 import exclusive_analyzer
    # Serialize two enrollment commands; the live reader sees one complete snapshot.
    with exclusive_analyzer(root):
        gallery, _ = read_gallery(root)
        gallery[clean_name] = np.stack(samples)
        atomic_text(root / GALLERY_FILE, json.dumps({
            "model": SFACE[1], "people": {key: a.tolist() for key, a in gallery.items()}
        }, ensure_ascii=False))
        avatar_saved = bool(save_avatar and first_crop and _write_avatar(root, clean_name, *first_crop))
    return {"name": clean_name, "samples": len(samples), "avatar": avatar_saved}


def delete_person(root, name):
    root = Path(root)
    clean_name = name.strip() if isinstance(name, str) else ""
    if not clean_name:
        raise EnrollmentError("Thiếu tên người quen cần xóa.", reason="invalid_name")
    from p2 import exclusive_analyzer
    root.mkdir(parents=True, exist_ok=True)
    with exclusive_analyzer(root):
        gallery, _ = read_gallery(root)
        if clean_name not in gallery:
            raise KeyError(clean_name)
        del gallery[clean_name]
        atomic_text(root / GALLERY_FILE, json.dumps({
            "model": SFACE[1], "people": {key: a.tolist() for key, a in gallery.items()}
        }, ensure_ascii=False))
        try:
            avatar_path(root, clean_name).unlink()
        except FileNotFoundError:
            pass
    return True


_ENROLL_LOCK = threading.Lock()
_ENROLL_ENGINE = None


def enroll_via_api(root, name, images, *, face=None):
    global _ENROLL_ENGINE
    with _ENROLL_LOCK:
        engine = face
        if engine is None:
            if _ENROLL_ENGINE is None:
                _ENROLL_ENGINE = Faces()
            engine = _ENROLL_ENGINE
        return enroll_person(root, name, images, face=engine, save_avatar=True)


def check_face_via_api(image_item, *, face=None):
    """Instant single-photo face quality check for interactive PC/mobile enrollment."""
    global _ENROLL_ENGINE
    raw = decode_image_item(image_item, 1)
    image = decode(raw)
    if image is None:
        return {"ok": False, "reason": "decode_failed", "detail": "Không đọc được tệp ảnh (hãy chọn JPG/PNG)."}
    h, w = image.shape[:2]
    if max(h, w) > 1920:
        scale = 1600.0 / max(h, w)
        image = cv2.resize(image, (max(1, round(w * scale)), max(1, round(h * scale))), interpolation=cv2.INTER_AREA)
    with _ENROLL_LOCK:
        engine = face
        if engine is None:
            if _ENROLL_ENGINE is None:
                _ENROLL_ENGINE = Faces()
            engine = _ENROLL_ENGINE
        observations = engine.observe(image, calibrate=True)
    if len(observations) == 0:
        return {"ok": False, "reason": "no_face", "detail": "Không thấy khuôn mặt trong ảnh (hãy đứng gần 40–70 cm và nhìn thẳng camera)."}
    if len(observations) > 1:
        return {"ok": False, "reason": "multiple_faces", "detail": f"Phát hiện {len(observations)} khuôn mặt (chỉ chọn ảnh 1 người)."}
    obs = observations[0]
    wpx, hpx = obs.get("width_px", 0), obs.get("height_px", 0)
    detail_score = obs.get("aligned_detail")
    if "vector" not in obs:
        code = obs.get("reason", "low_quality")
        msg = REASON_VI.get(code, "Ảnh chưa đủ rõ.")
        if code == "small_or_clipped":
            msg = f"Khuôn mặt hơi nhỏ ({wpx}×{hpx} px, cần ≥{MIN_FACE} px) — hãy đứng gần OV3660 khoảng 40–70 cm hoặc dùng ảnh selfie điện thoại."
        elif code == "blur_or_low_contrast":
            msg = f"Ảnh hơi mờ hoặc thiếu sáng (độ nét {detail_score or 0:.0f}, cần ≥{int(MIN_DETAIL)}) — hãy bật thêm đèn, đứng gần 40–70 cm hoặc chọn ảnh từ điện thoại."
        return {"ok": False, "reason": code, "detail": msg, "width_px": wpx, "height_px": hpx, "aligned_detail": detail_score}
    return {
        "ok": True,
        "reason": "clear",
        "detail": f"Ảnh đạt chuẩn khuôn mặt ({wpx}×{hpx} px, độ nét tốt).",
        "width_px": wpx,
        "height_px": hpx,
        "aligned_detail": detail_score,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, default=Path(__file__).parent / "state")
    parser.add_argument("--ten", required=True, help="Tên hiển thị")
    parser.add_argument("--anh", nargs="+", required=True, type=Path, help="2–12 ảnh rõ của cùng một người")
    args = parser.parse_args()
    try:
        raw_images = [path.read_bytes() for path in args.anh]
        info = enroll_person(args.state, args.ten, raw_images)
    except EnrollmentError as exc:
        parser.error(str(exc))
    print(f"Đã đăng ký {info['name']} từ {info['samples']} ảnh.")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, RuntimeError) as exc:
        raise SystemExit(str(exc))
