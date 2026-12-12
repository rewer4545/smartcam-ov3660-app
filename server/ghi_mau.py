"""Save distinct native JPEGs from the actual board for calibration, without re-encoding."""
import argparse
import csv
import getpass
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request,urlopen

def record(folder,camera,key,seconds,port=8000):
    folder.mkdir(parents=True,exist_ok=False)
    request=Request(f"http://127.0.0.1:{port}/bridge/preview?"+urlencode({"camera":camera}),
                    headers={"X-Node-Key":key})
    start=time.monotonic()
    written=0
    last=None
    with (folder/"nhat_ky.csv").open("x",encoding="utf-8-sig",newline="") as log:
        csvout=csv.writer(log)
        csvout.writerow(("received_utc","elapsed_s","camera_frame_id","file","bytes","status"))
        while time.monotonic()-start<seconds:
            error=""
            try:
                with urlopen(request,timeout=2) as response:
                    seq=response.headers.get("X-Frame-Id")
                    data=response.read(1024*1024+1)
                if not seq or len(data)>1024*1024 or not data.startswith(b"\xff\xd8") or not data.endswith(b"\xff\xd9"):
                    raise ValueError("unexpected_preview")
                if seq!=last:
                    name=f"{written+1:05d}.jpg"
                    (folder/name).write_bytes(data)
                    csvout.writerow((datetime.now(timezone.utc).isoformat(),round(time.monotonic()-start,3),seq,name,len(data),"ok"))
                    last=seq;written+=1
            except HTTPError as exc:
                if exc.code==403:
                    raise ValueError("Kiểm tra NODE_RED_KEY trên PC và trong cửa sổ ghi mẫu.") from exc
                error=f"HTTP {exc.code}"
            except OSError as exc:
                error=type(exc).__name__
            if error:
                csvout.writerow((datetime.now(timezone.utc).isoformat(),round(time.monotonic()-start,3),"","","",error))
            log.flush()
            time.sleep(min(.35,max(0,seconds-time.monotonic()+start)))
    return written

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("thu_muc",type=Path,help="Thư mục mới cho buổi quay")
    p.add_argument("--giay",type=int,default=30);p.add_argument("--camera",default=os.getenv("CAMERA_ID","cam01"))
    p.add_argument("--port",type=int,default=8000)
    a=p.parse_args()
    if not 1<=a.giay<=3600 or not 1<=a.port<=65535:p.error("Kiểm tra thời gian và cổng")
    key=os.getenv("NODE_RED_KEY") or getpass.getpass("NODE_RED_KEY: ")
    count=record(a.thu_muc,a.camera,key,a.giay,a.port)
    print(f"Đã lưu {count} JPEG gốc tại {a.thu_muc}.")
    if not count:raise SystemExit("Chưa nhận được ảnh. Kiểm tra firmware v3, Wi-Fi và ENABLE_SCENE_PROBES.")

if __name__=="__main__":
    try:main()
    except (ValueError,OSError) as exc:raise SystemExit(str(exc))
