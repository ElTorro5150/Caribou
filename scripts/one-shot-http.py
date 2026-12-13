#!/usr/bin/env python3
from http.server import BaseHTTPRequestHandler, HTTPServer
import socket

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = b"STEVE-LAN-TEST-OK\n"
        print(f"CLIENT={self.client_address[0]} PATH={self.path}", flush=True)
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        self.server.got_request = True

    def log_message(self, fmt, *args):
        print("HTTP " + (fmt % args), flush=True)

server = HTTPServer(("0.0.0.0", 8790), Handler)
server.timeout = 1
server.got_request = False
print("LISTENING=0.0.0.0:8790", flush=True)
while not server.got_request:
    server.handle_request()
print("PASS: one LAN HTTP request received.", flush=True)
