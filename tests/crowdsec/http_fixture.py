#!/usr/bin/env python3
"""External-only CrowdSec LAPI and HTTP origin fixtures for the real bouncer."""
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

role = sys.argv[1]

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if role == "lapi":
            if self.headers.get("x-api-key") != "ci-crowdsec-key":
                self.send_error(403)
                return
            ip = parse_qs(urlparse(self.path).query).get("ip", [""])[0]
            body = ([{"duration": "1h", "scenario": "ci/manual-ban", "type": "ban",
                      "scope": "Ip", "value": ip, "origin": "cscli"}]
                    if ip == "198.51.100.44" else None)
            payload = json.dumps(body).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            print(f"decision lookup ip={ip}", flush=True)
            return
        print(f"origin request path={self.path}", flush=True)
        payload = b"origin-ok"
        self.send_response(200)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, fmt, *args):
        print(f"{role}: {fmt % args}", flush=True)

ThreadingHTTPServer(("0.0.0.0", 8080 if role == "lapi" else 8081), Handler).serve_forever()
