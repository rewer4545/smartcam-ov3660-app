"""A local, offline review page for one camera event."""
from html import escape

NAMES = {"person": "Người", "cat": "Mèo", "dog": "Chó"}
DECISIONS = {"person": "Có người", "pet_only": "Chỉ thấy thú nuôi",
             "no_target": "Không phát hiện người, chó hoặc mèo", "uncertain": "Chưa đủ bằng chứng"}
COLORS = {"person": "#ffc163", "cat": "#73e8aa", "dog": "#87c4ff"}


IDENTITIES = {"known":"người quen", "unknown":"người lạ", "uncertain":"chưa đủ rõ"}
REASONS = {"unknown_person":"người lạ", "restricted_zone":"người trong vùng cấm"}


def frame_card(frame, zone=None):
    caption = f"Ảnh {frame['index']:02d}"
    if frame["status"] != "ok":
        return f'<figure><figcaption>{caption} · Không đọc được JPEG</figcaption></figure>'
    width, height = frame["width"], frame["height"]
    boxes = []
    if zone:
        l,t,r,b = zone
        boxes.append(f'<rect x="{l*width}" y="{t*height}" width="{(r-l)*width}" height="{(b-t)*height}" '
                     'fill="#d8564b" fill-opacity=".12" stroke="#ec7c71" stroke-dasharray="6 4"/>')
    for det in frame["detections"]:
        x1, y1, x2, y2 = det["box_xyxy"]
        label = det["label"]
        color = COLORS[label]
        title = f"{NAMES[label]} {det['confidence']:.0%}"
        if det.get("view") == "compact_face":
            title += " (đối chiếu mặt)"
        if "track" in det:
            title += f" #{det['track']}"
            face = det.get("face", {})
            if "face_box" in face:
                l,t,r,b = face["face_box"]
                boxes.append(f'<rect x="{l}" y="{t}" width="{r-l}" height="{b-t}" fill="none" '
                             'stroke="#fff" stroke-width="1.2" stroke-dasharray="4 3"/>')
        boxes.append(f'<g><title>{title}</title><rect x="{x1}" y="{y1}" width="{x2 - x1}" '
                     f'height="{y2 - y1}" stroke="{color}" fill="none" stroke-width="2.5" '
                     f'vector-effect="non-scaling-stroke"/><text x="{x1 + 2}" y="{max(16, y1 - 3)}" '
                     f'fill="{color}" font-size="{max(12, round(width / 35))}">{title}</text></g>')
    found = ", ".join(NAMES[key] for key in NAMES if any(d["label"] == key for d in frame["detections"]))
    return (f'<figure><div class="photo"><img src="{escape(frame["file"], quote=True)}" alt="{caption}">'
            f'<svg aria-hidden="true" viewBox="0 0 {width} {height}">{"".join(boxes)}</svg></div>'
            f'<figcaption>{caption} · {found or "Không có phát hiện"}</figcaption></figure>')


def render(result):
    title = DECISIONS[result["decision"]]
    event = escape(result["event_id"])
    camera = escape(result["camera_id"])
    stats = " · ".join(f"{NAMES[label]} {n} ảnh" for label, n in result["frame_hits"].items())
    count = result["settings"]["expected_frames"]
    notes = []
    for key, text in (("missing_indices", "Thiếu ảnh"), ("unreadable_indices", "Lỗi đọc ảnh")):
        if result[key]:
            notes.append(text + " " + ", ".join(f"{i:02d}" for i in result[key]))
    review = result.get("watch", {})
    security = ""
    if review:
        message = ("Dấu hiệu trong ảnh · " + ", ".join(REASONS[r] for r in review["reasons"])
                   if review["alarm"] else "Chưa có dấu hiệu mặt lạ hoặc vùng cấm trong loạt ảnh này")
        details = []
        for t in review["tracks"]:
            display = IDENTITIES[t["identity"]]
            if t.get("name"):
                display += " · " + escape(t["name"])
            details.append(f"#{t['id']} {display}")
        security = f'<p><strong>{message}</strong></p><p>{" / ".join(details)}</p>'
    cards = "".join(frame_card(frame,review.get("zone")) for frame in result["frames"])
    return f"""<!doctype html>
<html lang="vi"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title} · {event}</title>
<style>
*{{box-sizing:border-box}}body{{margin:0;background:#101916;color:#f0f5f1;font:16px/1.55 system-ui,sans-serif}}
main{{max-width:1100px;margin:auto;padding:clamp(16px,4vw,44px)}}h1{{font-size:clamp(24px,5vw,38px);margin:4px 0}}
p{{margin:0 0 8px}}.id,figcaption{{color:#c0cfc7}}.id{{overflow-wrap:anywhere}}.warn{{color:#ffcb8d}}
section{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(280px,100%),1fr));gap:16px;margin-top:20px}}
figure{{margin:0;background:#1c2924;padding:8px;border-radius:8px;align-self:start}}.photo{{position:relative}}
img,svg{{width:100%;display:block}}svg{{height:100%;position:absolute;inset:0}}
svg text{{font-family:system-ui,sans-serif;paint-order:stroke;stroke:#101916;stroke-width:2.5px;font-weight:bold}}
figcaption{{padding:6px 2px 0}}</style><main>
<p class="id">{camera} / {event}</p><h1>{title}</h1>
{security}<p>Chế độ canh gác, lần chụp lại và trạng thái còi được cập nhật trên bảng điều khiển.</p><p>{stats}</p><p>{result['valid_frames']} ảnh đọc được · Dự kiến {count} ảnh · Xác nhận từ {result['settings']['min_hits']} ảnh</p>
<p class="warn">{' · '.join(notes)}</p><section>{cards}</section></main></html>"""
