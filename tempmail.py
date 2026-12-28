#!/usr/bin/env python3
import argparse
import json
import os
import random
import re
import string
import subprocess
import sys
import time
import urllib.error
import urllib.request

PROVIDERS = ["https://api.mail.tm", "https://api.mail.gw"]
LIFE_SEC = 10 * 60
POLL_SEC = 4
DEFAULT_SESSION = os.path.join(os.path.expanduser("~"), ".tempmail_ninja_session.json")
WORDLIST = ["shadow", "stealth", "silent", "night", "swift", "ghost", "blade",
            "frost", "storm", "dark", "neon", "crimson", "iron", "lunar", "alpha"]
OTP_RE = re.compile(r"\b(\d{4,8})\b")
TAG_RE = re.compile(r"<[^>]+>")


class ApiError(Exception):
    pass


def http(method, url, body=None, token=None, timeout=20):
    headers = {"Accept": "application/json"}
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode()
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            raw = res.read().decode() or "{}"
            return json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            err = json.loads(e.read().decode() or "{}")
            detail = err.get("detail") or ""
        except Exception:
            pass
        raise ApiError(detail or f"HTTP {e.code}")
    except Exception as e:
        raise ApiError(str(e))


class TempMail:
    def __init__(self, session_file=None):
        self.session_file = session_file or os.environ.get("TEMPMAIL_SESSION", DEFAULT_SESSION)
        self.provider_i = 0
        self.account_id = self.address = self.password = self.token = None
        self.expires_at = 0.0
        self.load_session()

    @property
    def base(self):
        return PROVIDERS[min(self.provider_i, len(PROVIDERS) - 1)]

    def api(self, method, path, body=None, auth=True):
        token = self.token if auth else None
        try:
            return http(method, self.base + path, body=body, token=token)
        except ApiError as e:
            if "network" in str(e).lower() and self.provider_i + 1 < len(PROVIDERS):
                self.provider_i += 1
                return http(method, self.base + path, body=body, token=token)
            raise

    def load_session(self):
        try:
            with open(self.session_file) as f:
                d = json.load(f)
            if d.get("token"):
                self.provider_i = d.get("provider_i", 0)
                self.account_id = d.get("account_id")
                self.address = d.get("address")
                self.password = d.get("password")
                self.token = d.get("token")
                self.expires_at = d.get("expires_at", 0)
                return True
        except Exception:
            pass
        return False

    def save_session(self):
        try:
            with open(self.session_file, "w") as f:
                json.dump({
                    "provider_i": self.provider_i,
                    "account_id": self.account_id,
                    "address": self.address,
                    "password": self.password,
                    "token": self.token,
                    "expires_at": self.expires_at,
                }, f)
        except Exception:
            pass

    def create(self, custom_user=None):
        doms = self.api("GET", "/domains?page=1", auth=False)
        members = doms.get("hydra:member", []) if isinstance(doms, dict) else doms
        active = [d["domain"] for d in members if d.get("isActive", True)]
        if not active:
            raise ApiError("no active domains")
        domain = random.choice(active)
        if custom_user:
            user = re.sub(r"[^a-z0-9._-]", "", custom_user.lower())
        else:
            user = random.choice(WORDLIST) + random.choice(WORDLIST) + str(random.randint(1000, 9999))
        address = f"{user}@{domain}"
        password = "".join(random.choices(string.ascii_letters + string.digits, k=16))
        acc = self.api("POST", "/accounts", {"address": address, "password": password}, auth=False)
        tok = self.api("POST", "/token", {"address": address, "password": password}, auth=False)
        self.account_id = acc["id"]
        self.address = address
        self.password = password
        self.token = tok["token"]
        self.expires_at = time.time() + LIFE_SEC
        self.save_session()
        return address

    def delete(self):
        if self.account_id and self.token:
            try:
                self.api("DELETE", "/accounts/" + self.account_id)
            except Exception:
                pass
        try:
            os.remove(self.session_file)
        except OSError:
            pass

    def fetch_messages(self):
        data = self.api("GET", "/messages?page=1")
        return data.get("hydra:member", []) if isinstance(data, dict) else (data or [])

    def fetch_message(self, mid):
        return self.api("GET", "/messages/" + mid)


