"use strict";
const crypto = require("crypto");
const fs = require("fs");
const http = require("http");
const pass = process.env.OV_DASH_PASSWORD || "";
const key = process.env.NODE_RED_KEY || "";
if (pass.length < 12 || key.length < 16) throw Error("Set OV_DASH_PASSWORD (12+ chars) and NODE_RED_KEY (16+ chars).");
const digest = s => crypto.createHash("sha256").update(s).digest();
const basic = "Basic " + Buffer.from((process.env.OV_DASH_USER || "chu_nha") + ":" + pass).toString("base64");
const expected = digest(basic);
function authenticated(req) {
    return crypto.timingSafeEqual(digest(req.headers.authorization || ""), expected);
}
function sameOrigin(req) {
    if (!req.headers.origin) return true;
    try { return new URL(req.headers.origin).host === req.headers.host; } catch { return false; }
}
function protect(req, res, next) {
    if (authenticated(req) && sameOrigin(req)) return next();
    res.setHeader("WWW-Authenticate",'Basic realm="Camera OV3660", charset="UTF-8"');
    res.statusCode = 401; res.end("Dang nhap de xem camera.");
}
function proxyStream(req, res) {
    const cam = process.env.CAMERA_ID || "cam01";
    const base = new URL(process.env.CAM_PC || "http://127.0.0.1:8000");
    const up = http.request({
        hostname: base.hostname, port: base.port || 80,
        path: "/bridge/stream?camera=" + encodeURIComponent(cam),
        method: "GET", headers: { "X-Node-Key": key }
    }, upRes => {
        if (upRes.statusCode !== 200) {
            res.statusCode = upRes.statusCode || 502;
            res.setHeader("Content-Type", "text/plain");
            res.end("Stream unavailable");
            upRes.resume();
            return;
        }
        res.statusCode = 200;
        res.setHeader("Content-Type", upRes.headers["content-type"] || "multipart/x-mixed-replace");
        res.setHeader("Cache-Control", "no-store");
        res.setHeader("X-Content-Type-Options", "nosniff");
        upRes.pipe(res);
    });
    up.on("error", () => { if (!res.headersSent) { res.statusCode = 502; res.end("Stream unreachable"); } });
    res.on("close", () => up.destroy());
    up.end();
}
function proxyBridge(req, res, targetPath) {
    const base = new URL(process.env.CAM_PC || "http://127.0.0.1:8000");
    const headers = { "X-Node-Key": key };
    if (req.headers["content-type"]) headers["Content-Type"] = req.headers["content-type"];
    if (req.headers["content-length"]) headers["Content-Length"] = req.headers["content-length"];
    const up = http.request({
        hostname: base.hostname, port: base.port || 80,
        path: targetPath, method: req.method, headers, timeout: 30000
    }, upRes => {
        res.statusCode = upRes.statusCode || 502;
        if (upRes.headers["content-type"]) res.setHeader("Content-Type", upRes.headers["content-type"]);
        res.setHeader("Cache-Control", "no-store");
        res.setHeader("X-Content-Type-Options", "nosniff");
        upRes.pipe(res);
    });
    up.on("timeout", () => up.destroy(new Error("timeout")));
    up.on("error", () => {
        if (!res.headersSent) {
            res.statusCode = 502;
            res.setHeader("Content-Type", "application/json; charset=utf-8");
            res.end(JSON.stringify({ error: "pc_unavailable", detail: "Chưa kết nối được máy chủ PC." }));
        }
    });
    res.on("close", () => { if (!res.writableEnded) up.destroy(); });
    if (req.method === "POST") {
        if (req._body && req.body !== undefined) {
            const buf = Buffer.isBuffer(req.body) ? req.body : Buffer.from(typeof req.body === "string" ? req.body : JSON.stringify(req.body));
            up.setHeader("Content-Length", buf.length);
            up.end(buf);
        } else {
            req.pipe(up);
        }
    } else {
        up.end();
    }
}
function httpMiddleware(req, res, next) {
    if (!authenticated(req) || !sameOrigin(req)) {
        res.setHeader("WWW-Authenticate",'Basic realm="Camera OV3660", charset="UTF-8"');
        res.statusCode = 401; res.end("Dang nhap de xem camera.");
        return;
    }
    const parsed = new URL(req.url || "/", "http://127.0.0.1");
    const pathname = parsed.pathname;
    const cam = process.env.CAMERA_ID || "cam01";
    if (req.method === "GET" && pathname === "/cam-stream") {
        proxyStream(req, res);
        return;
    }
    if (req.method === "GET" && pathname === "/cam-faces") {
        proxyBridge(req, res, "/bridge/faces?camera=" + encodeURIComponent(cam));
        return;
    }
    if (req.method === "GET" && pathname === "/cam-faces/avatar") {
        const name = parsed.searchParams.get("name") || "";
        proxyBridge(req, res, "/bridge/faces/avatar?camera=" + encodeURIComponent(cam) + "&name=" + encodeURIComponent(name));
        return;
    }
    if (req.method === "POST" && pathname === "/cam-faces") {
        proxyBridge(req, res, "/bridge/faces?camera=" + encodeURIComponent(cam));
        return;
    }
    if (req.method === "POST" && pathname === "/cam-faces/delete") {
        proxyBridge(req, res, "/bridge/faces/delete?camera=" + encodeURIComponent(cam));
        return;
    }
    next();
}
const tlsKey = process.env.OV_TLS_KEY, tlsCert = process.env.OV_TLS_CERT;
const host = process.env.OV_DASH_BIND || "127.0.0.1";
if (host !== "127.0.0.1" && !(tlsKey && tlsCert)) throw Error("LAN binding requires OV_TLS_KEY and OV_TLS_CERT, or use Tailscale Serve.");
module.exports = {
    uiHost: host, uiPort: Number(process.env.OV_DASH_PORT || 1880),
    flowFile: require("path").resolve(__dirname, "..", "node-red-flow.json"), disableEditor: true, httpAdminRoot: false,
    https: tlsKey && tlsCert ? {key:fs.readFileSync(tlsKey),cert:fs.readFileSync(tlsCert)} : undefined,
    credentialSecret: key, httpNodeMiddleware: httpMiddleware,
    dashboard: {
        middleware: protect,
        ioMiddleware: (socket,next) => authenticated(socket.request) && sameOrigin(socket.request)
            ? next() : next(new Error("unauthorized"))
    }
};
