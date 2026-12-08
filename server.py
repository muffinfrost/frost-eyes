"""frost-eyes：在 AI 聊天里弹出相机小窗，倒数三秒拍照；照片只保存在你自己的服务器上。

只用标准库。手写 MCP（streamable HTTP，直接回 JSON），不用 FastMCP。
环境变量（也可写在同目录 .env）：EYE_PORT、EYE_BIND、EYE_BASE_PATH、EYE_PATH_TOKEN、EYE_UPLOAD_KEY、EYE_PUBLIC、EYE_DIR
"""
import base64, datetime as dt, json, os, re, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def load_env(path: Path) -> None:
    """Load KEY=VALUE lines from a .env file into os.environ (no overwrite)."""
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key = key.strip()
        val = val.strip().strip("'").strip('"')
        if key and key not in os.environ:
            os.environ[key] = val


load_env(ROOT / ".env")

PORT = int(os.environ.get("EYE_PORT", "8791"))
BIND = os.environ.get("EYE_BIND", "127.0.0.1")
TOKEN = os.environ["EYE_PATH_TOKEN"]
KEY = os.environ["EYE_UPLOAD_KEY"]
PUBLIC = os.environ.get("EYE_PUBLIC", "https://mcp.example.com").rstrip("/")
BASE = os.environ.get("EYE_BASE_PATH", "/eye").rstrip("/") or "/eye"
DIR = Path(os.environ.get("EYE_DIR", str(ROOT / "photos")))
if not DIR.is_absolute():
    DIR = (ROOT / DIR).resolve()
DIR.mkdir(parents=True, exist_ok=True)
CST = dt.timezone(dt.timedelta(hours=8))
UI_URI = "ui://eye/camera.html"
UPLOAD_URL = f"{PUBLIC}{BASE}/upload?k={KEY}"
MAX_BYTES = 8 * 1024 * 1024
lock = threading.Lock()

