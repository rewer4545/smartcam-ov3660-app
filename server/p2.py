"""Analyze each burst on disk, independently from HTTP uploads."""
import hashlib
import json
import os
import re
import tempfile
import threading
import time
from collections import OrderedDict, deque
from copy import deepcopy
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from report import render

FRAME_NAME = re.compile(r"(?:0[1-9]|[1-9][0-9])\.jpg")
LABELS = ("person", "dog", "cat")
REPORT_VERSION = 1
QUIET_SECONDS = 3.0


def event_directories(root):
    for camera in sorted(root.iterdir()):
        if camera.is_dir():
            yield from sorted(event for event in camera.iterdir() if event.is_dir())


def decide(frames, expected, min_hits):
    hits = dict.fromkeys(LABELS, 0)
    present = {frame["index"] for frame in frames}
    missing = sorted(set(range(1, expected + 1)) - present)
    unreadable = []
    for frame in frames:
        if frame["status"] != "ok":
            unreadable.append(frame["index"])
            continue
        for label in {d["label"] for d in frame["detections"]}:
            hits[label] += 1
    confirmed = [label for label, count in hits.items() if count >= min_hits]
    complete = not missing and not unreadable
    if "person" in confirmed:
        decision = "person"
    elif not complete or hits["person"]:
        decision = "uncertain"
    elif confirmed:
        decision = "pet_only"
    elif any(hits.values()):
        decision = "uncertain"
    else:
        decision = "no_target"
    return {"decision": decision, "confirmed_labels": confirmed, "frame_hits": hits,
            "complete": complete, "valid_frames": len(frames) - len(unreadable),
            "missing_indices": missing, "unreadable_indices": unreadable}


def atomic_text(path, text):
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", dir=path.parent,
                                         prefix=".p2-", suffix=".tmp", delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(text)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


