"""MQTT operator channel. The authoritative modes, leases and retry tickets stay on the PC."""
import json
import os
import re
import time

def mqtt_command(store,camera,action,data,retained=False):
    if not isinstance(data,dict) or not re.fullmatch(r"[A-Za-z0-9_-]{1,48}", camera):
        raise ValueError("invalid command")
    if action!="arm_mode" and retained:
        raise ValueError("retained one-shot")
    key = data.get("id")
    issued = data.get("at")
    if not isinstance(key,str) or not re.fullmatch(r"[0-9A-Za-z_-]{8,64}",key) or type(issued) not in (float,int):
        raise ValueError("invalid command metadata")
    return store.operator(camera,action,data.get("value"),key,issued)

def event_identity(row):
    """Classify an event row into stranger / known / unverified plus any matched familiar names."""
    report = row.get("report") or {}
    tracks = report.get("tracks") or []
    reasons = list(report.get("reasons") or [])
    stage = row.get("stage")
    reason = row.get("reason")
    names = []
    for t in tracks:
        if t.get("identity") == "known" and t.get("name") and t["name"] not in names:
            names.append(t["name"])
    has_unknown = (
        reason == "unknown_person"
        or "unknown_person" in reasons
        or any(t.get("identity") == "unknown" for t in tracks)
    )
    has_known = (stage == "known") or bool(names) or any(t.get("identity") == "known" for t in tracks)
    if has_unknown:
        ident = "stranger"
    elif has_known and reason != "unverified_person":
        ident = "known"
    elif reason == "unverified_person" or report.get("p2") == "person" or bool(tracks):
        ident = "unverified"
    else:
        ident = None
    return ident, names, reasons


def brief(store, camera):
    snap = store.dashboard(camera)
    events = []
    for row in snap["events"]:
        report = row["report"] or {}
        ident, names, reasons = event_identity(row)
        events.append({
            "id": row["event"], "source": row["source"], "at": row["at"], "label": report.get("p2"),
            "stage": row["stage"], "reason": row["reason"], "photo": report.get("preview"),
            "identity": ident, "known_names": names, "reasons": reasons,
        })
    snap["events"] = events
    return snap

class MqttLink:
    def __init__(self, store):
        import paho.mqtt.client as mqtt
        self.store = store
        self.camera = os.getenv("CAMERA_ID","cam01")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,48}", self.camera):
            raise ValueError("Invalid CAMERA_ID")
        self.base = "home/"+self.camera+"/"
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,"ov-pc-"+self.camera)
        user,pwd = os.getenv("MQTT_USER"),os.getenv("MQTT_PASSWORD")
        if not user or not pwd:
            raise ValueError("Set MQTT_USER and MQTT_PASSWORD for the PC.")
        self.client.username_pw_set(user,pwd)
        self.client.will_set(self.base+"status/server","offline",qos=1,retain=True)
        self.client.on_connect = self.connected
        self.client.on_message = self.message
        self.client.reconnect_delay_set(1,12)

    def start(self):
        self.client.connect_async(os.environ["MQTT_HOST"],int(os.getenv("MQTT_PORT","1883")),10)
        self.client.loop_start()

    def stop(self):
        if self.client.is_connected():
            self.client.publish(self.base+"status/server","offline",1,True)
        self.client.disconnect()
        self.client.loop_stop()

    def connected(self, client, userdata, flags, code, properties):
        if not code.is_failure:
            client.subscribe([(self.base+"cmd/"+a,1) for a in ("arm_mode","silence","siren_test")])
            client.publish(self.base+"status/server","online",1,True)
            self.update()

    def message(self, client, userdata, msg):
        try:
            if len(msg.payload)>2048:
                return
            data = json.loads(msg.payload)
            mqtt_command(self.store,self.camera,msg.topic.rsplit("/",1)[1],data,msg.retain)
            client.publish(self.base+"cmd/refresh","1",qos=0,retain=False)
            self.update()
        except (ValueError,TypeError,UnicodeError) as exc:
            print("MQTT command ignored:",type(exc).__name__,flush=True)

    def update(self):
        if self.client.is_connected():
            state = brief(self.store,self.camera)
            state["server_time"] = time.time()
            self.client.publish(self.base+"status/health",json.dumps(state,ensure_ascii=False),qos=0,retain=True)

    def event(self, camera, event, kind, summary):
        if not self.client.is_connected():
            raise OSError("Broker offline")
        topic = "home/"+camera+"/event/"+("detection" if kind in ("observation","unclear_motion") else "alarm")
        data = {"id":camera+"/"+event+"/"+kind,"camera":camera,"event":event,"kind":kind,
                "label":summary["p2"],"alarm":bool(summary.get("alarm")),"reasons":summary["reasons"],"image":summary.get("index")}
        delivery = self.client.publish(topic,json.dumps(data),qos=1)
        delivery.wait_for_publish(timeout=2)
        if not delivery.is_published():
            raise OSError("No broker acknowledgement")