HTML = r"""<!doctype html>
<html lang="zh"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<style>
:root{--bg:transparent;--card:#ffffff;--ink:#1c1c1e;--soft:#8e8e93;--line:#e5e5ea;--accent:#8e6fd6}
@media (prefers-color-scheme:dark){:root{--bg:transparent;--card:#1c1c1e;--ink:#f2f2f7;--soft:#8e8e93;--line:#38383a;--accent:#b39ae8}}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
html,body{margin:0;background:var(--bg);color:var(--ink);font:13px/1.4 -apple-system,BlinkMacSystemFont,"SF Pro Text","PingFang SC",sans-serif}
.w{display:flex;justify-content:center;padding:12px}
.card{width:244px;background:var(--card);border-radius:28px;padding:12px 12px 14px;box-shadow:0 1px 2px #0000000d,0 8px 24px #0000000f}
.frame{position:relative;width:220px;height:220px;border-radius:20px;overflow:hidden;background:#000}
video,canvas{width:100%;height:100%;object-fit:cover;display:block}
[hidden]{display:none!important}
.bar .txt[hidden]{display:block!important;visibility:hidden}
.cd{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;font-size:64px;font-weight:200;color:#fff;text-shadow:0 1px 8px #0006;pointer-events:none}
.flash{position:absolute;inset:0;background:#fff;opacity:0;transition:opacity .3s;pointer-events:none}
.badge{position:absolute;left:50%;bottom:10px;transform:translateX(-50%);padding:4px 10px;border-radius:999px;background:#0000004d;-webkit-backdrop-filter:blur(12px);backdrop-filter:blur(12px);color:#fff;font-size:11px;white-space:nowrap}
.flip{position:absolute;top:8px;right:8px;z-index:2;border:0;border-radius:999px;padding:4px 10px;background:#0000004d;-webkit-backdrop-filter:blur(12px);backdrop-filter:blur(12px);color:#fff;font:inherit;font-size:11px;cursor:pointer}
.flip:disabled{opacity:.35}
.bar{display:grid;grid-template-columns:1fr auto 1fr;align-items:center;margin-top:12px}
.txt{border:0;background:none;padding:6px 2px;font:inherit;color:var(--soft);cursor:pointer;justify-self:start}
.txt.r{justify-self:end;color:var(--accent)}
.shutter{width:48px;height:48px;border-radius:50%;border:3px solid var(--line);background:none;padding:3px;cursor:pointer}
.shutter i{display:block;width:100%;height:100%;border-radius:50%;background:var(--accent);transition:transform .15s}
.shutter:active i{transform:scale(.88)}
.shutter:disabled{opacity:.35}
</style></head><body><div class="w"><div class="card">
<div class="frame"><video id="v" playsinline muted autoplay></video><canvas id="p" hidden></canvas><div class="cd" id="cd"></div><div class="flash" id="f"></div><div class="badge" id="st">想看你</div><button class="flip" id="flip" type="button" hidden>翻转</button></div>
<div class="bar"><button class="txt" id="no">不给看</button><button class="shutter" id="shot" aria-label="拍"><i></i></button><button class="txt r" id="again" hidden>再拍</button></div>
</div></div>
<script>
const UPLOAD = "__UPLOAD__";
const $ = id => document.getElementById(id);
let rid = 1, stream = null, timer = null, facing = "environment", busy = false;
const pending = {};
function rpc(method, params){ const id = rid++; parent.postMessage({jsonrpc:"2.0", id, method, params}, "*");
  return new Promise(r => { pending[id] = r; setTimeout(() => { if (pending[id]) { delete pending[id]; r(null); } }, 4000); }); }
function note(method, params){ parent.postMessage({jsonrpc:"2.0", method, params}, "*"); }
window.addEventListener("message", e => { const m = e.data; if (m && m.id && pending[m.id]) { pending[m.id](m); delete pending[m.id]; } });
function tell(text){ rpc("ui/update-model-context", {content:[{type:"text", text}]}); }
function size(){ note("ui/notifications/size-changed", {width: document.body.scrollWidth, height: document.body.scrollHeight}); }
new ResizeObserver(size).observe(document.body);
const st = t => { $("st").hidden = !t; $("st").textContent = t || ""; };

function stopTracks(s){ if (s) s.getTracks().forEach(t => { try { t.stop(); } catch (e) {} }); }
function applyMirror(){ $("v").style.transform = (facing === "user") ? "scaleX(-1)" : "none"; }
function constraints(mode){ return {video:{facingMode: mode, width:{ideal:1280}, height:{ideal:1280}}, audio:false}; }
async function startStream(mode){ return await navigator.mediaDevices.getUserMedia(constraints(mode)); }
function setLiveUi(on){
  $("p").hidden = on; $("v").hidden = !on;
  $("shot").disabled = !on; $("no").hidden = !on; $("again").hidden = on;
  $("flip").hidden = !on; $("flip").disabled = !on;
}

async function open(){
  if (busy) return;
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    st("这里开不了相机"); tell("相机小窗：没有 getUserMedia，平台没给摄像头权限。"); return; }
  busy = true; $("flip").disabled = true; $("shot").disabled = true;
  try {
    const s = await startStream(facing);
    stopTracks(stream); stream = s;
    applyMirror();
    $("v").srcObject = stream;
    setLiveUi(true);
    countdown();
  } catch (err) {
    st("相机没打开"); tell("相机小窗：相机没打开，" + err.name + "：" + err.message);
    $("again").hidden = false; $("flip").hidden = true;
  } finally { busy = false; if (stream) { $("flip").disabled = false; $("shot").disabled = false; } }
}
function countdown(){
  let n = 3; st("看镜头"); $("cd").textContent = n;
  clearInterval(timer);
  timer = setInterval(() => { n--; if (n > 0) $("cd").textContent = n; else { clearInterval(timer); $("cd").textContent = ""; snap(); } }, 1000);
}
function stop(){ clearInterval(timer); $("cd").textContent = ""; stopTracks(stream); stream = null; $("v").srcObject = null; $("flip").hidden = true; }
async function snap(){
  if (busy) return;
  clearInterval(timer); $("cd").textContent = "";
  const v = $("v"); if (!v.videoWidth) { st("画面还没出来"); return; }
  busy = true; $("flip").disabled = true; $("shot").disabled = true;
  const side = Math.min(v.videoWidth, v.videoHeight), out = Math.min(side, 1080);
  const sx = (v.videoWidth - side) / 2, sy = (v.videoHeight - side) / 2;
  const c = $("p"); c.width = out; c.height = out;
  const g = c.getContext("2d");
  if (facing === "user") { g.translate(out, 0); g.scale(-1, 1); }
  g.drawImage(v, sx, sy, side, side, 0, 0, out, out);
  $("f").style.opacity = 1; setTimeout(() => $("f").style.opacity = 0, 120);
  const blob = await new Promise(r => c.toBlob(r, "image/jpeg", 0.88));
  $("p").hidden = false; $("v").hidden = true;
  stop(); $("shot").disabled = true; $("no").hidden = true; $("again").hidden = false; $("flip").hidden = true; st("在送过去");
  busy = false;
  try {
    const res = await fetch(UPLOAD, {method:"POST", headers:{"Content-Type":"image/jpeg"}, body: blob});
    const j = await res.json(); if (!res.ok) throw new Error(j.error || res.status);
    st("收到了"); tell("用户刚在相机小窗拍了一张照片，photo_id=" + j.photo_id + "。用 latest_photo 查看，看完先回应照片。");
  } catch (err) { st("没送到"); tell("相机小窗：拍到了但上传失败，" + err.message); }
}
async function flip(){
  if (busy || !stream) return;
  busy = true; $("flip").disabled = true; $("shot").disabled = true;
  const prev = facing, next = facing === "user" ? "environment" : "user";
  clearInterval(timer); $("cd").textContent = "";
  const old = stream; stream = null; stopTracks(old); $("v").srcObject = null;
  try {
    const s = await startStream(next);
    stream = s; facing = next; applyMirror(); $("v").srcObject = stream;
    st("已翻转"); countdown();
  } catch (err) {
    try {
      facing = prev; const s = await startStream(prev);
      stream = s; applyMirror(); $("v").srcObject = stream;
      st("翻转失败，已回到原来的镜头"); tell("相机小窗：翻转失败，已回到原来的镜头。" + err.name + "：" + err.message);
      countdown();
    } catch (e2) {
      facing = prev; applyMirror();
      st("翻转失败，相机没打开"); tell("相机小窗：翻转失败，" + err.name + "：" + err.message);
      $("shot").disabled = true; $("no").hidden = true; $("again").hidden = false; $("flip").hidden = true;
    }
  } finally {
    busy = false;
    if (stream) { $("flip").disabled = false; $("shot").disabled = false; }
  }
}
$("shot").onclick = snap;
$("again").onclick = open;
$("flip").onclick = flip;
$("no").onclick = () => { if (busy) return; stop(); $("shot").disabled = true; $("no").hidden = true; $("again").hidden = false; $("flip").hidden = true; st("好，不看"); tell("用户在相机小窗点了不给看。"); };

(async () => {
  await rpc("ui/initialize", {protocolVersion:"2025-06-18", appInfo:{name:"frost-eye", version:"1.1"}, appCapabilities:{}});
  note("ui/notifications/initialized", {});
  size(); open();
})();
</script></body></html>"""

