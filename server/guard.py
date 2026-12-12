"""Persistent per-camera decisions. Only live camera events may request fresh evidence."""
import json
import secrets
import time

MODES = ("disarmed", "home", "away", "night")
HOLD = 30
VERIFY = 5
WINDOW = 45
PRE = {"home": 2, "away": 2, "night": 1}
MAX_PET_AREA = 0.20
SCHEMA = """
CREATE TABLE IF NOT EXISTS modes(camera TEXT PRIMARY KEY, mode TEXT DEFAULT 'away',
    revision INTEGER DEFAULT 0, changed REAL DEFAULT 0, test_until REAL DEFAULT 0);
CREATE TABLE IF NOT EXISTS incidents(camera TEXT, event TEXT, stage TEXT, reason TEXT,
    verify_at REAL, ring_at REAL DEFAULT 0, end_at REAL DEFAULT 0, shape TEXT,
    evidence TEXT, idx INTEGER, PRIMARY KEY(camera,event));
CREATE TABLE IF NOT EXISTS retries(camera TEXT, ticket TEXT, parent TEXT, ordinal INTEGER,
    issued REAL, PRIMARY KEY(camera,ticket), UNIQUE(camera,parent,ordinal));
CREATE TABLE IF NOT EXISTS seen_commands(camera TEXT, id TEXT, issued REAL, PRIMARY KEY(camera,id));
CREATE TABLE IF NOT EXISTS presence(camera TEXT PRIMARY KEY, seen REAL, offline INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS notices(id INTEGER PRIMARY KEY, camera TEXT, kind TEXT, at REAL, sent INTEGER DEFAULT 0);
"""

def candidate(result):
    watch = result["watch"]
    tracks = watch["tracks"]
    labels = {t["identity"] for t in tracks}
    if "restricted_zone" in watch["reasons"]:
        return "restricted_zone"
    if "unknown_person" in watch["reasons"]:
        return "unknown_person"
    if result["decision"] == "person":
        minimum = result.get("settings",{}).get("min_hits",2)
        confirmed_tracks = [t for t in tracks if len(t.get("frames",())) >= minimum]
        unresolved = any(t["identity"]=="uncertain" for t in confirmed_tracks)
        if unresolved or (confirmed_tracks and "known" not in labels):
            return "unverified_person"
    return None

def individual_box(result):
    """Only one person tracked throughout this burst may clear an earlier alarm."""
    tracks = result["watch"]["tracks"]
    if len(tracks) != 1:
        return None
    for frame in reversed(result["frames"]):
        people = [d for d in frame.get("detections", ()) if d.get("label") == "person"]
        if len(people) == 1 and "width" in frame:
            x,y,r,b = people[0]["box_xyxy"]
            return [x/frame["width"], y/frame["height"], r/frame["width"], b/frame["height"]]
    return None

def oversized_pet(result):
    """True when any dog/cat box exceeds MAX_PET_AREA of the frame."""
    for frame in result.get("frames", ()):
        w, h = frame.get("width", 0), frame.get("height", 0)
        if w <= 0 or h <= 0:
            continue
        area = w * h
        for det in frame.get("detections", ()):
            if det.get("label") in ("dog", "cat") and "box_xyxy" in det:
                x1, y1, x2, y2 = det["box_xyxy"]
                if max(0, x2 - x1) * max(0, y2 - y1) / area > MAX_PET_AREA:
                    return True
    return False

def allowed(mode, reason):
    return bool(reason) and mode != "disarmed" and (reason in ("restricted_zone","unknown_person") or mode in ("away","night"))