def extract_otp(*texts):
    hay = TAG_RE.sub(" ", " ".join(t or "" for t in texts))
    m = OTP_RE.search(hay)
    return m.group(1) if m else None


def main():
    ap = argparse.ArgumentParser(description="TempMail Ninja")
    ap.add_argument("--new", nargs="?", const="", help="generate new address")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--inbox", action="store_true")
    ap.add_argument("--otp", action="store_true")
    ap.add_argument("--watch", action="store_true")
    ap.add_argument("--delete", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--timeout", type=int, default=120)
    args = ap.parse_args()

    tm = TempMail()

    if args.new is not None:
        addr = tm.create(args.new or None)
        print(addr)
        return 0

    if args.delete:
        tm.delete()
        print("deleted")
        return 0

    if not tm.token:
        addr = tm.create()
        if args.status or args.inbox or args.otp or args.watch:
            print(addr if not args.json else json.dumps({"address": addr}))

    if args.status:
        left = max(0, int(tm.expires_at - time.time()))
        print(f"{tm.address} ({left}s left)")
        return 0

    if args.inbox:
        msgs = tm.fetch_messages()
        if args.json:
            print(json.dumps(msgs))
        else:
            if not msgs:
                print("(inbox empty)")
            for m in msgs:
                print(f"{m.get('id')} | {m.get('subject')} | {m.get('intro')}")
        return 0

    if args.otp:
        deadline = time.time() + args.timeout
        seen = {m.get("id") for m in tm.fetch_messages()}
        while time.time() < deadline:
            for m in tm.fetch_messages():
                if m.get("id") not in seen:
                    full = tm.fetch_message(m["id"])
                    html = full.get("html")
                    if isinstance(html, list):
                        html = " ".join(html)
                    code = extract_otp(full.get("subject"), full.get("text"), html)
                    if code:
                        print(code)
                        return 0
            time.sleep(POLL_SEC)
        print("error: timeout — no OTP received", file=sys.stderr)
        return 1

    if args.watch:
        seen = {m.get("id") for m in tm.fetch_messages()}
        deadline = time.time() + args.timeout
        while time.time() < deadline:
            for m in tm.fetch_messages():
                if m.get("id") not in seen:
                    seen.add(m.get("id"))
                    if args.json:
                        print(json.dumps(m), flush=True)
                    else:
                        print(f"{m.get('from', {}).get('address', '')} — {m.get('subject', '')}", flush=True)
            time.sleep(POLL_SEC)
        return 0

    print(f"Address: {tm.address}")
    return 0


if __name__ == "__main__":
    sys.exit(main()) "🔑 OTP:",
    },
}

def load_lang():
    try:
        with open(LANG_FILE) as f:
            return "hi" if f.read().strip().lower().startswith("hi") else "en"
    except OSError:
        return "en"                       # default English (direct run without setup)

LANG = load_lang()

def T(key, **kw):
    """Translate. English is the fallback for any missing key."""
    s = STRINGS.get(LANG, STRINGS["en"]).get(key, STRINGS["en"].get(key, key))
    return s.format(**kw) if kw else s

# ------------------------------- colors -------------------------------
class C:
    RED     = "" if NO_COLOR else "\033[91m"
    GREEN   = "" if NO_COLOR else "\033[92m"
    YELLOW  = "" if NO_COLOR else "\033[93m"
    BLUE    = "" if NO_COLOR else "\033[94m"
    MAGENTA = "" if NO_COLOR else "\033[95m"
    CYAN    = "" if NO_COLOR else "\033[96m"
    WHITE   = "" if NO_COLOR else "\033[97m"
    DIM     = "" if NO_COLOR else "\033[2m"
    BOLD    = "" if NO_COLOR else "\033[1m"
    RESET   = "" if NO_COLOR else "\033[0m"