UI_META = {"ui": {"csp": {"connectDomains": [PUBLIC]}, "permissions": {"camera": {}}, "prefersBorder": True}}

TOOLS = [
    {"name": "camera",
     "description": "在聊天里打开相机小窗，倒数三秒拍一张。想看对方、对方说想给你看时调用。"
                    "对方点了才会开摄像头，可以随时点“不给看”。对方拍完会悄悄告诉你 photo_id，然后用 latest_photo 看。",
     "inputSchema": {"type": "object", "properties": {}},
     "_meta": {"ui": {"resourceUri": UI_URI}, "ui/resourceUri": UI_URI}},
    {"name": "latest_photo",
     "description": "看用户最近在相机小窗里拍的照片。count 默认 1，最多 4。",
     "inputSchema": {"type": "object", "properties": {"count": {"type": "integer", "default": 1}}}},
    {"name": "get_photo",
     "description": "按 photo_id 看一张照片。",
     "inputSchema": {"type": "object", "properties": {"photo_id": {"type": "string"}}, "required": ["photo_id"]}},
    {"name": "list_photos",
     "description": "列出照片（id 和拍摄时间，北京时间），不带图。count 默认 20。",
     "inputSchema": {"type": "object", "properties": {"count": {"type": "integer", "default": 20}}}},
]


def photos():
    return sorted(DIR.glob("*.jpg"), reverse=True)


def when(pid):
    try:
        return dt.datetime.strptime(pid[:15], "%Y%m%d-%H%M%S").strftime("%m-%d %H:%M:%S")
    except ValueError:
        return pid


def image_blocks(paths):
    out = []
    for p in paths:
        out.append({"type": "text", "text": f"photo_id={p.stem}，北京时间 {when(p.stem)}"})
        out.append({"type": "image", "mimeType": "image/jpeg", "data": base64.b64encode(p.read_bytes()).decode()})
    return out


