#!/usr/bin/env python3
import http.server, socketserver, os, json, subprocess, sys, threading, urllib.parse, urllib.request, urllib.error
from datetime import datetime

PORT = int(os.environ.get("PORT", 8000))
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(BASE_DIR, "tempmail.py")
SESSION = os.path.join(BASE_DIR, ".tempmail_session.json")
PROVIDERS = ["https://api.mail.tm", "https://api.mail.gw"]
LOCK = threading.Lock()

def run_cli(*args, timeout=90):
    env = os.environ.copy()
    env["TEMPMAIL_SESSION"] = SESSION
    with LOCK:
        try:
            p = subprocess.run([sys.executable, SCRIPT, *args], capture_output=True,
                               text=True, timeout=timeout, env=env, cwd=BASE_DIR)
            return p.returncode, p.stdout.strip(), p.stderr.strip()
        except subprocess.TimeoutExpired:
            return 1, "", "timeout"
        except Exception as e:
            return 1, "", str(e)

def read_session():
    try:
        with open(SESSION) as f:
            return json.load(f)
    except Exception:
        return None

def api_get(path):
    s = read_session()
    if not s or not s.get("token"):
        return None, "no-address"
    base = PROVIDERS[min(int(s.get("provider_i", 0)), len(PROVIDERS) - 1)]
    req = urllib.request.Request(base + path, headers={
        "Authorization": "Bearer " + s["token"], "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            raw = r.read().decode() or "{}"
            return json.loads(raw), None
    except urllib.error.HTTPError as e:
        return None, f"HTTP {e.code}"
    except Exception as e:
        return None, str(e)

class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=BASE_DIR, **k)

    def _json(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        p, q = u.path, urllib.parse.parse_qs(u.query)

        if p == "/ping":
            return self._json(200, {"status": "ok", "timestamp": datetime.utcnow().isoformat()})

        if p == "/session":
            s = read_session()
            if not s:
                return self._json(200, {"success": True, "address": None, "expires_at": None})
            return self._json(200, {"success": True, "address": s.get("address"),
                                    "expires_at": s.get("expires_at")})

        if p == "/new":
            user = (q.get("user", [""])[0] or "").strip()
            args = ["--new"] + ([user] if user else [])
            code, out, err = run_cli(*args)
            if code != 0:
                return self._json(500, {"success": False, "error": err or out or "failed"})
            return self._json(200, {"success": True, "address": out})

        if p == "/inbox":
            data, err = api_get("/messages?page=1")
            if err == "no-address":
                return self._json(400, {"success": False, "error": "no-address"})
            if err:
                return self._json(500, {"success": False, "error": err})
            msgs = data.get("hydra:member", []) if isinstance(data, dict) else (data or [])
            return self._json(200, {"success": True, "count": len(msgs), "messages": msgs})

        if p == "/message":
            mid = q.get("id", [""])[0]
            if not mid:
                return self._json(400, {"success": False, "error": "id required"})
            data, err = api_get("/messages/" + urllib.parse.quote(mid))
            if err:
                return self._json(500, {"success": False, "error": err})
            return self._json(200, {"success": True, "message": data})

        if p == "/delete":
            code, out, err = run_cli("--delete")
            if code != 0:
                return self._json(500, {"success": False, "error": err or "delete failed"})
            return self._json(200, {"success": True, "result": out})

        if p in ("/", "/index.html"):
            self.path = "/web/index.html"
            return super().do_GET()

        return super().do_GET()

    def log_message(self, fmt, *args):
        print(f"[{datetime.utcnow().isoformat()}] {self.address_string()} - {fmt % args}")

class ThreadedServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

if __name__ == "__main__":
    print(f"Server running on port {PORT}")
    with ThreadedServer(("", PORT), Handler) as httpd:
        httpd.serve_forever()
