"""Durable events, limited output leases and optional notification delivery."""
import json
import os
import secrets
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from guard import Guard, SCHEMA as GUARD_SCHEMA, WINDOW
from sms import Sms

NOTICE_TEXT = {"camera_offline":"mất liên lạc trên 30 giây",
              "scene_obscured":"hình tối hoặc đồng màu kéo dài, cần kiểm tra ống kính và đèn",
              "scene_shifted":"khung cảnh thay đổi kéo dài, cần kiểm tra hướng camera"}

DELIVERY_WINDOW = 300
RULE_TEXT = {"pet_disagreement":"PIR có chuyển động, hai lượt chụp cho kết quả về thú nuôi không nhất quán", "unclassified_pir":"PIR phát hiện chuyển động, ảnh chưa đủ để phân loại", "restricted_zone": "người trong vùng cấm", "unknown_person": "người lạ đã xác nhận", "unverified_person":"người chưa xác minh"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS zones(camera TEXT PRIMARY KEY, rect TEXT);
CREATE TABLE IF NOT EXISTS events(
 camera TEXT, event TEXT, source TEXT NOT NULL, live INTEGER NOT NULL, first REAL NOT NULL,
 expired REAL NOT NULL DEFAULT 0, silenced INTEGER NOT NULL DEFAULT 0,
 triggered REAL NOT NULL DEFAULT 0, report TEXT,
 PRIMARY KEY(camera,event));
CREATE TABLE IF NOT EXISTS deliveries(
 camera TEXT, event TEXT, channel TEXT, kind TEXT, status TEXT, attempts INTEGER DEFAULT 0,
 due REAL, deadline REAL, error TEXT DEFAULT '', PRIMARY KEY(camera,event,channel,kind));
"""


class ZoneChanged(ValueError):
    pass


class Store(Guard):
    def __init__(self, state, output, channels=()):
        self.path = state / "events.sqlite3"
        self.output = output
        self.channels = tuple(channels)
        self.registration_lock = threading.Lock()
        self.heartbeats = {}
        self.on_publish = None
        state.mkdir(parents=True, exist_ok=True)
        with self.db() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=NORMAL")
            db.executescript(SCHEMA + GUARD_SCHEMA)
            if "has_polled" not in {r[1] for r in db.execute("PRAGMA table_info(presence)")}:
                db.execute("ALTER TABLE presence ADD COLUMN has_polled INTEGER DEFAULT 1")
            if "last_stop" not in {r[1] for r in db.execute("PRAGMA table_info(modes)")}:
                db.execute("ALTER TABLE modes ADD COLUMN last_stop REAL DEFAULT 0")
            if "payload" not in {r[1] for r in db.execute("PRAGMA table_info(deliveries)")}:
                db.execute("ALTER TABLE deliveries ADD COLUMN payload TEXT")
            if "due" not in {r[1] for r in db.execute("PRAGMA table_info(notices)")}:
                db.execute("ALTER TABLE notices ADD COLUMN due REAL DEFAULT 0")
            if "single_sha" not in {r[1] for r in db.execute("PRAGMA table_info(incidents)")}:
                db.execute("ALTER TABLE incidents ADD COLUMN single_sha TEXT")
            if "first_pets" not in {r[1] for r in db.execute("PRAGMA table_info(incidents)")}:
                db.execute("ALTER TABLE incidents ADD COLUMN first_pets TEXT")
            event_columns = {r[1] for r in db.execute("PRAGMA table_info(events)")}
            for field, kind in (("last_jpeg", "TEXT"), ("jpeg_at", "REAL")):
                if field not in event_columns:
                    db.execute(f"ALTER TABLE events ADD COLUMN {field} {kind}")
            db.execute("CREATE INDEX IF NOT EXISTS recent_photos ON events(camera,COALESCE(jpeg_at,first) DESC)")
            if "version" not in {r[1] for r in db.execute("PRAGMA table_info(zones)")}:
                db.execute("ALTER TABLE zones ADD COLUMN version INTEGER NOT NULL DEFAULT 0")
            for col in ("sms_sent","sms_due"):
                if col not in {r[1] for r in db.execute("PRAGMA table_info(notices)")}:
                    db.execute("ALTER TABLE notices ADD COLUMN "+col+" INTEGER NOT NULL DEFAULT 0")
            db.execute("""CREATE TABLE IF NOT EXISTS scene_settings(camera TEXT PRIMARY KEY, reference BLOB,
                       issue TEXT NOT NULL DEFAULT '', changed REAL NOT NULL DEFAULT 0)""")
            db.execute("CREATE INDEX IF NOT EXISTS delivery_queue ON deliveries(status,due)")

    @contextmanager
    def db(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA busy_timeout=5000")
        db.execute("PRAGMA synchronous=NORMAL")
        try:
            with db:
                yield db
        finally:
            db.close()

    def zone_state(self, camera):
        with self.db() as db:
            row=db.execute("SELECT rect,version FROM zones WHERE camera=?",(camera,)).fetchone()
        return {"rect":json.loads(row["rect"]), "version":row["version"]} if row else {"rect":None,"version":0}

    def zone(self, camera):
        return self.zone_state(camera)["rect"]

    def set_zone(self, camera, rect, expected=None):
        from watch import validate_zone
        rect=validate_zone(rect)
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row=db.execute("SELECT version FROM zones WHERE camera=?",(camera,)).fetchone()
            version=row[0] if row else 0
            if expected is not None and expected!=version:
                raise ZoneChanged()
            db.execute("""INSERT INTO zones(camera,rect,version) VALUES (?,?,?)
                       ON CONFLICT(camera) DO UPDATE SET rect=excluded.rect,version=excluded.version""",
                       (camera,json.dumps(rect),version+1))
        return {"rect":rect,"version":version+1}

    def begin_upload(self, directory, source):
        with self.registration_lock, self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            now = time.time()
            camera, event = directory.parent.name, directory.name
            old = db.execute("SELECT source FROM events WHERE camera=? AND event=?", (camera,event)).fetchone()
            if old and old["source"] != source:
                raise ValueError("event_trigger_conflict")
            if source == "retry" and not self.check_retry(db,camera,event,now):
                raise ValueError("retry_not_requested")
            new_event = not directory.exists()
            directory.mkdir(parents=True,exist_ok=True)
            db.execute("INSERT OR IGNORE INTO events(camera,event,source,live,first) VALUES (?,?,?,?,?)",
                       (camera,event,source,int(new_event and source in ("pir","retry","vision")),now))

    def remember_photo(self, camera, event, path):
        modified = path.stat().st_mtime
        with self.db() as db:
            db.execute("""UPDATE events SET last_jpeg=?,jpeg_at=? WHERE camera=? AND event=?
                AND (jpeg_at IS NULL OR jpeg_at < ? OR (jpeg_at = ? AND last_jpeg < ?))""",
                (path.name, modified, camera, event, modified, modified, path.name))

    def queue(self, db, camera, event, kind, summary, now):
        for channel in self.channels:
            if (channel=="telegram" and kind=="observation") or (channel=="sms" and kind not in ("alarm","unclear_motion")):
                continue
            db.execute("""INSERT OR IGNORE INTO deliveries(camera,event,channel,kind,status,due,deadline,payload)
                       VALUES (?,?,?,?,'pending',?,?,?)""",(camera,event,channel,kind,now,now+DELIVERY_WINDOW,
                       json.dumps(summary,ensure_ascii=False)))

    def publish(self, result, effects):
        cam, event = result["camera_id"], result["event_id"]
        decision = result["watch"]
        outcome = {"p2":result["decision"],"alarm":decision["alarm"],"reasons":decision["reasons"],
                   "index":decision["evidence_index"],"tracks":decision["tracks"]}
        outcome["preview"] = next((f["file"] for f in result["frames"] if f["status"]=="ok"),None)
        now = time.time()
        live_event = False
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT OR IGNORE INTO events(camera,event,source,live,first) VALUES (?,?,?,0,?)",(cam,event,"archive",now))
            row = db.execute("SELECT * FROM events WHERE camera=? AND event=?",(cam,event)).fetchone()
            db.execute("UPDATE events SET report=? WHERE camera=? AND event=?",(json.dumps(outcome,ensure_ascii=False),cam,event))
            if effects and row["live"] and not row["silenced"] and 0<=now-row["first"]<=WINDOW:
                live_event = True
                self.decision(db,result,row,now)
                self.queue(db,cam,event,"observation",dict(outcome,alarm=False),now)
        hook = getattr(self, "on_publish", None)
        if hook is not None and live_event:
            try:
                hook(result, effects)
            except Exception as exc:
                print(f"Recorder hook: {type(exc).__name__}: {exc}", flush=True)

    def command(self,camera):
        # Legacy firmware accepts a numeric TTL up to six seconds per response.
        _,siren,_,_,_ = self.outputs(camera,request_retry=False)
        return ("active" if siren else "", min(6000,siren))

    def recent(self):
        with self.db() as db:
            rows = db.execute("SELECT e.*,i.stage,i.reason FROM events e LEFT JOIN incidents i USING(camera,event) ORDER BY first DESC LIMIT 80").fetchall()
            jobs = db.execute("""SELECT camera,event,channel,status,error FROM deliveries
                WHERE (camera,event) IN (SELECT camera,event FROM events ORDER BY first DESC LIMIT 80)
                ORDER BY due""").fetchall()
        groups = {}
        for job in jobs:
            groups.setdefault((job["camera"],job["event"]),[]).append(dict(job))
        return [dict(camera=r["camera"], event=r["event"], source=r["source"], at=r["first"],
                     stage=r["stage"], reason=r["reason"], fired=bool(r["triggered"]), report=json.loads(r["report"]) if r["report"] else None,
                     deliveries=groups.get((r["camera"],r["event"]),[])) for r in rows]

    def next_job(self):
        now = time.time()
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("UPDATE deliveries SET status='expired' WHERE status='pending' AND deadline<=?",(now,))
            job = db.execute("""SELECT d.*,e.report FROM deliveries d JOIN events e USING(camera,event)
                WHERE d.status='pending' AND d.due<=? ORDER BY d.due LIMIT 1""", (now,)).fetchone()
            if job:
                self._update(db, job, "sending", "", now, 1)
        return dict(job) if job else None

    @staticmethod
    def _update(db, job, status, error, due, increment):
        db.execute("""UPDATE deliveries SET status=?,error=?,due=?,attempts=attempts+?
            WHERE camera=? AND event=? AND channel=? AND kind=?""",
                   (status,error,due,increment,job["camera"],job["event"],job["channel"],job["kind"]))

    def finish_job(self, job, status, error="", delay=0):
        with self.db() as db:
            self._update(db, job, status, error, time.time()+delay, 0)


class Notifier:
    def __init__(self, store, sender=None):
        self.store = store
        self.send = sender or self.deliver
        self.mqtt = None
        self.sms = Sms.configured() if "sms" in store.channels else None
        self.end = threading.Event()
        self.thread = threading.Thread(target=self.run, name="notifications")
        self.token = os.getenv("TELEGRAM_BOT_TOKEN","").strip()
        self.chat = os.getenv("TELEGRAM_CHAT_ID","").strip()
        self.node_url = os.getenv("NODE_RED_URL","").strip()
        self.node_key = os.getenv("NODE_RED_KEY","").strip()

    def start(self):
        with self.store.db() as db:
            # A network success followed by a process crash is ambiguous for Telegram.
            db.execute("""UPDATE deliveries SET status=CASE WHEN channel IN ('telegram','sms') THEN 'unconfirmed'
                        ELSE 'pending' END WHERE status='sending'""")
        self.thread.start()

    def stop(self):
        self.end.set()
        self.thread.join()

    def run(self):
        while not self.end.is_set():
            try:
                if self.send_notice():
                    continue
                job = self.store.next_job()
                if job is None:
                    self.end.wait(.35)
                    continue
                self.process(job)
            except Exception as exc:
                print(f"Notification worker: {type(exc).__name__}", flush=True)
                self.end.wait(1)

    def process(self, job):
        channel = job["channel"]
        payload = json.loads(job.get("payload") or job["report"])
        status, err, delay = "sent","",0
        try:
            if channel not in self.store.channels:
                status = "cancelled"
            else:
                status = self.send(job, payload) or "sent"
        except HTTPError as exc:
            err = f"HTTP {exc.code}"
            if exc.code == 429:
                try:
                    pause = json.loads(exc.read(8192)).get("parameters", {}).get("retry_after", 5)
                    delay = min(3600,max(1,int(pause)))
                except (ValueError,TypeError):
                    delay = 5
                status = "pending"
            elif exc.code >= 500 and channel not in ("telegram","sms"):
                status, delay = "pending", min(60,2**min(job["attempts"]+1,6))
            else:
                status = "unconfirmed" if exc.code >= 500 else "failed"
        except (TimeoutError, URLError, OSError, ValueError) as exc:
            err = type(exc).__name__
            status = "unconfirmed" if channel in ("telegram","sms") else "pending"
            delay = min(60,2**min(job["attempts"]+1,6))
        self.store.finish_job(job,status,err,delay)

    def send_notice(self):
        channels=[]
        if self.token and self.chat:
            channels.append(("sent","due",self.telegram_text))
        if self.sms:
            channels.append(("sms_sent","sms_due",self.sms.send))
        now=time.time()
        for state,deadline,send in channels:
            with self.store.db() as db:
                db.execute("BEGIN IMMEDIATE")
                db.execute(f"UPDATE notices SET {state}=3 WHERE {state}=0 AND at<?",(now-300,))
                row=db.execute(f"SELECT * FROM notices WHERE {state}=0 AND {deadline}<=? ORDER BY id LIMIT 1",(now,)).fetchone()
                if not row:
                    continue
                db.execute(f"UPDATE notices SET {state}=2 WHERE id=?",(row["id"],))
            result,due=1,0
            try:
                reply=send("Camera "+row["camera"]+" · "+NOTICE_TEXT.get(row["kind"],row["kind"]))
                if reply in ("failed","unconfirmed"):
                    result=2
            except HTTPError as exc:
                result=2
                if exc.code==429:
                    try:
                        wait=int(json.loads(exc.read(8192)).get("parameters",{}).get("retry_after",5))
                    except (ValueError,TypeError):
                        wait=5
                    result,due=0,now+min(300,max(1,wait))
            except (OSError,URLError,ValueError):
                result=2
            with self.store.db() as db:
                db.execute(f"UPDATE notices SET {state}=?,{deadline}=? WHERE id=?",(result,due,row["id"]))
            return True
        return False

    def telegram_text(self, message):
        body = json.dumps({"chat_id":self.chat,"text":message}).encode()
        req = Request(f"https://api.telegram.org/bot{self.token}/sendMessage",body,headers={"Content-Type":"application/json"})
        with urlopen(req,timeout=6) as response:
            if not json.load(response).get("ok"):
                raise ValueError("Telegram did not acknowledge")

    def deliver(self, job, summary):
        cam, event = job["camera"], job["event"]
        if job["channel"] == "sms":
            if not self.sms:
                return "cancelled"
            reasons=", ".join(RULE_TEXT.get(r,r) for r in summary["reasons"])
            return self.sms.send(f"Camera {cam} · {reasons}. Sự kiện {event}")
        if job["channel"] == "mqtt":
            if not self.mqtt:
                raise OSError("MQTT unavailable")
            self.mqtt.event(cam,event,job["kind"],summary)
            return
        if job["channel"] == "telegram" and job["kind"]=="cancelled_known":
            self.telegram_text(f"Camera {cam}: đã nhận ra người quen, hủy cảnh báo {event}.")
            return
        if job["channel"] == "nodered":
            payload = {"id":f"{cam}/{event}/{job['kind']}", "camera":cam,"event":event,
                       "kind":job["kind"], "decision":summary["p2"], "reasons":summary["reasons"]}
            req = Request(self.node_url, json.dumps(payload).encode(), headers={
                "Content-Type":"application/json", "X-Node-Key":self.node_key})
        else:
            path = self.store.output / cam / summary.get("evidence",event) / f"{int(summary['index']):02d}.jpg"
            caption = f"Camera {cam} · {', '.join(RULE_TEXT[r] for r in summary['reasons'])}\nSự kiện {event}"
            if job["kind"]=="verify":
                caption = f"Đang xác minh người tại {cam} · {event}"
            boundary = secrets.token_hex(20)
            parts = []
            for key, value in (("chat_id", self.chat), ("caption", caption)):
                parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode())
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="photo"; filename="event.jpg"\r\nContent-Type: image/jpeg\r\n\r\n'.encode())
            parts.extend([path.read_bytes(), f"\r\n--{boundary}--\r\n".encode()])
            req = Request(f"https://api.telegram.org/bot{self.token}/sendPhoto",b"".join(parts),
                          headers={"Content-Type":f"multipart/form-data; boundary={boundary}"})
        with urlopen(req, timeout=6) as response:
            body = response.read(65536)
        if json.loads(body).get("ok") is not True:
            raise ValueError("Receiver did not confirm delivery")