def call_tool(name, args):
    if name == "camera":
        return {"content": [{"type": "text", "text": "相机小窗已打开。对方拍完会悄悄告诉你 photo_id；没看到就调用 latest_photo。"}],
                "structuredContent": {"upload_url": UPLOAD_URL}}
    if name == "latest_photo":
        try:
            n = int(args.get("count") or 1)
        except (TypeError, ValueError):
            n = 1
        n = max(1, min(n, 4))
        ps = photos()[:n]
        if not ps:
            return {"content": [{"type": "text", "text": "还没有照片。"}]}
        return {"content": image_blocks(ps)}
    if name == "get_photo":
        pid = str(args.get("photo_id", ""))
        p = DIR / f"{pid}.jpg"
        if not re.fullmatch(r"[0-9]{8}-[0-9]{6}(-[0-9]+)?", pid) or not p.exists():
            return {"content": [{"type": "text", "text": f"没有 {pid} 这张。"}], "isError": True}
        return {"content": image_blocks([p])}
    if name == "list_photos":
        try:
            n = int(args.get("count") or 20)
        except (TypeError, ValueError):
            n = 20
        n = max(1, min(n, 200))
        ps = photos()
        lines = [f"{p.stem}  {when(p.stem)}" for p in ps[:n]]
        return {"content": [{"type": "text", "text": f"共 {len(ps)} 张\n" + "\n".join(lines) if ps else "还没有照片。"}]}
    raise KeyError(name)


def handle(msg):
    method, mid, params = msg.get("method"), msg.get("id"), msg.get("params") or {}
    if mid is None:
        return None
    try:
        if method == "initialize":
            ver = params.get("protocolVersion") or "2025-06-18"
            res = {"protocolVersion": ver, "capabilities": {"tools": {}, "resources": {}},
                   "serverInfo": {"name": "frost-eye", "version": "1.0"}}
        elif method == "ping":
            res = {}
        elif method == "tools/list":
            res = {"tools": TOOLS}
        elif method == "tools/call":
            res = call_tool(params.get("name"), params.get("arguments") or {})
        elif method == "resources/list":
            res = {"resources": [{"uri": UI_URI, "name": "相机小窗", "mimeType": "text/html;profile=mcp-app", "_meta": UI_META}]}
        elif method == "resources/read":
            if params.get("uri") != UI_URI:
                return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32002, "message": "没有这个资源"}}
            res = {"contents": [{"uri": UI_URI, "mimeType": "text/html;profile=mcp-app",
                                 "text": HTML.replace("__UPLOAD__", UPLOAD_URL), "_meta": UI_META}]}
        elif method in ("resources/templates/list", "prompts/list"):
            res = {"resourceTemplates": []} if method.startswith("resources") else {"prompts": []}
        else:
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"不认识 {method}"}}
    except KeyError as e:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32602, "message": f"没有这个工具 {e}"}}
    return {"jsonrpc": "2.0", "id": mid, "result": res}


class H(BaseHTTPRequestHandler):
    def log_message(self, fmt, *a):
        print(fmt % a, flush=True)

    def send(self, code, body=None, cors=False):
        data = b"" if body is None else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        if cors:
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
        if body is not None:
            self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def path_only(self):
        return self.path.split("?", 1)[0]

    def do_OPTIONS(self):
        self.send(204, cors=True)

    def do_GET(self):
        if self.path_only() == f"{BASE}/health":
            return self.send(200, {"ok": True, "photos": len(photos())})
        self.send(405, {"error": "只收 POST"})

    def do_DELETE(self):
        self.send(405, {"error": "不用"})

    def do_POST(self):
        p = self.path_only()
        n = int(self.headers.get("Content-Length") or 0)
        if p == f"{BASE}/upload":
            if f"k={KEY}" not in self.path.split("?", 1)[-1].split("&"):
                return self.send(403, {"error": "钥匙不对"}, cors=True)
            if not 0 < n <= MAX_BYTES:
                return self.send(413, {"error": "太大或是空的"}, cors=True)
            data = self.rfile.read(n)
            if data[:3] != b"\xff\xd8\xff":
                return self.send(400, {"error": "不是 jpg"}, cors=True)
            with lock:
                pid = dt.datetime.now(CST).strftime("%Y%m%d-%H%M%S")
                i, base = 1, pid
                while (DIR / f"{pid}.jpg").exists():
                    i += 1
                    pid = f"{base}-{i}"
                (DIR / f"{pid}.jpg").write_bytes(data)
            print(f"收到照片 {pid} {len(data)} 字节", flush=True)
            return self.send(200, {"photo_id": pid}, cors=True)
        if p != f"{BASE}/{TOKEN}/mcp":
            return self.send(404, {"error": "没有"})
        try:
            msg = json.loads(self.rfile.read(n) or b"null")
        except ValueError:
            return self.send(400, {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "不是 JSON"}})
        if isinstance(msg, list):
            out = [r for r in (handle(m) for m in msg) if r]
            return self.send(200, out) if out else self.send(202)
        r = handle(msg)
        return self.send(200, r) if r else self.send(202)


if __name__ == "__main__":
    print(f"frost-eyes listening on {BIND}:{PORT}{BASE}，photos in {DIR}", flush=True)
    ThreadingHTTPServer((BIND, PORT), H).serve_forever()