PRINT_LOCK = threading.Lock()

def safe_print(*args, **kwargs):
    with PRINT_LOCK:
        print(*args, **kwargs, flush=True)

def beep():
    if NO_COLOR:
        return
    with PRINT_LOCK:
        sys.stdout.write("\a")
        sys.stdout.flush()

# ------------------------------- width utils (small screens safe) -------------------------------
def term_width():
    try:
        return shutil.get_terminal_size((60, 24)).columns
    except Exception:
        return 60

ANSI_RE = re.compile(r"\033\[[0-9;]*[A-Za-z]")

def wlen(s):
    """Visible width: wide chars / emoji count as 2."""
    s = ANSI_RE.sub("", s)
    w = 0
    for ch in s:
        o = ord(ch)
        if unicodedata.combining(ch) or o in (0x200D, 0xFE0F):
            continue
        w += 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
    return w

def trunc(s, width):
    """ANSI-aware truncate → prevents line-wrap desync on narrow terminals."""
    out, w, i = [], 0, 0
    while i < len(s):
        m = ANSI_RE.match(s, i)
        if m:
            out.append(m.group(0)); i = m.end(); continue
        ch = s[i]
        cw = 0 if (unicodedata.combining(ch) or ord(ch) in (0x200D, 0xFE0F)) \
             else (2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1)
        if w + cw > width:
            break
        out.append(ch); w += cw; i += 1
    return "".join(out) + C.RESET

def hr(n=None):
    n = n or min(56, term_width() - 2)
    return C.DIM + "─" * n + C.RESET

# ------------------------------- tiny HTTP client -------------------------------
class ApiError(Exception):
    pass

def http(method, url, body=None, token=None, patch=False, timeout=20):
    headers = {"Accept": "application/json"}
    data = None
    if body is not None:
        headers["Content-Type"] = "application/merge-patch+json" if patch else "application/json"
        data = json.dumps(body).encode()
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            raw = res.read().decode() or "{}"
            return json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            err = json.loads(e.read().decode() or "{}")
            detail = err.get("detail") or ""
            if not detail and err.get("violations"):
                detail = err["violations"][0].get("message", "")
        except Exception:
            pass
        raise ApiError(detail or f"HTTP {e.code}")
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise ApiError(f"network error: {getattr(e, 'reason', e)}")

# ------------------------------- OTP / clipboard helpers -------------------------------
OTP_RE = re.compile(r"\b(\d{4,8})\b")
TAG_RE = re.compile(r"<[^>]+>")

def extract_otp(*texts):
    hay = TAG_RE.sub(" ", " ".join(t or "" for t in texts))
    m = OTP_RE.search(hay)
    return m.group(1) if m else None

