"""Observe the real PC and camera. Append a heartbeat every 10 s, for up to 72 h by default."""
import argparse,csv,json,os,time
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request,urlopen

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("csv",type=Path)
    p.add_argument("--gio",type=float,default=72);p.add_argument("--camera",default=os.getenv("CAMERA_ID","cam01"))
    p.add_argument("--url",default="http://127.0.0.1:8000");a=p.parse_args()
    key=os.environ.get("NODE_RED_KEY")
    if not key or not 0<a.gio<=24*30:p.error("Cần NODE_RED_KEY và thời lượng hợp lệ")
    req=Request(a.url+"/bridge/state?"+urlencode({"camera":a.camera}),headers={"X-Node-Key":key})
    with a.csv.open("x",newline="",encoding="utf-8-sig") as f:
        wr=csv.writer(f);wr.writerow(("time_utc","elapsed_s","gap_s","pc","esp_poll","mode","error"))
        start=previous=time.monotonic();fail=0;maxgap=0; samples=0
        while True:
            now=time.monotonic();gap=now-previous;previous=now;maxgap=max(maxgap,gap)
            pc=esp=False;mode=error=""
            try:
                with urlopen(req,timeout=3) as res:d=json.load(res)
                pc=True;esp=bool(d["online"]);mode=d["mode"]
            except (OSError,ValueError,KeyError) as exc:error=type(exc).__name__
            fail+=int(not (pc and esp));samples+=1
            wr.writerow((time.strftime("%Y-%m-%dT%H:%M:%SZ",time.gmtime()),round(now-start,2),round(gap,2),int(pc),int(esp),mode,error));f.flush()
            if now-start>=a.gio*3600:break
            time.sleep(max(0,min(10-(time.monotonic()-now),a.gio*3600-(time.monotonic()-start))))
        print(f"{samples} mẫu, {fail} mẫu mất tín hiệu, khoảng cách mẫu lớn nhất {maxgap:.1f}s. Đối chiếu log reboot và phần cứng.")
if __name__=="__main__":main()
