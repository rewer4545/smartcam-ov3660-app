"""Replay distinct low/medium video frames through the normal upload endpoint."""
import argparse
import getpass
import json
import math
import os
import re
import uuid
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen

import cv2
import numpy as np


PROFILES = {"thap":(320,240,36,5),"360p":(640,360,50,3),"trung-binh":(640,480,64,3)}

NATIVE = "hien-thi"
MODES = (*PROFILES, NATIVE)


def checked_box(box, width, height):
    if len(box) != 4 or any(type(v) is not int for v in box):
        raise ValueError("Vùng ảnh cần bốn số nguyên X Y W H.")
    x, y, w, h = box
    if x < 0 or y < 0 or w < 1 or h < 1 or x + w > width or y + h > height:
        raise ValueError("Vùng ảnh nằm ngoài khung hình.")
    return x, y, w, h


def camera_region(source_width, source_height, crop, masks=()):
    box = checked_box(crop if crop is not None else (0, 0, source_width, source_height),
                      source_width, source_height)
    w, h = box[2:]
    if w > 640 or h > 480:
        raise ValueError(f"Vùng nguồn {w}×{h}. Với bản quay màn hình, dùng --khung-camera X Y W H để chọn phần camera từ VGA trở xuống.")
    return box, [checked_box(mask, w, h) for mask in masks]


def crop_camera(image, region):
    (x, y, w, h), masks = region
    photo = image[y:y + h, x:x + w]
    if masks:
        photo = photo.copy()
        for mx, my, mw, mh in masks:
            photo[my:my + mh, mx:mx + mw] = 114
    return photo


def encode_frame(photo, mode):
    if mode == NATIVE:
        canvas, quality = photo, 72
    else:
        width, height, quality, blur = PROFILES[mode]
        h, w = photo.shape[:2]
        ratio = min(width / w, height / h)
        size = max(1, round(w * ratio)), max(1, round(h * ratio))
        resized = cv2.resize(photo, size, interpolation=cv2.INTER_AREA if ratio < 1 else cv2.INTER_LINEAR)
        kernel = np.zeros((blur, blur), np.float32)
        kernel[blur // 2, :] = 1 / blur
        canvas = np.full((height, width, 3), 114, np.uint8)
        x, y = (width - size[0]) // 2, (height - size[1]) // 2
        canvas[y:y + size[1], x:x + size[0]] = cv2.filter2D(resized, -1, kernel)
    ok, jpeg = cv2.imencode(".jpg", canvas, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        raise ValueError("Không mã hóa được JPEG.")
    return jpeg.tobytes()


def take_burst(video, mode, start=0, count=5, *, crop=None, masks=()):
    cap = cv2.VideoCapture(str(video))
    try:
        if not cap.isOpened():
            raise ValueError("Không mở được video.")
        region = camera_region(int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)), crop, masks)
        fps = cap.get(cv2.CAP_PROP_FPS)
        if not math.isfinite(fps) or fps <= 0:
            raise ValueError("Video thiếu thông tin tốc độ khung hình.")
        first, hop = round(start * fps), max(1, round(fps / 3))
        targets = {first + i * hop for i in range(count)}
        data = []
        for index in range(max(targets) + 1):
            if not cap.grab():
                break
            if index in targets:
                ok, image = cap.retrieve()
                if not ok:
                    break
                data.append(encode_frame(crop_camera(image, region), mode))
        if len(data) != count:
            raise ValueError(f"Chỉ còn {len(data)}/{count} khung dùng được từ mốc đã chọn.")
        return data
    finally:
        cap.release()


def post_burst(url, token, camera, data, event):
    for i, jpeg in enumerate(data,1):
        req = Request(url, jpeg, headers={"Content-Type":"image/jpeg","X-Camera-Id":camera,
                      "X-Camera-Token":token,"X-Event-Id":event,"X-Frame-Index":str(i),"X-Trigger":"replay"})
        with urlopen(req,timeout=8) as resp:
            if resp.status not in (200,201) or not json.load(resp).get("ok"):
                raise ValueError("Server không xác nhận đã lưu ảnh.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", type=Path)
    parser.add_argument("--muc", choices=MODES, default="360p")
    parser.add_argument("--bat-dau", type=float, default=0, help="Số giây bỏ qua từ đầu video")
    parser.add_argument("--camera", default="cam01")
    parser.add_argument("--url", default="http://127.0.0.1:8000/api/frames")
    parser.add_argument("--khung-camera", nargs=4, type=int, metavar=("X","Y","W","H"), help="Hình camera thực trong bản quay màn hình, tối đa 640×480 px")
    parser.add_argument("--che-o", nargs=4, action="append", type=int, default=[], metavar=("X","Y","W","H"), help="Che nút giao diện, tọa độ tương đối trong vùng camera")
    args = parser.parse_args()
    if not math.isfinite(args.bat_dau) or args.bat_dau < 0 or not re.fullmatch(r"[A-Za-z0-9_-]{1,48}",args.camera):
        parser.error("Kiểm tra mốc bắt đầu và mã camera.")
    data = take_burst(args.video,args.muc,args.bat_dau,crop=args.khung_camera,masks=args.che_o)
    event = "video_"+uuid.uuid4().hex[:16]
    token = os.getenv("CAMERA_TOKEN") or getpass.getpass("Camera token: ")
    post_burst(args.url,token,args.camera,data,event)
    print(f"Đã gửi {len(data)} ảnh · {args.camera}/{event} · Nguồn video thử.")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, URLError) as exc:
        raise SystemExit(str(exc))
