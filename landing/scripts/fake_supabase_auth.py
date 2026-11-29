"""Local stand-in for Supabase Auth's /auth/v1/user, for screenshotting the Somnia dashboard.
Any bearer token is accepted as the seeded dev user. Never use outside a throwaway local setup."""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

USER = {
    "id": "00000000-0000-0000-0000-00000000d0e5",
    "aud": "authenticated",
    "role": "authenticated",
    "email": "maya@acme.dev",
    "is_anonymous": False,
    "app_metadata": {"provider": "github", "providers": ["github"]},
    "user_metadata": {"user_name": "maya-acme", "full_name": "Maya Rao", "avatar_url": ""},
    "identities": [],
    "created_at": "2026-10-02T17:12:00Z",
    "updated_at": "2026-11-28T17:12:00Z",
}


class H(BaseHTTPRequestHandler):
    def _send(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path.startswith("/auth/v1/user"):
            if not (self.headers.get("authorization") or "").lower().startswith("bearer "):
                return self._send(401, {"error_code": "no_authorization", "msg": "missing"})
            return self._send(200, USER)
        if self.path.startswith("/auth/v1/settings") or self.path.startswith("/auth/v1/health"):
            return self._send(200, {"external": {"github": True}})
        self._send(404, {"msg": "not in the stub"})

    def do_POST(self):
        length = int(self.headers.get("content-length") or 0)
        self.rfile.read(length)
        if self.path.startswith("/auth/v1/logout"):
            self.send_response(204); self.end_headers(); return
        self._send(404, {"msg": "not in the stub"})

    def log_message(self, *a):
        pass


ThreadingHTTPServer(("127.0.0.1", 54321), H).serve_forever()
