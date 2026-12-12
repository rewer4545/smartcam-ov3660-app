"""Guard timers and opt-in retention, independently of network notification latency."""
import os
import threading
import time

class Maintenance:
    def __init__(self, store, mqtt=None):
        self.store = store
        self.mqtt = mqtt
        self.stop_flag = threading.Event()
        self.thread = threading.Thread(target=self.run,name="guard-timers")
        self.days = int(os.getenv("CAPTURE_KEEP_DAYS","30"))
        self.limit = float(os.getenv("CAPTURE_MAX_GB","10"))*1024**3
        if self.days < 1 or self.limit <= 0:
            raise ValueError("Invalid retention limits")

    def start(self):
        # Include the configured camera if its very first heartbeat never arrives.
        with self.store.db() as db:
            db.execute("INSERT OR IGNORE INTO presence(camera,seen,has_polled) VALUES (?,?,0)",
                       (os.getenv("CAMERA_ID","cam01"),time.time()))
        self.thread.start()

    def stop(self):
        self.stop_flag.set()
        self.thread.join()

    def run(self):
        next_health = next_purge = 0
        while not self.stop_flag.wait(.2):
            try:
                self.store.tick()
                now = time.monotonic()
                if self.mqtt and now>=next_health:
                    self.mqtt.update()
                    next_health=now+1
                if os.getenv("CAPTURE_RETENTION") == "1" and now>=next_purge:
                    next_purge=now+3600
                    threading.Thread(target=self.purge,daemon=True,name="capture-retention").start()
            except Exception as exc:
                print("Guard maintenance:",type(exc).__name__,flush=True)

    @staticmethod
    def app_files(path):
        files=list(path.iterdir())
        for child in files:
            name=child.name
            known=name in ("analysis.json","ket_qua.html") or (len(name)==6 and name[:2].isdigit() and name.endswith(".jpg"))
            if not known or child.is_symlink() or not child.is_file():
                return None
        return files

    def purge(self):
        root = self.store.output.resolve()
        now = time.time()
        candidates = []
        with self.store.db() as db:
            rows=db.execute("SELECT camera,event,first FROM events ORDER BY first").fetchall()
        for row in rows:
            path=root/row["camera"]/row["event"]
            if not path.is_dir() or path.is_symlink() or path.parent.is_symlink() or path.resolve().parent.parent!=root:
                continue
            try:
                files=self.app_files(path)
                if files is None:
                    continue
                size=sum(p.stat().st_size for p in files)
                last=max([row["first"],*(p.stat().st_mtime for p in files)])
                candidates.append((last,size,path,row))
            except FileNotFoundError:
                continue
        total=sum(x[1] for x in candidates)
        for last,size,path,row in sorted(candidates,key=lambda x:x[0]):
            if now-last<3600 or (now-last<self.days*86400 and total<=self.limit):
                continue
            # Only complete application-owned event directories, outside the live/retry window.
            if not (path/"analysis.json").is_file():
                continue
            with self.store.registration_lock, self.store.db() as db:
                keys=(row["camera"],row["event"])
                if db.execute("SELECT 1 FROM deliveries WHERE camera=? AND event=? AND status IN ('sending','pending')",keys).fetchone():
                    continue
                # Recheck the directory under the uploader lock before removing files.
                if path.is_symlink() or path.parent.is_symlink():
                    continue
                files=self.app_files(path)
                if files is None or any(p.stat().st_mtime>now-3600 for p in files):
                    continue
                for child in files:
                    child.unlink()
                try:
                    path.rmdir()
                except OSError:
                    continue
                for table in ("deliveries","incidents","events"):
                    db.execute("DELETE FROM "+table+" WHERE camera=? AND event=?",keys)
                db.execute("DELETE FROM retries WHERE camera=? AND (parent=? OR ticket=?)",(*keys,keys[1]))
                total-=size
