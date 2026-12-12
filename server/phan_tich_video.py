"""Phân tích video thử thực tế: fps hiệu dụng, tỉ lệ thấy người/mặt, nhận mặt theo khoảng cách mô phỏng.

Ví dụ với bản ghi màn hình trang stream (vùng ảnh 470x310 tại x=380,y=165, hiển thị nhỏ hơn ảnh gốc 800 px):
  python server/phan_tich_video.py video.mp4 --vung 380,165,470,310 --he-so 1.667 --bat-dau 36 --ket-thuc 86

Thêm video của NGƯỜI KHÁC để đo điểm giống nhau giữa người lạ và người quen (cần cho tỉ lệ nhận nhầm):
  python server/phan_tich_video.py quen.mp4 --nguoi-khac la.mp4 ...

Thu nhỏ ảnh chỉ xấp xỉ khoảng cách. Trong đường cong, "qua cổng" tính kích thước, độ nét, tương phản;
cột này giữ cách tính của bản v2.1. Nhận danh tính P5 còn xét cắt khung, tư thế và nhiều JPEG khác nhau.
"""
import argparse
import json
import math
from pathlib import Path

import cv2
import numpy as np

from detector import Detector
from faces import Faces, KNOWN, MIN_DETAIL, MIN_FACE


def read_frame(cap, t, region, factor):
    cap.set(cv2.CAP_PROP_POS_FRAMES, int(t * cap.get(cv2.CAP_PROP_FPS)))
    ok, frame = cap.read()
    if not ok:
        return None
    if region:
        x, y, w, h = region
        if x+w > frame.shape[1] or y+h > frame.shape[0]:
            raise ValueError("Vùng cắt vượt ngoài kích thước bản ghi.")
        frame = frame[y:y + h, x:x + w]
    if factor != 1:
        frame = cv2.resize(frame, None, fx=factor, fy=factor, interpolation=cv2.INTER_CUBIC)
    return frame


def effective_fps(cap, region, start, end):
    """Số khung HÌNH MỚI mỗi giây trong bản ghi. Với bản ghi màn hình nén thấp đây chỉ là cận dưới."""
    fps = cap.get(cv2.CAP_PROP_FPS)
    per_second = int(round(fps))
    cap.set(cv2.CAP_PROP_POS_FRAMES, int(start * fps))
    previous, changed = None, []
    for _ in range(int((end - start) * fps)):
        ok, frame = cap.read()
        if not ok:
            break
        if region:
            x, y, w, h = region
            frame = frame[y:y + h, x:x + w]
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY).astype(np.float32)
        if previous is not None:
            changed.append(float(np.abs(gray - previous).mean()) > 0.25)
        previous = gray
    counts = [sum(changed[i:i + per_second]) for i in range(0, len(changed) - per_second + 1, per_second)]
    return np.array(counts) if counts else np.array([0])


def faces_of(face_engine, image):
    h, w = image.shape[:2]
    face_engine.detector.setInputSize((w, h))
    _, found = face_engine.detector.detect(image)
    return [] if found is None else list(found)


def describe(face_engine, image, row):
    h, w = image.shape[:2]
    x, y, fw, fh = (float(v) for v in row[:4])
    aligned, detail, contrast = face_engine.aligned_quality(image, row)
    vector = face_engine.encoder.feature(aligned).flatten()
    return {"width": min(fw, fh), "detail": detail, "contrast": contrast,
            "clipped": x < -2 or y < -2 or x + fw > w + 2 or y + fh > h + 2,
            "vector": vector / np.linalg.norm(vector)}


def sample_frames(path, region, factor, start, end, step):
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise SystemExit(f"Không mở được video {path}")
    duration = cap.get(cv2.CAP_PROP_FRAME_COUNT) / (cap.get(cv2.CAP_PROP_FPS) or 30)
    end = min(end if end else duration, duration)
    frames = []
    t = start
    while t < end:
        frame = read_frame(cap, t, region, factor)
        if frame is not None:
            frames.append(frame)
        t += step
    return cap, frames, (start, end)


