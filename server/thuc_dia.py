"""Calibrate the real camera and score independent, labeled OV3660 recording sessions."""
import argparse
import csv
import math
import statistics
from pathlib import Path

TRIAL = ("session","split","event","subject","truth","lighting","distance_m","mode","detected_person",
         "identified_as","pre_started","cancelled_known","siren","latency_trial","pir_light_s","pir_notice_s","note")
DAYS = ("date","hours","pet_false_alarms")
GROUPS = {"enroll","train","val","test"}

def template(path,fields):
    with path.open("x",newline="",encoding="utf-8-sig") as f:
        csv.writer(f).writerow(fields)

def load(path,fields):
    with path.open(encoding="utf-8-sig",newline="") as f:
        rd=csv.DictReader(f)
        if not set(fields)<=set(rd.fieldnames or ()):
            raise ValueError("CSV thiếu cột: "+str(path))
        return [{k:v.strip() for k,v in r.items()} for r in rd if any(r.values())]

def numeric(s):
    x=float(s)
    if not math.isfinite(x) or x<0: raise ValueError("Số đo không hợp lệ: "+s)
    return x

def grade(path,days):
    rows=load(path,TRIAL)
    sessions={}; ids=set()
    for r in rows:
        session,event,split=r["session"],r["event"],r["split"]
        if not session or not event or split not in GROUPS or sessions.setdefault(session,split)!=split or (session,event) in ids:
            raise ValueError("Trùng lượt hoặc cùng buổi nằm ở nhiều tập: "+session+"/"+event)
        ids.add((session,event))
    enroll_ids={r["subject"] for r in rows if r["split"]=="enroll" and r["subject"]}
    tests=[r for r in rows if r["split"]=="test"]
    other_ids={r["subject"] for r in rows if r["split"]!="test" and r["subject"]}
    for r in tests:
        if r["truth"] not in ("known","stranger","dog","cat","empty") or r["lighting"] not in ("day","night_lit","night_dark"):
            raise ValueError("Kiểm tra truth hoặc lighting: "+r["event"])
        if r["mode"] not in ("home","night","away","disarmed"):
            raise ValueError("Điền mode: "+r["event"])
        for k in ("detected_person","pre_started","cancelled_known","siren","latency_trial"):
            if r[k] not in ("0","1"):
                raise ValueError("Điền 0/1 ở cột "+k+" cho "+r["event"])
        if r["truth"] in ("known","stranger"):
            if not r["subject"] or numeric(r["distance_m"])<=0:
                raise ValueError("Thiếu mã người hoặc khoảng cách")
            if r["truth"]=="stranger" and r["subject"] in other_ids:
                raise ValueError("Người lạ trong tập kiểm đã xuất hiện trong tập đăng ký, train hoặc val")
            if r["truth"]=="known" and r["subject"] not in enroll_ids:
                raise ValueError("Cần ghi buổi đăng ký tách riêng cho người quen "+r["subject"])
            if r["identified_as"] in ("","-"):
                raise ValueError("Điền tên được xác nhận, unknown hoặc uncertain/none")
    def ratio(label, cohort, predicate, limit, lower=True):
        n=len(cohort);k=sum(bool(predicate(r)) for r in cohort)
        passed=(k/n>=limit if lower else k/n<=limit) if n else None
        return [label,k,n,f"{100*k/n:.1f}%" if n else "—","chưa đo" if passed is None else "đạt mẫu" if passed else "không đạt mẫu"]
    humans=[r for r in tests if r["truth"] in ("known","stranger")]
    known=[r for r in humans if r["truth"]=="known"]
    strangers=[r for r in humans if r["truth"]=="stranger"]
    near=[r for r in known if r["lighting"]=="day" and numeric(r["distance_m"])<=2]
    away=[r for r in near if r["mode"]=="away" and r["pre_started"]=="1"]
    home=[r for r in known if r["mode"]=="home"]
    metrics=[ratio("Phát hiện người ban ngày ≤6 m",[r for r in humans if r["lighting"]=="day" and numeric(r["distance_m"])<=6],lambda r:r["detected_person"]=="1",.85),
        ratio("Phát hiện người ban đêm có đèn",[r for r in humans if r["lighting"]=="night_lit"],lambda r:r["detected_person"]=="1",.65),
        ratio("Nhận đúng người quen ban ngày ≤2 m",near,lambda r:r["identified_as"]==r["subject"],.70),
        ratio("Người lạ bị nhận nhầm thành quen",strangers,lambda r:r["identified_as"] not in ("unknown","uncertain","none"),.05,False),
        ratio("Người nhà home bị còi nhầm",home,lambda r:r["siren"]=="1",.10,False),
        ratio("Người nhà away được nhận và hủy pre-alarm",away,lambda r:r["cancelled_known"]=="1" and r["identified_as"]==r["subject"] and r["siren"]=="0",.70)]
    for label,k,n,value,verdict in metrics:
        print(f"{label}: {k}/{n} · {value} · {verdict}")
    latencies=[]
    expected=[r for r in tests if r["latency_trial"]=="1"]
    for key in ("pir_light_s","pir_notice_s"):
        data=[numeric(r[key]) for r in expected if r[key]]
        missed=len(expected)-len(data)
        if data:
            median=statistics.median(data); worst=max(data)
            status="đạt mẫu" if len(expected)>=20 and missed==0 and median<=6 and worst<=10 else "chưa đạt nghiệm thu"
            print(f"{key}: nhận {len(data)}/{len(expected)}, thiếu {missed}, trung vị={median:.2f}s / 6s, tệ nhất={worst:.2f}s / 10s · {status}")
        else: print(f"{key}: chưa có số đo, thiếu {missed}/{len(expected)}")
        latencies.append(len(data))
    dates=set()
    exposure=[]
    for r in load(days,DAYS):
        if not r["date"] or r["date"] in dates or not 0<numeric(r["hours"])<=24 or not r["pet_false_alarms"].isdigit():
            raise ValueError("Kiểm tra nhật ký ngày")
        dates.add(r["date"])
        if float(r["hours"])==24: exposure.append(int(r["pet_false_alarms"]))
    print("Báo giả chó/mèo theo ngày đủ 24 h:",exposure or "chưa đo","· mục tiêu tối đa 3/ngày")
    print("Độ phủ:",len(tests),"lượt kiểm;",len({r["subject"] for r in known}),"người quen;",
          len({r["subject"] for r in strangers}),"người lạ;",len(home),"lượt home;",len(away),"lượt away có pre-alarm.")
    if (len(tests)<200 or len({r["subject"] for r in known})<5 or len({r["subject"] for r in strangers})<10
        or len(home)<30 or min(latencies)<max(20,len(expected)) or not exposure or not near or not away):
        print("Chưa đủ mẫu nghiệm thu. Điểm trên chỉ mô tả các lượt đã ghi.")
    print("Đánh giá Go/No-Go còn cần log 72 giờ, thử ngắt mạng, còi/đèn và tình trạng lỗi.")

