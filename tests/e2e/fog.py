"""External-only Fog fixture; never publishes a port or participates in WAF IPC.

Optionally serves a compiled local policy (from /fixture/waap.policy) so the
real orchestrator receives a prevention policy instead of an empty response.
"""

import json
import ssl
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit


POLICY = {}
try:
    with open("/fixture/waap.policy", "r") as f:
        POLICY = json.load(f)
except Exception:
    POLICY = {}


class FogHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def respond(self, status, data):
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def handle_api(self):
        path = urlsplit(self.path).path
        length = int(self.headers.get("Content-Length", "0"))
        if length < 0 or length > 2**20 or self.headers.get("Transfer-Encoding"):
            self.close_connection = True
            self.respond(400, {})
            return
        if length:
            self.rfile.read(length)
        route = (self.command, path)
        if route == ("POST", "/agents"):
            self.respond(
                200,
                {
                    "client_id": "ci-client",
                    "shared_secret": "fixture-only",
                    "tenantId": "ci-tenant",
                    "profileId": "ci-profile",
                    "agentId": "ci-agent",
                },
            )
        elif route == ("POST", "/oauth/token"):
            self.respond(
                200,
                {
                    "access_token": "fixture-only-token",
                    "token_type": "Bearer",
                    "expires_in": 3600,
                    "jti": "ci-jti",
                    "scope": "ci",
                    "uuid": "ci-user",
                },
            )
        elif route == ("POST", "/api/v2/agents/resources"):
            self.respond(
                200,
                {
                    "manifest": "",
                    "policy": json.dumps(POLICY, separators=(",", ":")) if POLICY else "",
                    "settings": "",
                },
            )
        elif route in {
            ("PATCH", "/agents"),
            ("POST", "/api/v1/agents/events"),
            ("POST", "/api/v1/agents/events/bulk"),
            ("GET", "/ready"),
        }:
            self.respond(200, {})
        else:
            self.respond(404, {})

    do_POST = do_GET = do_PATCH = handle_api


if __name__ == "__main__":
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain("/fixture/fog.pem", "/fixture/fog.key")
    with ThreadingHTTPServer(("0.0.0.0", 18082), FogHandler) as server:
        server.socket = context.wrap_socket(server.socket, server_side=True)
        server.serve_forever()
