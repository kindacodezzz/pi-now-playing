"""Phone control page served by the Pi with the stdlib HTTP server."""
from __future__ import annotations

import json
import logging
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable, Optional

log = logging.getLogger("now_playing.web")

PAGE = """<!doctype html>
<html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="apple-mobile-web-app-capable" content="yes">
<title>Pi Now-Playing</title>
<style>
:root{color-scheme:dark}
body{margin:0;font:18px/1.3 -apple-system,sans-serif;background:#111;color:#eee}
main{max-width:28rem;margin:0 auto;padding:16px}
h1{font-size:22px;margin:8px 0 16px}
label{display:block;margin:14px 0 6px;color:#bbb}
select,button{width:100%;min-height:48px;font-size:18px;border-radius:10px;border:0}
select{background:#222;color:#eee;padding:0 12px}
button{margin-top:12px;background:#2d6cdf;color:#fff}
button.off{background:#444}
.row{display:flex;align-items:center;justify-content:space-between;min-height:48px}
input{width:28px;height:28px}
#hint{color:#8c8;min-height:1.3em}
</style></head><body><main>
<h1>Pi Now-Playing</h1>
<div class="row"><span>Display</span><input id="display" type="checkbox"></div>
<label>Clock delay</label><select id="clock_after"></select>
<label>Clock style</label><select id="clock_style"></select>
<label>Clock format</label><select id="clock_format"></select>
<div class="row"><span>Paused counts toward clock</span><input id="paused_idle" type="checkbox"></div>
<label>Layout</label><select id="layout"></select>
<label>Bar update</label><select id="update_seconds"></select>
<div class="row"><span>Lyrics</span><input id="lyrics" type="checkbox"></div>
<label>Lyrics timing</label><select id="lyrics_lead_ms"></select>
<div class="row"><span>Bluetooth receiver</span><input id="bluetooth" type="checkbox"></div>
<p id="hint"></p>
</main>
<script>
const opts={
 clock_after:[[30,"30 seconds"],[60,"1 minute"],[120,"2 minutes"],[300,"5 minutes"],[600,"10 minutes"],[0,"Off"]],
 clock_style:[["split","Side by side"],["big","Big time"]],
 clock_format:[[12,"12-hour"],[24,"24-hour"]],
 layout:[["side","Bar under artist"],["bottom","Bottom bar"],["off","No bar"]],
 update_seconds:[[1,"Every 1 second"],[5,"Every 5 seconds"],[15,"Every 15 seconds"]],
 lyrics_lead_ms:[[0,"0 s early"],[250,"0.25 s early"],[500,"0.5 s early"],[750,"0.75 s early"],[1000,"1 s early"],[1500,"1.5 s early"],[2000,"2 s early"]]
};
for (const [id,pairs] of Object.entries(opts)) {
  const el=document.getElementById(id);
  for (const [v,t] of pairs){const o=document.createElement("option");o.value=v;o.textContent=t;el.appendChild(o);}
}
function fill(s){
  display.checked=!!s.display; paused_idle.checked=!!s.paused_idle; lyrics.checked=!!s.lyrics; bluetooth.checked=!!s.bluetooth;
  clock_after.value=s.clock_after; clock_style.value=s.clock_style; clock_format.value=s.clock_format;
  layout.value=s.layout; update_seconds.value=s.update_seconds; lyrics_lead_ms.value=s.lyrics_lead_ms;
}
async function load(){fill(await (await fetch("/api/settings")).json());}
async function save(){
  const body={display:display.checked,paused_idle:paused_idle.checked,lyrics:lyrics.checked,bluetooth:bluetooth.checked,
    clock_after:+clock_after.value,clock_style:clock_style.value,clock_format:+clock_format.value,
    layout:layout.value,update_seconds:+update_seconds.value,lyrics_lead_ms:+lyrics_lead_ms.value};
  const s=await (await fetch("/api/settings",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)})).json();
  fill(s); hint.textContent="Saved";
}
document.querySelectorAll("select,input").forEach(el=>el.addEventListener("change",save));
load();
</script></body></html>
"""


def local_ip() -> str:
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.connect(("1.1.1.1", 80))
        ip = sock.getsockname()[0]
        sock.close()
        if ip and not ip.startswith("127."):
            return ip
    except OSError:
        pass
    return ""


class ControlServer:
    def __init__(self, get_settings: Callable[[], dict], apply_settings: Callable[[dict], dict]):
        self.get_settings = get_settings
        self.apply_settings = apply_settings
        self.port: Optional[int] = None
        self.httpd: Optional[ThreadingHTTPServer] = None

    def start(self) -> Optional[int]:
        handler = self._handler()
        for port in (80, 8080):
            try:
                httpd = ThreadingHTTPServer(("0.0.0.0", port), handler)
            except OSError as exc:
                log.info("phone page could not bind port %s: %s", port, exc)
                continue
            self.httpd = httpd
            self.port = port
            threading.Thread(target=httpd.serve_forever, name="phone-page", daemon=True).start()
            log.info("phone control page on port %s", port)
            return port
        log.warning("phone control page did not start")
        return None

    def _handler(self):
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                log.debug(fmt, *args)

            def _send(self, code, body, content_type):
                data = body if isinstance(body, bytes) else body.encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                if self.path.split("?", 1)[0] in ("/", "/index.html"):
                    self._send(200, PAGE, "text/html; charset=utf-8")
                    return
                if self.path.split("?", 1)[0] == "/api/settings":
                    self._send(200, json.dumps(server.get_settings()), "application/json")
                    return
                self._send(404, "not found", "text/plain")

            def do_POST(self):
                if self.path.split("?", 1)[0] != "/api/settings":
                    self._send(404, "not found", "text/plain")
                    return
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(min(length, 8192))
                try:
                    data = json.loads(raw.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    self._send(400, "bad json", "text/plain")
                    return
                if not isinstance(data, dict):
                    self._send(400, "bad json", "text/plain")
                    return
                self._send(200, json.dumps(server.apply_settings(data)), "application/json")

        return Handler
