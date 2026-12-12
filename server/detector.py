"""CPU inference for the bundled OpenCV Zoo YOLOX-S COCO model."""
import hashlib
import os
import threading
from pathlib import Path

import cv2
import numpy as np

MODEL = Path(__file__).resolve().parents[1] / "models" / "object_detection_yolox_2022nov.onnx"
MODEL_SHA256 = "c5c2d13e59ae883e6af3b45daea64af4833a4951c92d116ec270d9ddbe998063"
LABELS = {0: "person", 15: "cat", 16: "dog"}
SIZE = 640
NMS_IOU = 0.45
PET_OVERLAP_IOU = 0.65
PET_CONF_MARGIN = 0.15
MAX_PET_SUPPRESS_AREA = 0.20


def _iou(a, b):
    w = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    h = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = w * h
    if not inter:
        return 0.0
    union = (max(0, a[2] - a[0]) * max(0, a[3] - a[1])
             + max(0, b[2] - b[0]) * max(0, b[3] - b[1]) - inter)
    return inter / max(union, 1e-8)


def suppress_pet_person_overlap(detections, width, height):
    """Drop weak duplicate 'person' anchors overlapping a stronger small/medium pet box."""
    if width <= 0 or height <= 0 or len(detections) < 2:
        return detections
    area = width * height
    pets = [
        d for d in detections
        if d.get("label") in ("cat", "dog") and "box_xyxy" in d
        and (max(0, d["box_xyxy"][2] - d["box_xyxy"][0])
             * max(0, d["box_xyxy"][3] - d["box_xyxy"][1]) / area) <= MAX_PET_SUPPRESS_AREA
    ]
    if not pets:
        return detections
    filtered = []
    for d in detections:
        if d.get("label") == "person" and "box_xyxy" in d:
            if any(
                _iou(d["box_xyxy"], p["box_xyxy"]) >= PET_OVERLAP_IOU
                and p["confidence"] >= d["confidence"] + PET_CONF_MARGIN
                for p in pets
            ):
                continue
        filtered.append(d)
    return filtered


class Detector:
    name = "YOLOX-S (OpenCV Zoo 2022nov)"
    sha256 = MODEL_SHA256

    def __init__(self, confidence):
        self.confidence = confidence
        weights = MODEL.read_bytes()
        if hashlib.sha256(weights).hexdigest() != MODEL_SHA256:
            raise ValueError(f"Model checksum mismatch: {MODEL}")
        cv2.setNumThreads(os.cpu_count() or 4)
        self.net = cv2.dnn.readNetFromONNX(np.frombuffer(weights, dtype=np.uint8))
        self.net.setPreferableBackend(cv2.dnn.DNN_BACKEND_OPENCV)
        self.net.setPreferableTarget(cv2.dnn.DNN_TARGET_CPU)
        grids, strides = [], []
        for stride in (8, 16, 32):
            side = SIZE // stride
            y, x = np.mgrid[:side, :side]
            grids.append(np.stack((x, y), axis=-1).reshape(-1, 2))
            strides.append(np.full((side * side, 1), stride))
        self.grid = np.concatenate(grids).astype(np.float32)
        self.stride = np.concatenate(strides).astype(np.float32)
        self._local = threading.local()
        self._lock = threading.Lock()

    def detect_compact(self,data):
        return self.detect(data,compact=True)

    def try_detect(self, data):
        """Non-blocking detect for live stream overlay; yields immediately if an alarm burst is running."""
        if not self._lock.acquire(blocking=False):
            return None
        try:
            return self._detect_unlocked(data, compact=False)
        finally:
            self._lock.release()

    def detect(self, data, *, compact=False):
        """Return dimensions and boxes in original image pixels, or None for bad JPEG."""
        with self._lock:
            return self._detect_unlocked(data, compact=compact)

    def _detect_unlocked(self, data, *, compact=False):
        if not data:
            return None
        try:
            image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
        except cv2.error:
            return None
        if image is None:
            return None
        height, width = image.shape[:2]
        scale = SIZE / max(height, width)
        w = max(1, min(SIZE, round(width * scale)))
        h = max(1, min(SIZE, round(height * scale)))
        left=top=0
        if compact:
            reduced_w,reduced_h=max(1,round(w*.65)),max(1,round(h*.65))
            left,top=(w-reduced_w)//2,(h-reduced_h)//2
            w,h=reduced_w,reduced_h
        resized = cv2.resize(image, (w, h), interpolation=cv2.INTER_LINEAR)
        canvas = getattr(self._local, "canvas", None)
        if canvas is None:
            canvas = np.full((SIZE, SIZE, 3), 114, dtype=np.uint8)
            self._local.canvas = canvas
        else:
            canvas.fill(114)
        canvas[top:top+h,left:left+w] = resized
        # Zoo's exported model expects RGB in the 0..255 range and top-left padding.
        self.net.setInput(cv2.dnn.blobFromImage(canvas, swapRB=True))
        head = self.net.forward()[0]
        if head.shape != (len(self.grid), 85):
            raise ValueError(f"Unexpected YOLOX output shape: {head.shape}")
        class_ids = head[:, 5:].argmax(axis=1)
        scores = head[:, 4] * head[np.arange(len(head)), 5 + class_ids]
        use = (scores >= self.confidence) & np.isin(class_ids, list(LABELS))
        detections = []
        if use.any():
            centers = (head[use, :2] + self.grid[use]) * self.stride[use]
            sizes = np.exp(head[use, 2:4]) * self.stride[use]
            top_left = centers - sizes / 2
            boxes = np.column_stack((top_left, sizes))
            classes, scores = class_ids[use], scores[use]
            # NMS is per class so a dog overlapping a person can survive.
            keep = cv2.dnn.NMSBoxesBatched(boxes.tolist(), scores.tolist(), classes.tolist(),
                                           0.0, NMS_IOU)
            for k in np.asarray(keep, dtype=int).reshape(-1):
                x, y, bw, bh = boxes[k]
                xyxy = np.array([x, y, x + bw, y + bh], dtype=float)
                xyxy -= [left,top,left,top]
                xyxy /= [w / width, h / height, w / width, h / height]
                xyxy = np.clip(xyxy, 0, [width, height, width, height]).round().astype(int).tolist()
                if xyxy[2] > xyxy[0] and xyxy[3] > xyxy[1]:
                    detections.append({"label": LABELS[int(classes[k])], "confidence": round(float(scores[k]), 4),
                                       "box_xyxy": xyxy})
        detections = suppress_pet_person_overlap(detections, width, height)
        return {"width": width, "height": height, "detections": detections}
