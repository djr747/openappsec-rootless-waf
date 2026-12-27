from http.server import BaseHTTPRequestHandler, HTTPServer

METRICS = b'''waf_process_running{component="nginx"} 1
waf_process_running{component="handler"} 1
waf_inspection_prerequisites_ready 1
traffic_inspection_verdict_drop_counter 2
'''


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/metrics":
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Length", str(len(METRICS)))
        self.end_headers()
        self.wfile.write(METRICS)


HTTPServer(("0.0.0.0", 9465), Handler).serve_forever()