class Guard:
    def setting(self, db, camera):
        db.execute("INSERT OR IGNORE INTO modes(camera) VALUES (?)", (camera,))
        return db.execute("SELECT * FROM modes WHERE camera=?", (camera,)).fetchone()

    def mode(self, camera):
        with self.db() as db:
            return self.setting(db,camera)["mode"]

    def silence_tx(self, db, camera, now):
        db.execute("UPDATE modes SET test_until=0,revision=revision+1,last_stop=? WHERE camera=?", (now,camera))
        db.execute("UPDATE events SET silenced=1,expired=0 WHERE camera=? AND (first>=? OR expired>?)",
                   (camera,now-WINDOW,now))
        db.execute("""UPDATE deliveries SET status='cancelled' WHERE camera=? AND status='pending' AND kind IN ('verify','alarm')
                   AND event IN (SELECT event FROM incidents WHERE camera=? AND stage IN ('check','verify','pre','ring'))""",(camera,camera))
        db.execute("UPDATE incidents SET stage='stopped' WHERE camera=? AND stage IN ('check','verify','pre','ring')",(camera,))

    def operator(self, camera, action, value=None, key=None, issued=None):
        now = time.time()
        if action not in ("arm_mode","silence","siren_test") or (action == "arm_mode" and value not in MODES):
            raise ValueError("invalid_command")
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            setting = self.setting(db,camera)
            if key is not None:
                if issued is None or not now-20 <= issued <= now+3:
                    raise ValueError("expired_command")
                if action=="arm_mode" and issued+0.001 < setting["changed"]:
                    return False
                if action=="siren_test" and issued+0.001 < setting["last_stop"]:
                    return False
                db.execute("DELETE FROM seen_commands WHERE issued<?",(now-120,))
                if not db.execute("INSERT OR IGNORE INTO seen_commands VALUES (?,?,?)",(camera,key,issued)).rowcount:
                    return False
            if action == "arm_mode" and value != setting["mode"]:
                self.silence_tx(db,camera,now)
                if value=="disarmed":
                    db.execute("UPDATE scene_settings SET issue=?,changed=? WHERE camera=?",("",now,camera))
                db.execute("UPDATE modes SET mode=?,changed=? WHERE camera=?", (value,now,camera))
            if action == "silence":
                self.silence_tx(db,camera,now)
            if action == "siren_test":
                db.execute("UPDATE modes SET test_until=? WHERE camera=?", (now+3,camera))
        return True

    def silence(self, camera):
        self.operator(camera,"silence")

    def new_alarm(self, db, cam, root, inc, reason, evidence, idx, now, mode):
        delay = 1 if reason == "restricted_zone" else PRE[mode]
        ringing = now+delay
        if inc["stage"] == "pre":
            ringing = min(ringing,inc["ring_at"])
        db.execute("""UPDATE incidents SET stage='pre',reason=?,ring_at=?,end_at=?,evidence=?,idx=?
                      WHERE camera=? AND event=?""", (reason,ringing,ringing+HOLD,evidence,idx,cam,root))
        db.execute("UPDATE events SET triggered=?,expired=? WHERE camera=? AND event=?",
                   (now,ringing+HOLD,cam,root))
        self.queue(db,cam,root,"alarm",{"p2":"person","alarm":True,"reasons":[reason],
                   "index":idx,"evidence":evidence},now)

    def unresolved_pir(self,db,cam,inc,now,send,reason="unclassified_pir"):
        previous=db.execute("""SELECT 1 FROM deliveries d JOIN incidents i USING(camera,event)
                            WHERE d.camera=? AND d.kind='unclear_motion' AND i.end_at>=? LIMIT 1""",(cam,now-60)).fetchone()
        db.execute("UPDATE incidents SET stage='unclassified',reason=?,end_at=? WHERE camera=? AND event=?",
                   (reason,now,cam,inc["event"]))
        if send and not previous:
            self.queue(db,cam,inc["event"],"unclear_motion",{"p2":"uncertain","alarm":False,
                       "reasons":[reason],"index":inc["idx"],"evidence":inc["evidence"]},now)

    def advance(self, db, cam, now):
        mode = self.setting(db,cam)["mode"]
        for weak in db.execute("SELECT * FROM incidents WHERE camera=? AND stage='check' AND verify_at<=?",(cam,now)).fetchall():
            if weak["first_pets"]:
                db.execute("UPDATE incidents SET stage='pet_unchecked',end_at=? WHERE camera=? AND event=?",
                           (now,cam,weak["event"]))
            else:
                self.unresolved_pir(db,cam,weak,now,mode in ("away","night") and now<=weak["verify_at"]+5)
        for inc in db.execute("SELECT * FROM incidents WHERE camera=? AND stage='verify' AND verify_at<=?",(cam,now)).fetchall():
            if mode in ("away","night") and now <= inc["verify_at"]+5:
                self.new_alarm(db,cam,inc["event"],inc,"unverified_person",inc["evidence"],inc["idx"],now,mode)
            else:
                db.execute("UPDATE incidents SET stage='expired' WHERE camera=? AND event=?",(cam,inc["event"]))
        db.execute("UPDATE incidents SET stage='ring' WHERE camera=? AND stage='pre' AND ring_at<=?",(cam,now))
        db.execute("UPDATE incidents SET stage='done' WHERE camera=? AND stage='ring' AND end_at<=?",(cam,now))

    def decision(self, db, result, row, now):
        cam, event = row["camera"], row["event"]
        mode = self.setting(db,cam)["mode"]
        self.advance(db,cam,now)
        root = event
        if row["source"] == "retry":
            ticket = db.execute("SELECT parent FROM retries WHERE camera=? AND ticket=?",(cam,event)).fetchone()
            if not ticket:
                return
            root = ticket["parent"]
        source = db.execute("SELECT * FROM events WHERE camera=? AND event=?",(cam,root)).fetchone()
        if not source or not source["live"] or source["silenced"] or not 0<=now-source["first"]<=WINDOW:
            return
        inc = db.execute("SELECT * FROM incidents WHERE camera=? AND event=?",(cam,root)).fetchone()
        if not inc and source["triggered"]:
            return  # completed by the older software before migration
        if inc and inc["stage"] not in ("pre","verify","check"):
            return
        reason = candidate(result)
        shape = individual_box(result)
        single=None
        if shape and result.get("frame_hits",{}).get("person")==1 and not result.get("confirmed_labels"):
            frame=next(f for f in result["frames"] if any(d.get("label")=="person" for d in f.get("detections",())))
            single=result.get("inputs_sha256",{}).get(frame.get("file"))
        if inc and inc["stage"]=="check":
            if row["source"]!="retry" or not result["complete"]:
                return
            if single and inc["single_sha"] and single!=inc["single_sha"] and inc["shape"]:
                from watch import overlap
                if overlap(shape,json.loads(inc["shape"]))>=.40:
                    reason="unverified_person"
            if not reason:
                current_pets = set(result.get("confirmed_labels", ())) & {"dog", "cat"}
                first_pets = set((inc["first_pets"] or "").split(",")) - {""}
                matched_pet = (result["decision"] == "pet_only" and not oversized_pet(result)
                               and (not first_pets or first_pets & current_pets))
                known_person = (result["decision"] == "person"
                                and any(t.get("identity") == "known" for t in result["watch"]["tracks"]))
                if known_person or matched_pet:
                    db.execute("UPDATE incidents SET stage='cleared' WHERE camera=? AND event=?", (cam,root))
                else:
                    self.unresolved_pir(db,cam,inc,now,True,"pet_disagreement" if first_pets else "unclassified_pir")
                return
            # The additional burst now supports the ordinary person rules.
            db.execute("DELETE FROM incidents WHERE camera=? AND event=?",(cam,root))
            inc=None
        untracked_person = (result["decision"] == "person"
                            and not any(t.get("identity") == "known" for t in result["watch"]["tracks"]))
        if (not inc and not reason and source["source"]=="pir" and mode in ("away","night")
                and result["complete"] and (result["decision"] in ("uncertain","no_target","pet_only") or untracked_person)):
            pets = (sorted(set(result.get("confirmed_labels", ())) & {"dog", "cat"})
                    if result["decision"] == "pet_only" and not oversized_pet(result) else [])
            db.execute("""INSERT INTO incidents(camera,event,stage,reason,verify_at,evidence,idx,shape,single_sha,first_pets)
                       VALUES (?,?,'check',?,?,?,?,?,?,?)""",(cam,root,"verify_pet" if pets else "unclassified_pir",
                       now+VERIFY,event,1,json.dumps(shape) if shape else None,single,",".join(pets) or None))
            return
        if inc and inc["reason"] != "restricted_zone" and not reason and shape and inc["shape"] and result["complete"]:
            from watch import overlap
            person = result["watch"]["tracks"][0]
            if person["identity"] == "known" and overlap(shape,json.loads(inc["shape"])) >= .35:
                db.execute("UPDATE incidents SET stage='known' WHERE camera=? AND event=?", (cam,root))
                db.execute("UPDATE events SET expired=0 WHERE camera=? AND event=?", (cam,root))
                db.execute("UPDATE deliveries SET status='cancelled' WHERE camera=? AND event=? AND kind IN ('verify','alarm') AND status='pending'",(cam,root))
                self.queue(db,cam,root,"cancelled_known",{"p2":"person","alarm":False,"reasons":[],"index":None},now)
                return
        if not allowed(mode,reason):
            return
        idx = result["watch"].get("evidence_index") or next((f["index"] for f in result["frames"]
            if any(d.get("label")=="person" for d in f.get("detections",()))),1)
        if not inc:
            db.execute("""INSERT INTO incidents(camera,event,stage,reason,verify_at,shape,evidence,idx)
                          VALUES (?,?, 'verify',?,?,?,?,?)""",(cam,root,reason,now+VERIFY,
                          json.dumps(shape) if shape else None,event,idx))
            inc = db.execute("SELECT * FROM incidents WHERE camera=? AND event=?",(cam,root)).fetchone()
            if reason == "unverified_person":
                self.queue(db,cam,root,"verify",{"p2":"person","alarm":False,"reasons":[reason],
                           "index":idx,"evidence":event},now)
        if reason != "unverified_person" and (inc["stage"] == "verify" or reason == "restricted_zone" and inc["reason"] != reason):
            self.new_alarm(db,cam,root,inc,reason,event,idx,now,mode)

    def outputs(self, camera, *, request_retry=True):
        now = time.time()
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""INSERT INTO presence(camera,seen,has_polled) VALUES (?,?,1) ON CONFLICT(camera)
                          DO UPDATE SET seen=excluded.seen,offline=0,has_polled=1""",(camera,now))
            self.advance(db,camera,now)
            setting = self.setting(db,camera)
            manual = max(0,setting["test_until"]-now)
            light = siren = manual
            ticket = "-"
            rows = db.execute("""SELECT i.*,e.first,e.source FROM incidents i JOIN events e USING(camera,event)
                              WHERE i.camera=? AND i.stage IN ('check','verify','pre','ring') ORDER BY e.first""",(camera,)).fetchall()
            for inc in rows:
                if inc["stage"]!="check":
                    light = max(light,(inc["verify_at"] if inc["stage"]=="verify" else inc["end_at"])-now)
                if inc["stage"] == "ring" and inc["source"]=="pir":
                    siren = max(siren,inc["end_at"]-now)
                if not request_retry or ticket!="-" or inc["stage"]=="ring" or inc["reason"]=="restricted_zone" or now-inc["first"]>30:
                    continue
                prior = db.execute("""SELECT * FROM retries WHERE camera=? AND parent=? ORDER BY ordinal DESC LIMIT 1""",
                                   (camera,inc["event"])).fetchone()
                if prior and now-prior["issued"]<5:
                    started = db.execute("SELECT 1 FROM events WHERE camera=? AND event=?",(camera,prior["ticket"])).fetchone()
                    if not started:
                        ticket = prior["ticket"]
                elif not prior or (inc["stage"]!="check" and prior["ordinal"]<2 and (inc["stage"]=="pre" or now-inc["first"]>=max(2, VERIFY - 1))):
                    ticket = "r"+secrets.token_hex(10)
                    db.execute("INSERT INTO retries VALUES (?,?,?,?,?)",(camera,ticket,inc["event"],2 if prior else 1,now))
            return min(60000,int(light*1000)),min(60000,int(siren*1000)),ticket,setting["mode"],setting["revision"]

    def check_retry(self, db, camera, event, now):
        return db.execute("""SELECT 1 FROM retries t JOIN incidents i ON i.camera=t.camera AND i.event=t.parent
            JOIN events e ON e.camera=i.camera AND e.event=i.event WHERE t.camera=? AND t.ticket=?
            AND e.live=1 AND e.silenced=0 AND e.first>=? AND t.issued>=? AND i.stage IN ('check','verify','pre')""",
            (camera,event,now-30,now-12)).fetchone()

    def heartbeat(self, camera):
        with self.db() as db:
            r = db.execute("SELECT seen FROM presence WHERE camera=? AND has_polled=1", (camera,)).fetchone()
        return r[0] if r else None

    def tick(self):
        now = time.time()
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            for r in db.execute("SELECT DISTINCT camera FROM incidents WHERE stage IN ('check','pre','ring','verify')").fetchall():
                self.advance(db,r[0],now)
            for r in db.execute("SELECT camera FROM presence WHERE offline=0 AND seen<?",(now-30,)).fetchall():
                cam = r[0]
                db.execute("UPDATE presence SET offline=1 WHERE camera=?",(cam,))
                db.execute("INSERT INTO notices(camera,kind,at) VALUES (?,'camera_offline',?)",(cam,now))

    def dashboard(self,camera):
        rows = [r for r in self.recent() if r["camera"]==camera]
        with self.db() as db:
            setting = self.setting(db,camera)
            scene = db.execute("SELECT issue,changed,reference IS NOT NULL AS ready FROM scene_settings WHERE camera=?",(camera,)).fetchone()
            active = db.execute("""SELECT i.stage,i.reason,i.event,e.source FROM incidents i JOIN events e USING(camera,event)
                               WHERE i.camera=? AND i.stage IN ('check','verify','pre','ring')
                               ORDER BY CASE stage WHEN 'ring' THEN 0 WHEN 'pre' THEN 1 ELSE 2 END LIMIT 1""",(camera,)).fetchone()
        last = self.heartbeat(camera)
        return {"camera":camera,"mode":setting["mode"],"zone":self.zone_state(camera),
                "scene":dict(scene) if scene else {"issue":"","changed":0,"ready":0},"seen":last,"online":bool(last and time.time()-last<=30),
                "active":dict(active) if active else None,"events":rows[:20]}