def calibrate(folder,output):
    from faces import Faces,decode
    model=Faces()
    with output.open("x",newline="",encoding="utf-8-sig") as f:
        w=csv.writer(f);w.writerow(("file","frame_w","frame_h","face","width_px","height_px","raw_detail","aligned_detail","quality"))
        for p in sorted(folder.rglob("*")):
            if p.suffix.lower() not in (".jpg",".jpeg",".png"): continue
            img=decode(p.read_bytes())
            if img is None: continue
            h,wi=img.shape[:2]
            for i,face in enumerate(model.observe(img,calibrate=True) or [{"reason":"no_face"}],1):
                w.writerow((p.relative_to(folder),wi,h,i if face.get("box") else 0,*[face.get(k,"") for k in
                        ("width_px","height_px","raw_detail","aligned_detail","reason")]))
    print(output)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="cmd",required=True)
    a=sub.add_parser("tao-mau");a.add_argument("dir",type=Path)
    a=sub.add_parser("cham");a.add_argument("luot",type=Path);a.add_argument("ngay",type=Path)
    a=sub.add_parser("hieu-chuan");a.add_argument("anh",type=Path);a.add_argument("csv",type=Path)
    a=sub.add_parser("goc-nhin");a.add_argument("khoang_cach_m",type=float);a.add_argument("rong_vat_m",type=float)
    a.add_argument("rong_vat_px",type=float);a.add_argument("rong_anh_px",type=float)
    args=p.parse_args()
    if args.cmd=="tao-mau":
        args.dir.mkdir(exist_ok=True,parents=True)
        for name,fields in (("luot.csv",TRIAL),("ngay.csv",DAYS)):
            path=args.dir/name
            if not path.exists():template(path,fields)
    elif args.cmd=="cham":grade(args.luot,args.ngay)
    elif args.cmd=="hieu-chuan":calibrate(args.anh,args.csv)
    else:
        d,w,pixels,frame=args.khoang_cach_m,args.rong_vat_m,args.rong_vat_px,args.rong_anh_px
        if not all(math.isfinite(v) and v>0 for v in (d,w,pixels,frame)) or pixels>frame: raise ValueError("Kích thước không hợp lệ")
        print(f"Góc nhìn ngang xấp xỉ {math.degrees(2*math.atan(frame*w/(2*d*pixels))):.1f} độ")

if __name__=="__main__":
    try: main()
    except (ValueError,OSError) as e:raise SystemExit(str(e))
