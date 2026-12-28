#!/usr/bin/env python3
"""
======================================================================
  🥷 TempMail Ninja — 10 Minute Mail (Terminal App) · v3
======================================================================
  INTERACTIVE (humans):
      python3 tempmail.py            → menu in your selected language

  CLI (AI agents / scripts):
      python3 tempmail.py --new                 # stdout = address only
      python3 tempmail.py --new myname          # custom username
      python3 tempmail.py --status              # address + time left
      python3 tempmail.py --inbox [--json]
      python3 tempmail.py --otp [--timeout 120] # stdout = OTP code only
      python3 tempmail.py --watch [--json]
      python3 tempmail.py --delete

  LANGUAGE: chosen once during `bash setup.sh` (English / Hinglish),
  stored in ~/.tempmail-ninja/lang — not changeable from the app.
  To switch:  rm ~/.tempmail-ninja/lang && bash setup.sh

  • Pure Python standard library — zero dependencies, no pip install.
  • Backend: mail.tm public API (auto-failover: mail.gw)
  • Exit codes: 0 = ok, 1 = timeout/error, 2 = bad usage
======================================================================
"""

import argparse
import json
import os
import random
import re
import shutil
import string
import subprocess
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.request

# ------------------------------- config -------------------------------
PROVIDERS   = ["https://api.mail.tm", "https://api.mail.gw"]
LIFE_SEC    = 10 * 60                    # 10-minute mail
POLL_SEC    = 4                          # inbox poll gap
DEFAULT_SESSION = os.path.join(os.path.expanduser("~"), ".tempmail_ninja_session.json")
LANG_FILE   = os.path.join(os.path.expanduser("~"), ".tempmail-ninja", "lang")
WORDLIST = ["shadow", "stealth", "silent", "night", "swift", "ghost", "blade",
            "frost", "storm", "dark", "neon", "crimson", "iron", "lunar", "alpha"]

IS_TTY = sys.stdin.isatty() and sys.stdout.isatty()
NO_COLOR = (not IS_TTY) or os.environ.get("NO_COLOR")

if os.name == "nt" and not NO_COLOR:
    os.system("")                        # enable ANSI on Windows 10+

