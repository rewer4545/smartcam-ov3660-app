"""Bench a private, temporary P5 server with real detectors on SD Xiph videos. No external notifications."""
import argparse
import csv
import http.cookiejar
import json
import os
import secrets
import socket
import subprocess
import threading
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import sys
import tempfile
import time
from pathlib import Path
from urllib.request import Request, HTTPCookieProcessor, build_opener

import cv2
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"server"))
from thu_video import take_burst
from faces import Faces,decode

def softer_faces(images):
    """A degraded test copy leaves the rest of the recorded scene in place."""
    model=Faces()
    output=[]
    for jpeg in images:
        img=decode(jpeg)
        for face in model.observe(img):
            x,y,r,b=face["box"]
            if r>x and b>y:
                small=cv2.resize(img[y:b,x:r],(5,5),interpolation=cv2.INTER_AREA)
                img[y:b,x:r]=cv2.resize(small,(r-x,b-y),interpolation=cv2.INTER_LINEAR)
        output.append(cv2.imencode(".jpg",img,[cv2.IMWRITE_JPEG_QUALITY,50])[1].tobytes())
    return output

def run(clips,dest,project=ROOT):
    akiyo=take_burst(clips/"akiyo.y4m","360p",1.8)
    foreman=take_burst(clips/"foreman.y4m","360p",1.8)
    distant=take_burst(clips/"coastguard.y4m","360p",1.8)
    soft=softer_faces(foreman)
    cat=take_burst(ROOT/"samples/meo_toan_than.ogv","360p",1.8)
    paw=take_burst(ROOT/"samples/ban_chan_meo.webm","360p",1.8)
    cases={"nguoi_quen":akiyo,"mu_bao_ho":foreman,"nguoi_o_xa":distant,
           "mat_mo_gia_lap":soft,"mot_khung_ro":[foreman[0],*soft[1:]],"meo":cat,"ban_chan_meo":paw}
    more={}
    for step,start in enumerate((3.25,4.75),1):
        original=take_burst(clips/"foreman.y4m","360p",start)
        blurred=softer_faces(original)
        more[step]={"mat_mo_gia_lap":blurred,"mot_khung_ro":blurred,"mu_bao_ho":original,
                    "nguoi_o_xa":take_burst(clips/"coastguard.y4m","360p",start),
                    "ban_chan_meo":take_burst(ROOT/"samples/ban_chan_meo.webm","360p",start),
                    "meo":take_burst(ROOT/"samples/meo_toan_than.ogv","360p",start)}
    received=[]
    class LocalPhone(BaseHTTPRequestHandler):
        def do_POST(self):
            data=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            received.append((data["camera"],data["event"],data["kind"]))
            body=b'{"ok":true}'
            self.send_response(200);self.send_header("Content-Length",str(len(body)));self.end_headers();self.wfile.write(body)
        def log_message(self,*args):pass
    with tempfile.TemporaryDirectory() as name:
        tmp=Path(name);state=tmp/"state";out=tmp/"captures"
        for i,j in enumerate(take_burst(clips/"akiyo.y4m","360p",0)[:2]):
            (tmp/f"ref{i}.jpg").write_bytes(j)
        subprocess.run([sys.executable,str(project/"server/faces.py"),"--state",str(state),"--ten","Mau Akiyo","--anh",
                       str(tmp/"ref0.jpg"),str(tmp/"ref1.jpg")],check=True)
        with socket.socket() as sock:sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
        token=secrets.token_hex(16);base=f"http://127.0.0.1:{port}"
        env={k:v for k,v in os.environ.items() if not k.startswith(("TWILIO_","TELEGRAM_","MQTT_","NODE_RED_")) and k!="SMS_TO"}
        env["CAMERA_TOKEN"]=token
        op=build_opener(HTTPCookieProcessor(http.cookiejar.CookieJar()))
        def req(path,body=None,headers=None):
            with op.open(Request(base+path,body,headers or {}),timeout=4) as res:return res.read()
        def post_json(path,data):
            return req(path,json.dumps(data).encode(),{"Content-Type":"application/json"})
        with (tmp/"server.log").open("w") as log, ThreadingHTTPServer(("127.0.0.1",0),LocalPhone) as receiver:
            threading.Thread(target=receiver.serve_forever,daemon=True).start()
            env["NODE_RED_URL"]=f"http://127.0.0.1:{receiver.server_port}/event"
            env["NODE_RED_KEY"]="test-only-loopback-key"
            proc=subprocess.Popen([sys.executable,str(project/"server/server.py"),"--p5","--port",str(port),
                "--state",str(state),"--output",str(out)],env=env,stdout=log,stderr=log)
            try:
                for _ in range(100):
                    try:req("/health");break
                    except OSError:time.sleep(.1)
                post_json("/console/login",{"token":token})
                trials=[(mode,case,mode+"_"+case) for mode in ("away","home") for case in cases]
                def upload(cam,event,source,images):
                    for i,jpeg in enumerate(images,1):
                        req("/api/frames",jpeg,{"X-Camera-Token":token,"X-Camera-Id":cam,"X-Event-Id":event,
                            "X-Frame-Index":str(i),"X-Trigger":source,"Content-Type":"image/jpeg"})
                for mode,case,cam in trials:
                    post_json("/console/mode",{"camera":cam,"mode":mode})
                    upload(cam,"trial","pir",cases[case])
                tickets={cam:[] for _,_,cam in trials}
                rings=set();lights=set();started=time.monotonic()
                while time.monotonic()-started<38:
                    for mode,case,cam in trials:
                        response=req("/api/outputs",headers={"X-Camera-Id":cam,"X-Camera-Token":token,"X-Output-Protocol":"2"})
                        light,siren,ticket,*_=response.decode().split(",")
                        if ticket!="-" and ticket not in tickets[cam]:
                            tickets[cam].append(ticket)
                            images=more.get(len(tickets[cam]),{}).get(case)
                            if images:
                                upload(cam,ticket,"retry",images)
                        if int(light):lights.add(cam)
                        if int(siren):rings.add(cam)
                    time.sleep(.25)
                results={r["camera"]:r for r in json.loads(req("/console/events"))["events"] if r["event"]=="trial"}
                with dest.open("x",encoding="utf-8-sig",newline="") as f:
                    wr=csv.writer(f);wr.writerow(("mode","case","width","height","person_frames","clear_votes","identity","light_lease","siren_lease","retries","root_stage","root_reason","local_notice"))
                    for mode,case,cam in trials:
                        r=json.loads((out/cam/"trial"/"analysis.json").read_text(encoding="utf-8"))
                        votes=sum(any(d.get("face",{}).get("vote") in ("known","unknown") for d in frame["detections"]) for frame in r["frames"])
                        ids="/".join(t["identity"] for t in r["watch"]["tracks"])
                        row=(mode,case,r["frames"][0]["width"],r["frames"][0]["height"],r["frame_hits"]["person"],votes,ids,int(cam in lights),int(cam in rings),len(tickets[cam]),results[cam]["stage"],results[cam]["reason"],"/".join(k for c,e,k in received if c==cam and e=="trial" and k!="observation"))
                        wr.writerow(row);print(*row,flush=True)
            finally:
                proc.terminate();proc.wait(timeout=10);receiver.shutdown()

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("clips",type=Path);p.add_argument("csv",type=Path)
    p.add_argument("--project",type=Path,default=ROOT,help="Gốc phiên bản cần đối chiếu")
    args=p.parse_args();run(args.clips,args.csv,args.project.resolve())