class Analyzer:
    def __init__(self, detector, expected, min_hits, confidence, watch=None, effects=False):
        self.detector = detector
        self.cache = OrderedDict()
        self.watch = watch
        self.effects = effects
        self.settings = {"model": detector.name, "model_sha256": detector.sha256,
                         "confidence": confidence, "expected_frames": expected, "min_hits": min_hits}

        if hasattr(detector,"detect_compact"):
            self.settings["secondary_scale"]=.65
            self.settings["secondary_requires_primary"]=True

    def predict(self, path, data, digest, compact=False):
        key = (path,digest,compact)
        if key not in self.cache:
            started = time.perf_counter()
            prediction = self.detector.detect_compact(data) if compact else self.detector.detect(data)
            self.cache[key] = prediction,round((time.perf_counter()-started)*1000,1)
            if len(self.cache)>128:
                self.cache.popitem(last=False)
        self.cache.move_to_end(key)
        return deepcopy(self.cache[key])

    def analyze(self, directory):
        if not directory.is_dir():
            return None
        images = [(p, p.read_bytes()) for p in sorted(directory.iterdir())
                  if FRAME_NAME.fullmatch(p.name) and p.is_file()]
        if not images:
            return None
        hashes = {p.name: hashlib.sha256(data).hexdigest() for p, data in images}
        report_path = directory / "analysis.json"
        preview_path = directory / "ket_qua.html"
        try:
            old = json.loads(report_path.read_text(encoding="utf-8"))
        except (FileNotFoundError, UnicodeError, ValueError):
            old = {}
        stamp = {"version": REPORT_VERSION, "camera_id": directory.parent.name, "event_id": directory.name,
                 "settings": self.settings, "inputs_sha256": hashes}
        if self.watch:
            config, gallery = self.watch.snapshot(directory.parent.name)
            stamp["watch_config"] = config
        if isinstance(old, dict) and all(old.get(k) == v for k, v in stamp.items()) and preview_path.is_file() and bool(old.get("watch_config")) == bool(self.watch):
            if hashlib.sha256(preview_path.read_bytes()).hexdigest() == old.get("preview_sha256"):
                if self.watch:
                    self.watch.store.publish(old, self.effects)
                return None
        frames = []
        for path, data in images:
            prediction, elapsed = self.predict(path,data,hashes[path.name])
            frame = {"index": int(path.stem), "file": path.name}
            if prediction is None:
                frame["status"] = "unreadable"
            else:
                frame.update(status="ok", **prediction)
            frame["processing_ms"] = elapsed
            frames.append(frame)
        result = dict(stamp, frames=frames, processed_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
        counts=decide(frames,self.settings["expected_frames"],self.settings["min_hits"])
        primary_labels={label for label,hits in counts["frame_hits"].items() if hits}
        if counts["complete"] and counts["decision"]=="uncertain" and primary_labels and "secondary_scale" in self.settings:
            for frame,(path,data) in zip(frames,images):
                prediction,ms=self.predict(path,data,hashes[path.name],compact=True)
                frame["secondary_ms"]=ms
                present={d["label"] for d in frame["detections"]}
                if prediction:
                    frame["detections"].extend(dict(d,view="compact") for d in prediction["detections"] if d["label"] in primary_labels - present)
            counts=decide(frames,self.settings["expected_frames"],self.settings["min_hits"])
        if self.watch:
            image_data = {p.name: data for p, data in images}
            observations = {}
            if counts["complete"] and counts["decision"] != "person" and "secondary_scale" in self.settings:
                def compact(name):
                    return self.predict(directory / name, image_data[name], hashes[name], compact=True)
                self.watch.confirm_close_people(frames, image_data, hashes, self.settings["min_hits"],
                                                compact, observations)
                counts = decide(frames, self.settings["expected_frames"], self.settings["min_hits"])
            result["watch"] = self.watch.assess(frames, image_data, config, gallery,
                                                self.settings["min_hits"], observations)
        result.update(counts)
        # Publish the JSON marker last. A restart repairs an interrupted update.
        page = render(result)
        result["preview_sha256"] = hashlib.sha256(page.encode("utf-8")).hexdigest()
        atomic_text(preview_path, page)
        atomic_text(report_path, json.dumps(result, ensure_ascii=False, indent=2) + "\n")
        if self.watch:
            self.watch.store.publish(result, self.effects)
        print(f"P2 {directory.parent.name}/{directory.name}: {result['decision']} "
              f"{result['frame_hits']} -> {preview_path}", flush=True)
        return result


class EventWorker:
    def __init__(self, analyzer, existing_events):
        self.analyzer = analyzer
        self.backlog = deque(existing_events)
        self.pending = {}
        self.frames = OrderedDict()
        self.condition = threading.Condition()
        self.stopping = False
        self.thread = threading.Thread(target=self.run, name="p2-detector")

    def frame_arrived(self, path):
        expected = self.analyzer.settings["expected_frames"]
        with self.condition:
            if self.stopping:
                return
            complete = all((path.parent/f"{i:02d}.jpg").is_file() for i in range(1,expected+1))
            self.pending[path.parent] = time.monotonic() + (0 if complete else QUIET_SECONDS)
            if not complete and len(self.frames)<128:
                self.frames[path] = None
            self.condition.notify()

    def submit(self, event_dir, delay=QUIET_SECONDS):
        with self.condition:
            if not self.stopping:
                self.pending[event_dir] = time.monotonic() + delay
                self.condition.notify()

    def next_event(self):
        with self.condition:
            while not self.stopping:
                remaining = None
                if self.pending:
                    path = min(self.pending, key=self.pending.get)
                    remaining = self.pending[path] - time.monotonic()
                    if remaining <= 0:
                        del self.pending[path]
                        return path
                # New ready events take precedence over a large archive.
                if self.frames:
                    return self.frames.popitem(last=False)[0]
                if self.backlog:
                    return self.backlog.popleft()
                self.condition.wait(remaining)
        return None

    def run(self):
        while (path := self.next_event()) is not None:
            try:
                if FRAME_NAME.fullmatch(path.name) and path.is_file():
                    data = path.read_bytes()
                    self.analyzer.predict(path,data,hashlib.sha256(data).hexdigest())
                else:
                    self.analyzer.analyze(path)
            except Exception as exc:
                print(f"P2 failed for {path}: {exc}. Will retry.", flush=True)
                if path.is_dir():
                    self.submit(path, delay=10)

    def stop(self):
        with self.condition:
            self.stopping = True
            self.condition.notify()
        self.thread.join()


@contextmanager
def exclusive_analyzer(root):
    # Advisory OS lock. A crashed process releases it automatically.
    with (root / ".p2.lock").open("a+b") as handle:
        try:
            if os.name == "nt":
                import msvcrt
                if handle.tell() == 0:
                    handle.write(b"0")
                    handle.flush()
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise RuntimeError(f"Cannot lock {root}. Check for another running P2 process.") from exc
        yield
