"""Compare P2 reports to manually labeled OV3660 events."""
import argparse
import csv
import json
from pathlib import Path

LABELS = {"person": "Người", "dog": "Chó", "cat": "Mèo"}
FIELDS = ["camera_id", "event_id", "thuc_te"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path(__file__).parent / "captures")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--tao-mau", type=Path, metavar="CSV", help="Create a new blank labeling sheet")
    action.add_argument("--nhan", type=Path, metavar="CSV", help="Score events with a filled-in label")
    args = parser.parse_args()
    reports = {(p.parent.parent.name, p.parent.name): p for p in sorted(args.output.glob("*/*/analysis.json"))}
    if not reports:
        parser.error(f"No P2 reports in {args.output}")
    if args.tao_mau:
        with args.tao_mau.open("x", encoding="utf-8-sig", newline="") as out:
            writer = csv.writer(out)
            writer.writerow(FIELDS)
            writer.writerows((*key, "") for key in reports)
        print(f"Đã tạo {args.tao_mau} ({len(reports)} sự kiện). Điền cột thuc_te.")
        return

    counts = {label: [0, 0, 0] for label in LABELS}   # true positives, false positives, misses
    seen = set()
    correct = uncertain = pet_events = pet_as_person = 0
    with args.nhan.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        if reader.fieldnames != FIELDS:
            parser.error("CSV cần ba cột camera_id,event_id,thuc_te (dấu phẩy).")
        for row in reader:
            if None in row:
                parser.error(f"Dòng {reader.line_num} dư cột. Dùng dấu + để ghép nhiều nhãn.")
            value = (row["thuc_te"] or "").strip().lower()
            if not value:
                continue
            key = (row["camera_id"].strip(), row["event_id"].strip())
            if key in seen or key not in reports:
                parser.error(f"Dòng {reader.line_num} có mã sự kiện trùng hoặc thiếu báo cáo: {key}")
            truth = set() if value == "none" else {label.strip() for label in value.split("+")}
            if not truth <= LABELS.keys():
                parser.error(f"Nhãn sai ở dòng {reader.line_num}: {value}")
            seen.add(key)
            report = json.loads(reports[key].read_text(encoding="utf-8"))
            predicted = set(report["confirmed_labels"])
            for label, tally in counts.items():
                tally[0] += int(label in predicted and label in truth)
                tally[1] += int(label in predicted and label not in truth)
                tally[2] += int(label not in predicted and label in truth)
            actual = "person" if "person" in truth else ("pet_only" if truth else "no_target")
            correct += int(report["decision"] == actual)
            uncertain += int(report["decision"] == "uncertain")
            if actual == "pet_only":
                pet_events += 1
                pet_as_person += int(report["decision"] == "person")
    if not seen:
        parser.error("Điền thuc_te cho ít nhất một sự kiện.")
    print(f"Kết luận đúng: {correct}/{len(seen)} sự kiện đã gán nhãn. Chưa đủ bằng chứng: {uncertain}.")
    print(f"Đợt chỉ có chó/mèo bị kết luận có người: {pet_as_person}/{pet_events}.")
    for label, (tp, fp, fn) in counts.items():
        print(f"{LABELS[label]}: xác nhận đúng {tp}, xác nhận nhầm {fp}, bỏ sót {fn}.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError) as exc:
        raise SystemExit(str(exc))