def pct(values, ps=(10, 50, 90)):
    return [round(float(v), 2) for v in np.percentile(values, ps)] if len(values) else []


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video", type=Path)
    ap.add_argument("--vung", help="x,y,w,h vùng ảnh camera trong video (mặc định: toàn khung)")
    ap.add_argument("--he-so", type=float, default=1.0, help="phóng/thu về cỡ ảnh gốc của camera, ví dụ 1.667")
    ap.add_argument("--bat-dau", type=float, default=0.0)
    ap.add_argument("--ket-thuc", type=float, default=0.0)
    ap.add_argument("--buoc", type=float, default=0.5, help="giây giữa hai khung lấy mẫu")
    ap.add_argument("--ti-le", default="1,0.7,0.5,0.35,0.25,0.2,0.15", help="các tỉ lệ thu nhỏ để mô phỏng xa dần")
    ap.add_argument("--khoang-cach-goc", type=float, default=0.4, help="mét, khoảng cách ước tính khi chưa thu nhỏ")
    ap.add_argument("--nguoi-khac", type=Path, help="video của người khác để đo điểm giống nhau giữa hai người")
    ap.add_argument("--vung-khac", help="x,y,w,h vùng ảnh của video người khác")
    ap.add_argument("--ra", type=Path, help="ghi kết quả JSON")
    args = ap.parse_args()
    def region_of(value):
        if not value:
            return None
        try:
            region = tuple(map(int, value.split(",")))
        except ValueError:
            ap.error("Vùng cắt cần bốn số nguyên x,y,w,h.")
        if len(region) != 4 or min(region[:2]) < 0 or min(region[2:]) <= 0:
            ap.error("Vùng cắt cần x,y không âm và kích thước dương.")
        return region

    if args.nguoi_khac and args.nguoi_khac.resolve() == args.video.resolve():
        ap.error("Dùng video của một người khác, ở tệp khác, để so sánh người lạ.")
    region = region_of(args.vung)
    try:
        scales = [float(v) for v in args.ti_le.split(",")]
    except ValueError:
        ap.error("Tỉ lệ thu nhỏ không hợp lệ.")
    if any(not math.isfinite(v) or v <= 0 for v in (args.buoc, args.he_so, args.khoang_cach_goc, *scales)):
        ap.error("Bước thời gian, hệ số và các tỉ lệ phải dương.")
    if not math.isfinite(args.bat_dau) or not math.isfinite(args.ket_thuc) or args.bat_dau < 0 or (args.ket_thuc and args.ket_thuc <= args.bat_dau):
        ap.error("Kiểm tra lại giây bắt đầu và kết thúc.")

    cap, frames, (start, end) = sample_frames(args.video, region, args.he_so, args.bat_dau, args.ket_thuc, args.buoc)
    if not frames:
        ap.error("Đoạn đã chọn không có khung hình đọc được.")
    report = {"video": args.video.name, "khung_mau": len(frames), "doan_giay": [start, end]}

    counts = effective_fps(cap, region, start, end)
    report["fps_moi_giay"] = {"p10_trungvi_p90_max": [*pct(counts), int(counts.max())]}
    print(f"fps hiệu dụng (khung mới/giây): p10={pct(counts)[0]}, trung vị={pct(counts)[1]}, p90={pct(counts)[2]}, "
          f"max={int(counts.max())} (cận dưới nếu là bản ghi màn hình nén thấp)")

    cap.release()
    detector, engine = Detector(0.45), Faces()
    people, rows = 0, []
    for frame in frames:
        data = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 80])[1].tobytes()
        people += any(d["label"] == "person" for d in detector.detect(data)["detections"])
        found = faces_of(engine, frame)
        rows.append(describe(engine, frame, max(found, key=lambda r: r[2] * r[3])) if found else None)
    seen = [r for r in rows if r]
    gate = [r for r in seen if not r["clipped"] and r["width"] >= MIN_FACE and r["detail"] >= MIN_DETAIL and r["contrast"] >= 16]
    n = len(frames)
    report.update(thay_nguoi=people, thay_mat=len(seen), qua_cong_chat_luong=len(gate),
                  mat_rong_px=pct([r["width"] for r in seen]), aligned_detail=pct([r["detail"] for r in seen]))
    print(f"YOLOX thấy người: {people}/{n}; YuNet thấy mặt: {len(seen)}/{n}; qua cổng chất lượng "
          f"(MIN_FACE={MIN_FACE}, MIN_DETAIL={MIN_DETAIL}): {len(gate)}/{n}")
    if seen:
        print(f"mặt rộng px p10/trung vị/p90 = {pct([r['width'] for r in seen])}; "
              f"aligned_detail = {pct([r['detail'] for r in seen])}")

    usable = [i for i, r in enumerate(rows) if r and not r["clipped"]]
    if len(usable) < 6:
        print("Không đủ khung có mặt đủ khung hình để dựng đường cong khoảng cách (cần >=6).")
    else:
        ref_ids, test_ids = usable[0::2], usable[1::2]
        ref = np.mean([rows[i]["vector"] for i in ref_ids], axis=0)
        ref /= np.linalg.norm(ref)
        impostor = []
        if args.nguoi_khac:
            vung2 = region_of(args.vung_khac) if args.vung_khac else region
            other_cap, other_frames, _ = sample_frames(args.nguoi_khac, vung2, args.he_so, 0.0, 0.0, args.buoc)
            other_cap.release()
            impostor = other_frames

        print(f"\nTham chiếu {len(ref_ids)} khung, kiểm tra {len(test_ids)} khung (cùng người, cùng buổi quay: số liệu lạc quan).")
        print("tỉ lệ | mặt px | ~khoảng cách | thấy mặt | qua cổng | sim trung vị | sim p10 | sim>=KNOWN" +
              (" | người khác: max / >=KNOWN" if impostor else ""))
        curve = []
        for s in scales:
            def at(frame):
                scaled = frame if s == 1 else cv2.resize(frame, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
                found = faces_of(engine, scaled)
                return describe(engine, scaled, max(found, key=lambda r: r[2] * r[3])) if found else None
            got = [at(frames[i]) for i in test_ids]
            got = [g for g in got if g]
            sims = [float(g["vector"] @ ref) for g in got]
            passed = sum(g["width"] >= MIN_FACE and g["detail"] >= MIN_DETAIL and g["contrast"] >= 16 for g in got)
            line = {"ti_le": s, "mat_px": round(float(np.median([g["width"] for g in got])), 0) if got else None,
                    "khoang_cach_m": round(args.khoang_cach_goc / s, 2), "thay_mat": f"{len(got)}/{len(test_ids)}",
                    "qua_cong": f"{passed}/{len(test_ids)}",
                    "sim_trungvi": round(float(np.median(sims)), 2) if sims else None,
                    "sim_p10": round(float(np.percentile(sims, 10)), 2) if sims else None,
                    "sim_tren_nguong": round(float(np.mean(np.array(sims) >= KNOWN)), 2) if sims else None}
            extra = ""
            if impostor:
                others = [g for g in (at(f) for f in impostor) if g]
                osims = [float(g["vector"] @ ref) for g in others]
                line["nguoi_khac_max"] = round(max(osims), 2) if osims else None
                line["nguoi_khac_tren_nguong"] = round(float(np.mean(np.array(osims) >= KNOWN)), 3) if osims else None
                extra = f" | {line['nguoi_khac_max']} / {line['nguoi_khac_tren_nguong']}"
            curve.append(line)
            print(f"{s:5.2f} | {line['mat_px']} | {line['khoang_cach_m']:>5} m | {line['thay_mat']} | {line['qua_cong']} | "
                  f"{line['sim_trungvi']} | {line['sim_p10']} | {line['sim_tren_nguong']}{extra}")
        report["duong_cong"] = curve
        print("\nĐọc kết quả: nếu 'qua cổng' thấp trong khi 'sim' vẫn cao thì cổng chất lượng là điểm nghẽn, nhưng KHÔNG nới "
              "MIN_FACE/MIN_DETAIL trước khi có cột 'người khác' (cần >=5 người lạ) cho thấy nhận nhầm vẫn thấp.")
    if args.ra:
        args.ra.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"Đã ghi {args.ra}")


if __name__ == "__main__":
    main()
