"""Read-only observations for the local operator console."""
import shutil
import time
from urllib.parse import urlencode


def last_saved_photo(store, camera):
    with store.db() as db:
        rows = db.execute("""SELECT event,source,last_jpeg,jpeg_at FROM events WHERE camera=?
            ORDER BY COALESCE(jpeg_at,first) DESC""", (camera,))
        for row in rows:
            folder = store.output / camera / row["event"]
            if not folder.resolve().is_relative_to(store.output.resolve()):
                continue
            # Existing installations may have captured bursts before last_jpeg was recorded.
            candidates = [folder / row["last_jpeg"]] if row["last_jpeg"] else []
            for scan in (False, True):
                if scan:
                    candidates = list(folder.glob("[0-9][0-9].jpg"))
                valid = []
                for file in candidates:
                    try:
                        if not file.is_symlink() and file.is_file():
                            valid.append((file.stat().st_mtime, file.name))
                    except FileNotFoundError:
                        continue
                if valid:
                    at, name = max(valid)
                    return {"at": at, "source": row["source"],
                            "name": row["event"] + "/" + name,
                            "url": f"/files/{camera}/{row['event']}/{name}"}
    return None


def observations(server, camera):
    store = server.control
    seen = store.heartbeat(camera)
    photo = last_saved_photo(store, camera)
    scene = getattr(server, "scene", None)
    live = scene.preview_with_time(camera) if scene else None
    if live and (not photo or live[2] >= photo["at"]):
        photo = {"at": live[2], "source": "probe", "name": "JPEG định kỳ",
                 "url": "/console/preview?" + urlencode({"camera": camera})}
    analyzer = getattr(getattr(server, "p2_worker", None), "analyzer", None)
    faces = getattr(getattr(analyzer, "watch", None), "faces", None)
    models = {"YOLOX-S": getattr(getattr(analyzer, "detector", None), "net", None) is not None,
              "YuNet": getattr(faces, "detector", None) is not None,
              "SFace": getattr(faces, "encoder", None) is not None}
    link = getattr(server, "mqtt_link", None)
    try:
        free = shutil.disk_usage(store.output).free
    except OSError:
        free = None
    return {"camera": camera, "seen": seen, "online": seen is not None and time.time()-seen <= 30,
            "photo": photo, "models": models, "disk_free": free, "telegram": "telegram" in store.channels,
            "mqtt": ("connected" if link.client.is_connected() else "disconnected") if link else "disabled"}