def copy_clipboard(text):
    """Best effort: pyperclip → termux-clipboard-set → OS tools."""
    try:
        import pyperclip
        pyperclip.copy(text)
        return True
    except Exception:
        pass
    candidates = []
    if "com.termux" in os.environ.get("PREFIX", ""):
        candidates.append(["termux-clipboard-set"])
    if os.name == "nt":
        candidates.append(["clip"])
    elif sys.platform == "darwin":
        candidates.append(["pbcopy"])
    else:
        candidates += [["xclip", "-selection", "clipboard"],
                       ["xsel", "--clipboard", "--input"],
                       ["termux-clipboard-set"]]
    for cmd in candidates:
        try:
            subprocess.run(cmd, input=text.encode(), timeout=3,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        except Exception:
            continue
    return False

# ------------------------------- core: TempMail -------------------------------
class TempMail:
    def __init__(self, session_file=None):
        self.session_file = session_file or os.environ.get("TEMPMAIL_SESSION", DEFAULT_SESSION)
        self.provider_i = 0
        self.account_id = self.address = self.password = self.token = None
        self.expires_at = 0.0
        self.known_ids  = set()
        self.messages   = []
        self.latest_otp = None
        self.last_event = None          # dashboard notice line
        self.event_seq  = 0
        self.lock       = threading.Lock()

    def set_event(self, text):
        with self.lock:
            self.last_event = text
            self.event_seq += 1

    @property
    def base(self):
        return PROVIDERS[self.provider_i]

    def api(self, method, path, body=None, patch=False, auth=True):
        token = self.token if auth else None
        try:
            return http(method, self.base + path, body, token, patch)
        except ApiError as e:
            if "network error" in str(e) and self.provider_i + 1 < len(PROVIDERS):
                self.provider_i += 1
                return http(method, self.base + path, body, token, patch)
            raise

    # -- session persistence (agents share the address across invocations) --
    def save_session(self):
        try:
            data = {"provider_i": self.provider_i, "account_id": self.account_id,
                    "address": self.address, "password": self.password,
                    "token": self.token, "expires_at": self.expires_at}
            with open(self.session_file, "w") as f:
                json.dump(data, f)
            try:
                os.chmod(self.session_file, 0o600)
            except OSError:
                pass
        except OSError:
            pass

    def load_session(self):
        try:
            with open(self.session_file) as f:
                d = json.load(f)
            if not d.get("token"):
                return False
            self.provider_i = d.get("provider_i", 0)
            self.account_id = d["account_id"]; self.address = d["address"]
            self.password   = d["password"];   self.token   = d["token"]
            self.expires_at = d.get("expires_at", 0)
            return True
        except Exception:
            return False

    def drop_session(self):
        try:
            os.remove(self.session_file)
        except OSError:
            pass

    # -- account lifecycle --
    def random_user(self):
        return random.choice(WORDLIST) + random.choice(WORDLIST) + str(random.randint(1000, 9999))

    def create(self, custom_user=None, retries=3):
        last_err = None
        for _ in range(retries):
            doms = self.api("GET", "/domains?page=1", auth=False)
            members = doms.get("hydra:member", []) if isinstance(doms, dict) else doms
            active = [d["domain"] for d in members if d.get("isActive", True)]
            if not active:
                raise ApiError("no active mail domains right now")
            if custom_user:
                user = re.sub(r"[^a-z0-9._-]", "", custom_user.lower())
                if not user:
                    raise ApiError("invalid username")
                domain = active[0]
            else:
                user, domain = self.random_user(), random.choice(active)
            address  = f"{user}@{domain}"
            password = "".join(random.choices(string.ascii_letters + string.digits, k=16))
            try:
                acc = self.api("POST", "/accounts", {"address": address, "password": password}, auth=False)
                tok = self.api("POST", "/token",    {"address": address, "password": password}, auth=False)
            except ApiError as e:                    # e.g. username taken → retry random
                last_err = e
                if custom_user:
                    raise
                continue
            with self.lock:
                self.account_id, self.address = acc["id"], address
                self.password, self.token     = password, tok["token"]
                self.expires_at = time.time() + LIFE_SEC
                self.known_ids, self.messages = set(), []
                self.latest_otp = None
            self.save_session()
            return address
        raise last_err or ApiError("could not create account")

    def delete_server_side(self):
        if self.account_id and self.token:
            try:
                self.api("DELETE", "/accounts/" + self.account_id)
            except Exception:
                pass
        self.drop_session()

    def destroy_and_new(self, custom_user=None):
        old = self.address
        self.delete_server_side()
        addr = self.create(custom_user)
        if old:
            self.set_event(T("ev_changed", addr=addr))
        return addr

    # -- inbox --
    def fetch_messages(self):
        data = self.api("GET", "/messages?page=1")
        msgs = data.get("hydra:member", []
