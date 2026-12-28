#!/usr/bin/env python3
import socket

# ==========================================================
# Render Free Instance-এ IPv6 আউটবাউন্ড নেই।
# তাই জোরপূর্বক IPv4 (AF_INET) ব্যবহার করানো হচ্ছে।
# ==========================================================
_original_getaddrinfo = socket.getaddrinfo

def _ipv4_only_getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
    return _original_getaddrinfo(host, port, socket.AF_INET, type, proto, flags)

socket.getaddrinfo = _ipv4_only_getaddrinfo
# ==========================================================

import http.server
import socketserver
import os
import json
import random
import re
import string
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime

PORT = int(os.environ.get("PORT", 8000))
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SESSION = os.path.join(BASE_DIR, ".tempmail_session.json")

PROVIDERS = ["https://api.mail.tm", "https://api.mail.gw"]
LIFE_SEC = 10 * 60  # 10 minutes
LOCK = threading.Lock()
WORDLIST = [
    "shadow", "stealth", "silent", "night", "swift", "ghost", "blade",
    "frost", "storm", "dark", "neon", "crimson", "iron", "lunar", "alpha"
]


def api_request(method, url, body=None, token=None, timeout=20):
    headers = {"Accept": "application/json"}
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode()
    if token:
        headers["Authorization"] = "Bearer " + token

    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode() or "{}"
            return json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as e:
        detail = f"HTTP {e.code}"
        try:
            err = json.loads(e.read().decode() or "{}")
            if err.get("detail"):
                detail = err["detail"]
            elif err.get("violations"):
                detail = err["violations"][0].get("message", detail)
        except Exception:
            pass
        raise RuntimeError(detail)
    except Exception as e:
        raise RuntimeError(f"network error: {e}")


def read_session():
    try:
        with open(SESSION, "r") as f:
            return json.load(f)
    except Exception:
        return None


def save_session(data):
    with open(SESSION, "w") as f:
        json.dump(data, f)


def request_with_failover(method, path, body=None, token=None, preferred_i=0):
    last_err = None
    indices = [preferred_i] + [i for i in range(len(PROVIDERS)) if i != preferred_i]
    for idx in indices:
        try:
            res = api_request(method, PROVIDERS[idx] + path, body=body, token=token)
            return res, idx
        except Exception as e:
            last_err = e
    raise last_err


def create_account(custom_user=None):
    with LOCK:
        # 1) Get active domains
        doms, provider_i = request_with_failover("GET", "/domains?page=1")
        members = doms.get("hydra:member", []) if isinstance(doms, dict) else doms
        active = [d["domain"] for d in members if d.get("isActive", True)]
        if not active:
            raise RuntimeError("no active mail domains")

        domain = random.choice(active)
        if custom_user:
            user = re.sub(r"[^a-z0-9._-]", "", custom_user.lower())
            if not user:
                raise RuntimeError("invalid username")
        else:
            user = (
                random.choice(WORDLIST)
                + random.choice(WORDLIST)
                + str(random.randint(1000, 9999))
            )

        address = f"{user}@{domain}"
        password = "".join(string.ascii_letters + string.digits for _ in range(16))

        acc, provider_i = request_with_failover(
            "POST", "/accounts", {"address": address, "password": password}, preferred_i=provider_i
        )
        tok, provider_i = request_with_failover(
            "POST", "/token", {"address": address, "password": password}, preferred_i=provider_i
        )

        session = {
            "provider_i": provider_i,
            "account_id": acc.get("id"),
            "address": address,
            "password": password,
            "token": tok.get("token"),
            "expires_at": time.time() + LIFE_SEC,
        }
        save_session(session)
        return address, session["expires_at"]


def delete_account():
    with LOCK:
        s = read_session()
        if s and s.get("account_id") and s.get("token"):
            try:
                request_with_failover(
                    "DELETE",
                    "/accounts/" + s["account_id"],
                    token=s["token"],
                    preferred_i=int(s.get("provider_i", 0)),
                )
            except Exception:
                pass
        try:
            os.remove(SESSION)
        except OSError:
            pass


def fetch_inbox():
    s = read_session()
    if not s or not s.get("token"):
        raise KeyError("no-address")
    data, provider_i = request_with_failover(
        "GET", "/messages?page=1", token=s["token"], preferred_i=int(s.get("provider_i", 0))
    )
    if provider_i != s.get("provider_i"):
        s["provider_i"] = provider_i
        save_session(s)
    msgs = data.get("hydra:member", []) if isinstance(data, dict) else (data or [])
    return msgs


def fetch_message(mid):
    s = read_session()
    if not s or not s.get("token"):
        raise KeyError("no-address")
    msg, provider_i = request_with_failover(
        "GET",
        "/messages/" + urllib.parse.quote(mid),
        token=s["token"],
        preferred_i=int(s.get("provider_i", 0)),
    )
    if provider_i != s.get("provider_i"):
        s["provider_i"] = provider_i
        save_session(s)
    return msg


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

        try:
            if p == "/ping":
                return self._json(200, {"status": "ok", "timestamp": datetime.utcnow().isoformat()})

            if p == "/session":
                s = read_session()
                if not s:
                    return self._json(200, {"success": True, "address": None, "expires_at": None})
                return self._json(200, {
                    "success": True,
                    "address": s.get("address"),
                    "expires_at": s.get("expires_at"),
                })

            if p == "/new":
                user = (q.get("user", [""])[0] or "").strip()
                address, expires_at = create_account(user or None)
                return self._json(200, {
                    "success": True,
                    "address": address,
                    "expires_at": expires_at,
                })

            if p == "/inbox":
                msgs = fetch_inbox()
                return self._json(200, {
                    "success": True,
                    "count": len(msgs),
                    "messages": msgs,
                })

            if p == "/message":
                mid = q.get("id", [""])[0]
                if not mid:
                    return self._json(400, {"success": False, "error": "id required"})
                msg = fetch_message(mid)
                return self._json(200, {"success": True, "message": msg})

            if p == "/delete":
                delete_account()
                return self._json(200, {"success": True, "result": "deleted"})

        except KeyError as e:
            if "no-address" in str(e):
                return self._json(400, {"success": False, "error": "no-address"})
            return self._json(500, {"success": False, "error": str(e)})
        except Exception as e:
            return self._json(500, {"success": False, "error": str(e)})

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
