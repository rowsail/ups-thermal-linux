#!/usr/bin/env python3
"""Local stand-in for the "UPS Thermal Printing" app.

ups.com opens http://127.0.0.1:4349/listPrinters in a pop-up. The pop-up asks
the ups.com page for an EPL2 label, gets it back as base64, and posts it to
/print, which hands the bytes unchanged to a CUPS queue.

Protocol notes: github.com/Mercatek/ups-thermal-bridge-mac (research/PROTOCOL.md)
"""
import base64, binascii, json, os, re, subprocess, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

PORT = int(os.environ.get("UPS_BRIDGE_PORT", "4349"))
QUEUE = os.environ.get("UPS_BRIDGE_QUEUE", "Eltron-2844")
TEST_ORIGIN = os.environ.get("UPS_BRIDGE_TEST_ORIGIN")  # testing only
LABEL_TYPE = "epl2"
VERSION = "3.0.0"  # the app version ups.com expects
MAX_BODY = 8 * 1024 * 1024
HOSTS = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}

PAGE = """<!doctype html><meta charset="utf-8"><title>UPS label printing</title>
<style>body{font:16px sans-serif;margin:2em}</style>
<h3>Eltron label printer</h3><p id="s">Asking UPS for the label...</p>
<script>
const cfg = __CFG__;
const say = t => document.getElementById("s").textContent = t;
let chain = Promise.resolve(), count = 0, failed = false;
async function printLabel(data) {
  let reply;
  try {
    const r = await fetch("/print", {method: "POST",
      headers: {"Content-Type": "application/x-www-form-urlencoded"},
      body: new URLSearchParams({printerName: cfg.printer, labelBytes: data})});
    reply = await r.text();
  } catch (e) { reply = "status=Error&cause=" + encodeURIComponent(e); }
  const p = new URLSearchParams(reply);
  if (p.get("status") === "OK") { count++; if (!failed) say(count + " label(s) sent to " + cfg.printer + ". You can close this window."); }
  else { failed = true; say("Label NOT printed: " + (p.get("cause") || reply)); }
  window.opener.postMessage({requestType: "response", query: reply}, cfg.origin);
}
window.addEventListener("message", e => {
  if (e.origin !== cfg.origin || e.source !== window.opener) return;
  if (typeof e.data !== "string" || !e.data) { say("UPS sent no label data."); return; }
  chain = chain.then(() => printLabel(e.data));
});
if (!window.opener) say("Ready. Start printing from the UPS website.");
else {
  window.opener.postMessage({requestType: "request", labelType: cfg.type,
    printer: cfg.printer, windowName: window.name, version: cfg.version}, cfg.origin);
  setTimeout(() => { if (!count && !failed) say("No label received from UPS yet. If nothing prints, close this and try again."); }, 15000);
}
</script>"""


def ups_origin(url):
    """Return the origin of url if it is an https ups.com page, else None."""
    try:
        u = urlsplit(url or "")
        host, port = u.hostname or "", u.port
    except ValueError:
        return None
    origin = f"{u.scheme}://{u.netloc}"
    if TEST_ORIGIN and origin == TEST_ORIGIN:
        return origin
    if u.scheme == "https" and port in (None, 443) and "@" not in u.netloc \
            and re.fullmatch(r"([a-z0-9-]+\.)*ups\.com", host):
        return f"https://{host}"
    return None


def decode_label(text):
    """Decode a base64 label and check that it looks like EPL2."""
    text = re.sub(r"[\r\n\t]", "", text).replace(" ", "+").rstrip("=")
    try:
        data = base64.b64decode(text + "=" * (-len(text) % 4), validate=True)
    except binascii.Error:
        raise ValueError("label data is not valid base64")
    if data.startswith((b"GIF8", b"%PDF", b"\x89PNG")) or b"^XA" in data[:200]:
        raise ValueError("UPS sent a label that is not EPL2")
    # EPL2 clears the image buffer with N and prints with P<count>.
    if not re.search(rb"(^|[\r\n])N\r?\n", data) or not re.search(rb"[\r\n]P\d", data):
        raise ValueError("label does not look like EPL2")
    return data


def send_to_printer(data):
    r = subprocess.run(["lp", "-d", QUEUE, "-t", "UPS label", "-o", "raw"],
                       input=data, capture_output=True, timeout=30)
    if r.returncode:
        raise RuntimeError(r.stderr.decode(errors="replace").strip() or "lp failed")
    return r.stdout.decode(errors="replace").strip()


class Handler(BaseHTTPRequestHandler):
    timeout = 30

    def reply(self, code, body, ctype="text/plain"):
        raw = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        origin = ups_origin(self.headers.get("Origin"))
        if origin:
            self.send_header("Access-Control-Allow-Origin", origin)
        self.end_headers()
        self.wfile.write(raw)

    def log_request(self, code="-", size="-"):
        # Leave out query strings; they can carry shipment details.
        self.log_message("%s %s %s", self.command, urlsplit(self.path).path, code)

    def do_GET(self):
        if self.headers.get("Host") not in HOSTS:
            return self.reply(403, "bad host")
        u = urlsplit(self.path)
        if u.path == "/ping":
            return self.reply(200, "OK")
        if not u.path.startswith("/list"):
            return self.reply(404, "not found")
        app = parse_qs(u.query).get("app", [""])[0]
        origin = ups_origin(app) or ups_origin(self.headers.get("Referer")) \
            or "https://www.ups.com"
        cfg = json.dumps({"origin": origin, "printer": QUEUE, "type": LABEL_TYPE,
                          "version": VERSION}).replace("<", "\\u003c")
        self.reply(200, PAGE.replace("__CFG__", cfg), "text/html")

    def do_POST(self):
        # Only our own pop-up may print, not some other website.
        if self.headers.get("Host") not in HOSTS or \
                self.headers.get("Origin") not in {"http://" + h for h in HOSTS}:
            return self.reply(403, "forbidden")
        if urlsplit(self.path).path != "/print":
            return self.reply(404, "not found")
        try:
            size = int(self.headers.get("Content-Length", ""))
        except ValueError:
            size = -1
        if not 0 < size <= MAX_BODY:
            return self.reply(413, "bad size")
        form = parse_qs(self.rfile.read(size).decode("ascii", "replace"))
        status, cause = "OK", ""
        try:
            data = decode_label(form.get("labelBytes", [""])[0])
            self.log_message("%d byte label: %s", len(data), send_to_printer(data))
        except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired) as e:
            status, cause = "FAILED", str(e)
            self.log_message("label failed: %s", cause)
        self.reply(200, urlencode({"status": status, "name": QUEUE, "target": "HttpApp",
                                   "version": VERSION, "cause": cause}))


if __name__ == "__main__":
    print(f"listening on 127.0.0.1:{PORT}, printing to {QUEUE}", file=sys.stderr)
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
