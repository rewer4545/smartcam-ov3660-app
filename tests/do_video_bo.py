"""Đo lại 30 loạt ảnh đã đánh nhãn trong bản quay màn hình OV3660 ngày 21/11/2026."""
import argparse
import csv
from copy import deepcopy
import hashlib
import sys
import tempfile
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "server"))
from actions import Store
from detector import Detector
from faces import KNOWN, decode
from p2 import Analyzer
from thu_video import camera_region, crop_camera, encode_frame
from watch import Watch

CLIP_SHA = "8341749160e2ef6d0352a021b6438968ed9480008b1bcfad6e4af74de89f1903"
ROI = (374, 159, 480, 320)
MASKS = [(402, 0, 78, 26)]
WINDOWS = sorted([(s, "trong") for s in (*range(6, 18, 2), 65, 67, 69, 71)]
                 + [(s, "nguoi") for s in (*range(35, 63, 2), 74, 76, 78, 80, 82, 84)])
LEVELS = ("hien-thi", "thap", "360p")


def read_samples(path):
    """Only replay the labelled recording. Frame indices below use its 30-fps screen clock."""
    with path.open("rb") as source:
        digest = hashlib.sha256()
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    if digest.hexdigest() != CLIP_SHA:
        raise ValueError("Nhãn và vùng cắt này chỉ dành cho tệp MP4 đã ghi ngày 21/11. Với video khác, dùng server/thu_video.py.")
    wanted = {start * 30 + k * 10: start for start, _ in WINDOWS for k in range(5)}
    cap = cv2.VideoCapture(str(path))
    samples = {start: [] for start, _ in WINDOWS}
    try:
        if not cap.isOpened() or abs(cap.get(cv2.CAP_PROP_FPS) - 30) > .01:
            raise ValueError("Không đọc được video ở nhịp ghi màn hình 30 fps.")
        region = camera_region(int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)), ROI, MASKS)
        for index in range(max(wanted) + 1):
            if not cap.grab():
                raise ValueError(f"Thiếu khung tại {index}.")
            if index in wanted:
                ok, frame = cap.retrieve()
                if not ok:
                    raise ValueError(f"Không giải mã được khung {index}.")
                samples[wanted[index]].append(crop_camera(frame, region))
    finally:
        cap.release()
    return samples


def write_csv(path, rows):
    with path.open("x", encoding="utf-8-sig", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def same_session_gallery(samples, watch):
    # Only held in RAM. Use the first eligible face from each of two disjoint reference windows.
    refs, times = [], []
    for start in (41, 47):
        for i, photo in enumerate(samples[start]):
            found = watch.faces.observe(decode(encode_frame(photo, "hien-thi")))
            if len(found) == 1 and "vector" in found[0]:
                vector = found[0]["vector"]
                if not refs or float(refs[0] @ vector) >= KNOWN:
                    refs.append(vector)
                    times.append(round(start + i / 3, 3))
                    break
    if len(refs) != 2:
        raise ValueError("Không đủ hai ảnh mẫu nhất quán trong cửa sổ đã chọn.")
    return {"mau_thu": np.stack(refs)}, times


def run(video, destination, compare_same_session=False):
    if destination.exists():
        raise ValueError("Chọn thư mục kết quả mới.")
    samples = read_samples(video)
    rows = []
    details = []
    matched_rows = []
    with tempfile.TemporaryDirectory() as scratch:
        base = Path(scratch)
        state, output = base / "state", base / "captures"
        store = Store(state, output)
        watch = Watch(state, store)
        analyzer = Analyzer(Detector(.45), 5, 2, .45, watch, False)
        gallery, reference_times = same_session_gallery(samples, watch) if compare_same_session else ({}, [])
        for mode in LEVELS:
            for start, truth in WINDOWS:
                folder = output / "camtest" / f"{mode}_{start:02d}"
                folder.mkdir(parents=True)
                data = [encode_frame(frame, mode) for frame in samples[start]]
                for i, jpeg in enumerate(data, 1):
                    (folder / f"{i:02d}.jpg").write_bytes(jpeg)
                report = analyzer.analyze(folder)
                if gallery and start >= 49 and truth == "nguoi":
                    # Use the normal tracker and voting rules; this diagnostic never publishes an event.
                    copies = deepcopy(report["frames"])
                    images = {f["file"]: j for f, j in zip(copies, data)}
                    probe = watch.assess(copies, images, {"zone": None}, gallery, 2)
                    identities = {t["identity"] for t in probe["tracks"]}
                    matched_rows.append({"muc": mode, "bat_dau_s": start, "moc_mau_s": "|".join(map(str, reference_times)),
                                         "p2": report["decision"], "nhan_dung_mau": int("known" in identities),
                                         "gan_la": int("unknown" in identities),
                                         "khung_khop": sum(any(d.get("face", {}).get("vote") == "known"
                                              for d in f["detections"]) for f in copies)})
                clear, with_face, attached_clear, supplemented = 0, 0, 0, 0
                for frame, jpeg in zip(report["frames"], data):
                    # Independent diagnostic, including frames where YOLOX missed the person.
                    observations = watch.faces.observe(decode(jpeg), calibrate=True)
                    hits = [d for d in frame["detections"] if d["label"] == "person"]
                    extra = any(d.get("view") == "compact_face" for d in hits)
                    supplemented += extra
                    eligible = any(o.get("reason") == "clear" for o in observations)
                    linked = any(d["face"].get("reason") == "empty_gallery" for d in hits)
                    with_face += bool(observations)
                    clear += eligible
                    attached_clear += linked
                    details.append({"muc": mode, "bat_dau_s": start, "nhan": truth, "khung": frame["index"],
                                    "thoi_diem_s": round(start + (frame["index"] - 1) / 3, 3),
                                    "yolox_nguoi": len(hits), "bo_sung_nho_mat": int(extra), "yunet_mat": len(observations),
                                    "mat_gan_nguoi_du_chuan": int(linked),
                                    "rong_mat_px": "|".join(str(o["width_px"]) for o in observations),
                                    "net_sau_can": "|".join(str(o.get("aligned_detail","")) for o in observations),
                                    "tinh_trang_mat": "|".join(o["reason"] for o in observations)})
                rows.append({"muc": mode, "bat_dau_s": start, "nhan": truth,
                             "rong": report["frames"][0]["width"], "cao": report["frames"][0]["height"],
                             "khung_nguoi": report["frame_hits"]["person"], "khung_bo_sung_nho_mat": supplemented, "khung_cho": report["frame_hits"]["dog"],
                             "khung_meo": report["frame_hits"]["cat"], "ket_luan": report["decision"],
                             "khung_co_mat": with_face, "khung_mat_du_chuan": clear,
                             "khung_mat_gan_nguoi_du_chuan": attached_clear,
                             "so_jpeg_khac_nhau": len(set(data))})
    destination.mkdir(parents=True, exist_ok=False)
    write_csv(destination / "video_bo_30_luot.csv", rows)
    write_csv(destination / "video_bo_tung_khung.csv", details)
    if matched_rows:
        write_csv(destination / "tu_doi_chieu_cung_buoi.csv", matched_rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", type=Path)
    parser.add_argument("thu_muc_moi", type=Path)
    parser.add_argument("--doi-chieu", action="store_true", help="Thử nhận lại cùng một người trong buổi này bằng hai mẫu tạm thời")
    args = parser.parse_args()
    try:
        run(args.video, args.thu_muc_moi, args.doi_chieu)
    except (ValueError, OSError) as exc:
        raise SystemExit(str(exc))
