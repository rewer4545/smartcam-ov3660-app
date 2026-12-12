"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const nodes = require("../integrations/node-red-flow.json");
const byId = new Map(nodes.map(n => [n.id,n]));
const fixture = new Map([["CAMERA_ID","cam01"],["NODE_RED_KEY","test-bridge-key-1234"]]);
function run(id,msg,env=fixture,flow=new Map(),context=new Map()) {
    return new Function("msg","env","flow","context",byId.get(id).func)(msg,env,flow,context);
}
test("The dashboard is wired to Mosquitto and the HTTP silence fallback", () => {
    assert.equal(byId.get("in").type,"mqtt in");
    assert.equal(byId.get("ev").type,"mqtt in");
    assert.equal(byId.get("out").type,"mqtt out");
    assert.equal(byId.get("stop-http").method,"POST");
    assert.deepEqual(byId.get("ui").wires,[["command"]]);
    assert.deepEqual(byId.get("command").wires,[["out"],["stop-http"]]);
    for (const wire of nodes.flatMap(n => (n.wires || []).flat())) assert.ok(byId.has(wire));
});
test("Mode is retained, siren actions are one-shot and silence has one id", () => {
    for (const action of ["arm_mode","silence","siren_test"]) {
        const [mqtt,http] = run("command",{_msgid:"test-unique-event",payload:{action,value:"home"}});
        const body = JSON.parse(mqtt.payload);
        assert.equal(mqtt.topic,"home/cam01/cmd/"+action);
        assert.equal(mqtt.retain,action==="arm_mode");
        assert.equal(mqtt.qos,1);
        assert.ok(Math.abs(body.at-Date.now()/1000)<1);
        if (action==="silence") {
            assert.deepEqual(JSON.parse(http.payload),body);
            assert.equal(http.headers["X-Node-Key"],fixture.get("NODE_RED_KEY"));
        } else assert.equal(http,null);
    }
});
test("An offline alert is generated once, and recovery rearms it", () => {
    const flow = new Map(), context = new Map([["start",Date.now()/1000-35]]);
    const env = new Map([["TELEGRAM_BOT_TOKEN","test"],["TELEGRAM_CHAT_ID","test-chat"]]);
    const notice=run("offline-check",{},env,flow,context);
    assert.equal(notice.payload.chat_id,"test-chat");
    assert.equal(run("offline-check",{},env,flow,context),null);
    run("check",{statusCode:200,payload:{camera:"cam01"}},env,flow,context);
    assert.equal(run("offline-check",{},env,flow,context),null);
    flow.set("pcAt",Date.now()/1000-35);
    assert.ok(run("offline-check",{},env,flow,context));
});
test("The dashboard requires login for the page, live socket and JPEG route", () => {
    process.env.OV_DASH_USER="owner";
    process.env.OV_DASH_PASSWORD="local-test-password";
    process.env.NODE_RED_KEY=fixture.get("NODE_RED_KEY");
    process.env.OV_DASH_BIND="127.0.0.1";
    const cfg=require("../integrations/phone/settings.js");
    const auth="Basic "+Buffer.from("owner:local-test-password").toString("base64");
    const req={headers:{host:"localhost",authorization:auth}};
    let allowed=false;
    cfg.dashboard.ioMiddleware({request:req},err=>{allowed=!err;});
    assert.equal(allowed,true);
    cfg.dashboard.ioMiddleware({request:{headers:{host:"localhost"}}},err=>{allowed=!err;});
    assert.equal(allowed,false);
    const res={setHeader(){},end(){}};
    cfg.httpNodeMiddleware({headers:{}},res,()=>assert.fail());
    assert.equal(res.statusCode,401);
    assert.equal(byId.get("photo-in").type,"http in");
    const [msg] = run("photo-route",{req:{params:{event:"event1"}}});
    assert.equal(msg.headers["X-Node-Key"],fixture.get("NODE_RED_KEY"));
    assert.match(msg.url,/\/bridge\/photo\?camera=cam01&event=event1$/);
});
test("Familiar-faces routes on mobile require auth and UI exposes faces tab", () => {
    process.env.OV_DASH_USER="owner";
    process.env.OV_DASH_PASSWORD="local-test-password";
    process.env.NODE_RED_KEY=fixture.get("NODE_RED_KEY");
    process.env.OV_DASH_BIND="127.0.0.1";
    const cfg=require("../integrations/phone/settings.js");
    for (const url of ["/cam-faces","/cam-faces/delete","/cam-faces/avatar?name=An"]) {
        const res={setHeader(){},end(){}};
        cfg.httpNodeMiddleware({method:"GET",url,headers:{}},res,()=>assert.fail());
        assert.equal(res.statusCode,401);
    }
    for (const id of ["stream-in","faces-get-in","faces-avatar-in","faces-post-in","faces-del-in"]) {
        assert.equal(byId.get(id).type,"http in");
    }
    const uiFormat=byId.get("ui").format;
    assert.match(uiFormat,/\/cam-faces/);
    assert.match(uiFormat,/Người quen/);
});