# ======================================================================
#  🌐 LANGUAGE LAYER — selected at setup time, stored in ~/.tempmail-ninja/lang
# ======================================================================
STRINGS = {
    # ------------------------------------------------------------------ EN
    "en": {
        # boot
        "boot_generating": "  ⏳ Generating your ninja address…\n",
        "boot_retry":      "  retry {n}/3… ({err})",
        "boot_fail":       "  ❌ Cannot reach the mail service. Check your internet connection.",
        "boot_ready":      "  ✅ Address ready: {addr}",
        "boot_live":       "  📡 Live receiver + ticking timer ON.",
        # dashboard
        "generating":      "(generating…)",
        "time_left":       "{t} left",
        "inbox_line":      "{n} mail(s) ({unread} unread)",
        "last_otp":        "Last OTP",
        "notice_default":  "receiver live — new OTPs show up here instantly",
        # menu — order matters! (1-9)
        "menu_1": "📋 Show / Copy email address",
        "menu_2": "🔄 Generate NEW address (random)",
        "menu_3": "✏️  Custom username address",
        "menu_4": "📥 Check inbox — read messages",
        "menu_5": "📡 LIVE OTP watch mode (Ctrl+C to exit)",
        "menu_6": "⏱️  Extend time +10 minutes",
        "menu_7": "🗑️  Delete account & reset",
        "menu_8": "🌐 Language — switch to Hinglish",
        "menu_9": "❌ Exit",
        "prompt": "  👉 Choose an option (1-9): ",
        "invalid_choice": "  Please choose 1-9.",
        "lang_switched": "✅ Language switched to English",
        # actions
        "copied":          "  ✅ Copied to clipboard!",
        "no_clipboard":    "  (no clipboard tool found — copy it manually)",
        "custom_ask":      "\n  Enter username (blank = random): ",
        "gen_wait":        "  ⏳ Generating new address…",
        "gen_ok":          "  ✅ New address: {addr}",
        "error":           "  ⚠️  Error: {err}",
        "inbox_empty":     "  📭 Inbox is empty — send any email to this address, the receiver catches it instantly.",
        "new_tag":         "●NEW",
        "no_mails":        "  📭 No mails yet.",
        "read_ask":        "  Which mail do you want to read? number: ",
        "read_bad":        "  ⚠️  Invalid number.",
        "read_wait":       "  ⏳ Opening mail…",
        "otp_copied":      "     (OTP copied to clipboard)",
        "del_ask":         "  Delete this mail? (y/N): ",
        "deleted_msg":     "  🗑️  Deleted.",
        "live_on":         "  📡 LIVE MODE ON — every new OTP appears here instantly.",
        "live_hint":       "     Press Ctrl+C to return to the menu.\n",
        "live_off":        "Live mode stopped — back to menu.",
        "extended":        "  ⏱️  +10 minutes added!",
        "del_confirm":     "  Really delete & reset? (y/N): ",
        "exit_destroy":    "  👋 Destroying the old address before exit…",
        "pause":           "  ⏎ Press Enter to return to the menu…",
        # watcher / events
        "ev_expired":      "⌛ expired → fresh address: {addr}",
        "ev_mail":         "📩 {sender} — {subject}",
        "ev_changed":      "🔄 Address changed → {addr}",
        # cli
        "cli_otp_timeout": "error: timeout — no OTP received",
        "cli_inbox_empty": "(inbox empty)",
        "cli_deleted":     "deleted",
        "cli_err":         "error: {err}",
        # argparse
        "ap_desc":  "🥷 TempMail Ninja — 10 minute disposable email (interactive menu + agent CLI)",
        "ap_new":   "generate a new address (optional custom USERNAME); stdout = address only",
        "ap_status": "show address + time left + inbox count",
        "ap_inbox": "list inbox messages",
        "ap_otp":   "wait for the next OTP; stdout = code only",
        "ap_watch": "live event stream (mail/expiry)",
        "ap_delete": "destroy the account",
        "ap_timeout": "seconds for --otp/--watch",
        "ap_json":  "machine-readable JSON output",
        # live watch
        "live_inbox": "inbox",
        "otp_box": "🔑 OTP:",
    },
    # ------------------------------------------------------- HINGLISH (हिंदी)
    "hi": {
        "boot_generating": "  ⏳ Ninja address ban raha hai…\n",
        "boot_retry":      "  retry {n}/3… ({err})",
        "boot_fail":       "  ❌ Mail service tak pahunch nahi pa rahe. Internet check karo.",
        "boot_ready":      "  ✅ Address ready: {addr}",
        "boot_live":       "  📡 Live receiver + ticking timer chalu.",
        "generating":      "(ban raha hai…)",
        "time_left":       "{t} baaki",
        "inbox_line":      "{n} mail ({unread} naye)",
        "last_otp":        "Last OTP",
        "notice_default":  "receiver chalu — naya OTP yahan turant dikhega",
        "menu_1": "📋 Address dikhao / copy karo",
        "menu_2": "🔄 NAYA address banao (random)",
        "menu_3": "✏️  Custom username address",
        "menu_4": "📥 Inbox check karo — mail padho",
        "menu_5": "📡 LIVE OTP watch mode (Ctrl+C se bahar)",
        "menu_6": "⏱️  +10 minute extend karo",
        "menu_7": "🗑️  Delete account & reset",
        "menu_8": "🌐 भाषा — switch to English",
        "menu_9": "❌ Exit",
        "prompt": "  👉 Option select karo (1-9): ",
        "invalid_choice": "  1-9 mein se chuno.",
        "lang_switched": "✅ Language Hinglish ho gayi",
        "copied":          "  ✅ Clipboard mein copy ho gaya!",
        "no_clipboard":    "  (clipboard tool nahi mila — upar se manually copy kar lo)",
        "custom_ask":      "\n  Username likho (blank = random): ",
        "gen_wait":        "  ⏳ Naya address ban raha hai…",
        "gen_ok":          "  ✅ Naya address: {addr}",
        "error":           "  ⚠️  Error: {err}",
        "inbox_empty":     "  📭 Inbox khaali hai — koi bhi mail bhejo, receiver turant pakad lega.",
        "new_tag":         "●NAYA",
        "no_mails":        "  📭 Koi mail nahi hai abhi.",
        "read_ask":        "  Kaunsa mail padhna hai? number: ",
        "read_bad":        "  ⚠️  Galat number.",
        "read_wait":       "  ⏳ Mail khol raha hai…",
        "otp_copied":      "     (OTP clipboard par copy ho gaya)",
        "del_ask":         "  Is mail ko delete karna hai? (y/N): ",
        "deleted_msg":     "  🗑️  Delete ho gaya.",
        "live_on":         "  📡 LIVE MODE ON — har naya OTP turant yahan aayega.",
        "live_hint":       "     Wapas menu ke liye Ctrl+C dabao.\n",
        "live_off":        "Live mode band — menu par wapas.",
        "extended":        "  ⏱️  +10 minutes add ho gaye!",
        "del_confirm":     "  Pakka delete & reset? (y/N): ",
        "exit_destroy":    "  👋 Old address destroy karke nikal rahe hain…",
        "pause":           "  ⏎ Enter dabao — menu par wapas…",
        "ev_expired":      "⌛ expire ho gaya → naya address: {addr}",
        "ev_mail":         "📩 {sender} — {subject}",
        "ev_changed":      "🔄 Address badla → {addr}",
        "cli_otp_timeout": "error: timeout — koi OTP nahi aaya",
        "cli_inbox_empty": "(inbox khaali)",
        "cli_deleted":     "deleted",
        "cli_err":         "error: {err}",
        "ap_desc":  "🥷 TempMail Ninja — 10 minute wali disposable email (menu + agent CLI)",
        "ap_new":   "naya address banao (optional custom USERNAME); stdout = sirf address",
        "ap_status": "address + time left + inbox count dikhao",
        "ap_inbox": "inbox ki list",
        "ap_otp":   "next OTP ka wait karo; stdout = sirf code",
        "ap_watch": "live event stream (mail/expiry)",
        "ap_delete": "account destroy karo",
        "ap_timeout": "--otp/--watch ke liye seconds",
        "ap_json":  "machine-readable JSON output",
        "live_inbox": "inbox",
        "otp_box": "🔑 OTP:",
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
