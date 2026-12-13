#!/usr/bin/env python3
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import time

HTML = r"""<!doctype html>
<html>
<head>
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Steve iPhone Upload Diagnostic</title>
<style>
body { font-family: -apple-system, sans-serif; margin: 24px; line-height: 1.4; }
button,input { font-size: 18px; margin: 10px 0; }
pre { white-space: pre-wrap; background:#eee; padding:12px; border-radius:8px; }
</style>
</head>
<body>
<h2>Steve iPhone Upload Diagnostic</h2>
<p>This test copies the selected file into browser memory before sending it.</p>
<input id="file" type="file" accept="image/*">
<br>
<button id="send">Send test upload</button>
<pre id="status">Choose a screenshot, then tap Send test upload.</pre>
<script>
const fileInput = document.getElementById('file');
const status = document.getElementById('status');
document.getElementById('send').onclick = async () => {
  const file = fileInput.files && fileInput.files[0];
  if (!file) { status.textContent = 'No file selected.'; return; }
  try {
    status.textContent = 'Reading file into browser memory...';
    const bytes = await file.arrayBuffer();
    status.textContent = 'Selected: ' + file.name + '\nFile.size: ' + file.size +
      '\narrayBuffer bytes: ' + bytes.byteLength + '\nSending...';
    const body = new Blob([bytes], {type: file.type || 'application/octet-stream'});
    const response = await fetch('/upload?name=' + encodeURIComponent(file.name), {
      method: 'POST',
      headers: {'Content-Type': 'application/octet-stream'},
      body
    });
    const result = await response.json();
    status.textContent += '\nHTTP: ' + response.status +
      '\nServer received: ' + result.received + ' bytes' +
      '\nRESULT: ' + (result.received === bytes.byteLength && result.received > 0 ? 'PASS' : 'FAIL');
  } catch (err) {
    status.textContent += '\nERROR: ' + String(err);
  }
};
</script>
</body>
</html>"""

class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):
        body = HTML.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or "0")
        data = self.rfile.read(length) if length else b""
        name = self.path.split("name=",1)[1] if "name=" in self.path else ""
        print(f"UPLOAD name={name!r} content_length={length} received={len(data)}", flush=True)
        payload = json.dumps({"received": len(data), "content_length": length}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)
        self.server.upload_seen = True

    def log_message(self, fmt, *args):
        print("HTTP " + (fmt % args), flush=True)

server = HTTPServer(("0.0.0.0", 8791), Handler)
server.timeout = 1
server.upload_seen = False
deadline = time.monotonic() + 600
print("LISTENING http://0.0.0.0:8791", flush=True)
while time.monotonic() < deadline and not server.upload_seen:
    server.handle_request()
print("DONE upload_seen=" + str(server.upload_seen), flush=True)
