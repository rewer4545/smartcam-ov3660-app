"""Per-person identity and restricted-zone evidence within one burst."""
from collections import Counter

from faces import Faces, SFACE, YUNET, compare, decode, read_gallery

def validate_zone(value):
    if value is None:
        return None
    if (not isinstance(value, list) or len(value) != 4
            or not all(type(x) in (int,float) and 0 <= x <= 1 for x in value)):
        raise ValueError("Vùng cấm cần 4 tọa độ trong khoảng 0–1.")
    x1, y1, x2, y2 = value
    if x2-x1 < .01 or y2-y1 < .01:
        raise ValueError("Vùng cấm quá nhỏ.")
    return list(map(float, value))


def overlap(a, b):
    w = max(0, min(a[2],b[2])-max(a[0],b[0]))
    h = max(0, min(a[3],b[3])-max(a[1],b[1]))
    shared = w*h
    total = (a[2]-a[0])*(a[3]-a[1])+(b[2]-b[0])*(b[3]-b[1])-shared
    return shared/max(total, 1e-8)


def links(boxes, tracks, index):
    # Reject ambiguous crossings; never carry a known identity across a tie.
    proposals = []
    for i, box in enumerate(boxes):
        for j, track in enumerate(tracks):
            if index - track["last"] <= 3:
                score = overlap(box, track["box"])
                if score >= .20:
                    proposals.append((score, i, j))
    assigned = {}
    for score, i, j in sorted(proposals, reverse=True):
        ambiguous = any((ii == i or jj == j) and (ii,jj) != (i,j) and other >= score-.08
                        for other, ii, jj in proposals)
        if not ambiguous and i not in assigned and j not in assigned.values():
            assigned[i] = j
    return assigned


def face_in_person(face, person):
    a, b, c, d = face
    left, top, right, bottom = person
    x, y = (a + c) / 2, (b + d) / 2
    return (left <= x <= right and top <= y <= top + .72 * (bottom - top)
            and a >= left - .08 * (right - left) and c <= right + .08 * (right - left))


def face_votes(faces, persons, gallery):
    owners = [[] for _ in persons]
    for face in faces:
        candidates = [i for i, box in enumerate(persons) if face_in_person(face["box"], box)]
        if len(candidates) == 1:
            owners[candidates[0]].append(face)
    result = []
    for group in owners:
        if len(group) != 1:
            result.append(({"vote":"uncertain","reason":"no_unique_face"}, None))
        else:
            face = group[0]
            v = face.get("vector")
            info = compare(v, gallery) if v is not None else {"vote":"uncertain","reason":face["reason"]}
            result.append((dict(info, face_box=face["box"], **{k:face[k] for k in ("width_px","height_px","raw_detail","aligned_detail") if k in face}), v))
    return result


def identity(track, minimum):
    known = Counter(name for _, name in track["known"])
    unknown = [vector for _, vector in track["unknown"]]
    # A low match score needs corroboration from the same stranger across frames.
    stranger_confirmed = any(
        sum(float(vector @ other) >= .40 for other in unknown) >= minimum
        for vector in unknown
    )
    if len(known) == 1 and not stranger_confirmed:
        name, hits = known.most_common(1)[0]
        if hits >= minimum:
            return "known", name
    if not known and stranger_confirmed:
        return "unknown", None
    return "uncertain", None


class Watch:
    def __init__(self, state_root, store):
        self.faces = Faces()
        self.root = state_root
        self.store = store

    def snapshot(self, camera):
        gallery, digest = read_gallery(self.root)
        config = {"algorithm": 6, "yunet": YUNET[1], "sface": SFACE[1], "gallery": digest,
                  "zone": self.store.zone(camera)}
        return config, gallery

    def confirm_close_people(self, frames, images, hashes, minimum, compact, observations):
        """Recover a missed body only where two models agree on distinct camera images."""
        candidates = []
        minimum = max(2, minimum)
        for frame in frames:
            name = frame["file"]
            found = self.faces.observe(decode(images[name]))
            observations[name] = found
            if len(found) != 1:
                continue
            face = found[0]
            # Both reasons passed size, landmarks and pose. Blur may still preclude identity.
            if face["reason"] in ("clear", "blur_or_low_contrast"):
                candidates.append((frame, face["box"]))
        if len({hashes[f["file"]] for f, _ in candidates}) < minimum:
            return
        evidence = []
        for frame, face_box in candidates:
            pred, elapsed = compact(frame["file"])
            frame["secondary_ms"] = elapsed
            matching = [d for d in (pred or {}).get("detections", [])
                        if d["label"] == "person" and face_in_person(face_box, d["box_xyxy"])]
            if len(matching) == 1:
                evidence.append((frame, face_box, matching[0], hashes[frame["file"]]))
        for frame, face_box, body, _ in evidence:
            if any(d["label"] == "person" for d in frame["detections"]):
                continue
            distinct = {digest for _, other_face, other_body, digest in evidence
                        if overlap(face_box, other_face) >= .35
                        and overlap(body["box_xyxy"], other_body["box_xyxy"]) >= .35}
            if len(distinct) >= minimum:
                frame["detections"].append(dict(body, view="compact_face"))

    def assess(self, frames, images, config, gallery, minimum, observations=None):
        tracks = []
        zone = config["zone"]
        for frame in frames:
            if frame["status"] != "ok":
                continue
            people = [d for d in frame["detections"] if d["label"] == "person"]
            if not people:
                continue
            idx = frame["index"]
            width, height = frame["width"], frame["height"]
            boxes = [p["box_xyxy"] for p in people]
            normal = [[x1/width,y1/height,x2/width,y2/height] for x1,y1,x2,y2 in boxes]
            matches = links(normal, tracks, idx)
            name = frame["file"]
            if observations is not None and name in observations:
                faces = observations[name]
            else:
                faces = self.faces.observe(decode(images[name]))
                if observations is not None:
                    observations[name] = faces
            votes = face_votes(faces, boxes, gallery)
            for i, det in enumerate(people):
                if i in matches:
                    track = tracks[matches[i]]
                else:
                    track = {"id":len(tracks)+1, "seen":[], "inside":[], "known":[], "unknown":[]}
                    tracks.append(track)
                box = normal[i]
                track.update(last=idx, box=box)
                track["seen"].append(idx)
                x,y = (box[0]+box[2])/2, box[3]
                inside = bool(zone and zone[0] <= x <= zone[2] and zone[1] <= y <= zone[3])
                if inside:
                    track["inside"].append(idx)
                obs, vector = votes[i]
                if obs["vote"] == "known":
                    track["known"].append((idx,obs["name"]))
                elif obs["vote"] == "unknown":
                    track["unknown"].append((idx,vector))
                det.update(track=track["id"], in_zone=inside, face=obs)
        summary, reasons = [], []
        candidates = []
        for track in tracks:
            state, name = identity(track, minimum)
            area = len(track["inside"]) >= minimum
            if area:
                reasons.append("restricted_zone")
                candidates.extend(track["inside"])
            if state == "unknown":
                reasons.append("unknown_person")
                candidates.extend(i for i,_ in track["unknown"])
            summary.append({"id":track["id"], "frames":track["seen"], "identity":state,
                            "name":name, "inside_frames":track["inside"], "zone_confirmed":area})
        return {"tracks":summary, "alarm":bool(reasons), "reasons":sorted(set(reasons)),
                "evidence_index":min(candidates, default=None), "zone":zone}
