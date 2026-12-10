"""What server.py does differently in hosted mode (hosting.py, HOSTING_PLAN.md section 2): logins, sign-up and
approval, admin-only actions, the public report check, limits against abuse and the account bar on the dashboard.

server.py calls handle_get / handle_post first. They return True when they have answered the request (a page of
their own, a refusal, a redirect to the login page), and False when the request is allowed and server.py should
answer it as usual. In local mode server.py never calls them.
"""

import hashlib
import json
import os
import re
import threading
import time
import urllib.parse
from collections import defaultdict, deque
from http.cookies import SimpleCookie

from pathlib import Path

import accounts
import hosting
import mailer
import web_pages

BASE = Path(__file__).resolve().parent
COOKIE = "reoa_session"
MAX_VERIFY_PDF = 20 * 1024 * 1024
REPORT_ID_RE = re.compile(r"^KRK-[A-Z]-\d{8}-\d{4}Z-[0-9a-f]{8}$")

PUBLIC_PAGES = {"/login": web_pages.login_page, "/signup": web_pages.signup_page, "/forgot": web_pages.forgot_page,
                "/reset": web_pages.reset_page, "/verify": web_pages.verify_page}
PUBLIC_FILES = {"/favicon.ico", "/api/ping"}
PUBLIC_POSTS = {"/auth/login", "/auth/signup", "/auth/forgot", "/auth/reset", "/auth/logout", "/verify/id", "/verify/pdf"}
# Changes to the data or work on Wikimedia's servers: admins only. Members can read everything and download PDFs.
ADMIN_POSTS = {"/api/crawl/quick", "/api/crawl/full", "/api/crawl/usage", "/api/donations", "/api/gaps/run",
               "/api/gaps/track", "/api/admin/users"}
PDF_PATHS = {"/api/report.pdf", "/api/gaps/pdf", "/api/export.pdf"}


# ------------------------------------------------------------------ limits against abuse

class Limiter:
    """At most `limit` events per key in `window` seconds (kept in memory; a restart forgets them)."""

    def __init__(self, limit, window):
        self.limit, self.window = limit, window
        self.events = defaultdict(deque)
        self.lock = threading.Lock()

    def _trim(self, q, now):
        while q and q[0] <= now - self.window:
            q.popleft()

    def blocked(self, key):
        with self.lock:
            q = self.events[key]
            self._trim(q, time.monotonic())
            return len(q) >= self.limit

    def hit(self, key):
        with self.lock:
            q = self.events[key]
            now = time.monotonic()
            self._trim(q, now)
            q.append(now)

    def clear(self, key):
        with self.lock:
            self.events.pop(key, None)


FAILED_LOGIN_EMAIL = Limiter(5, 15 * 60)
FAILED_LOGIN_IP = Limiter(20, 15 * 60)
SIGNUP_IP = Limiter(5, 3600)
SIGNUP_ALL = Limiter(30, 3600)
FORGOT_IP = Limiter(5, 3600)
FORGOT_EMAIL = Limiter(3, 3600)
VERIFY_IP = Limiter(10, 60)
making_pdf = set()  # ids of people whose PDF is being made: one at a time each
making_pdf_lock = threading.Lock()


# ------------------------------------------------------------------ helpers

def _days():
    return int(hosting.settings()["session_days"])


def client_ip(h):
    """The visitor's address: from X-Forwarded-For when Reoa sits behind the web front end (which adds the
    address it saw last), else the connection's own."""
    if hosting.settings()["behind_proxy"]:
        fwd = h.headers.get("X-Forwarded-For")
        if fwd:
            return fwd.split(",")[-1].strip()
    return h.client_address[0]


def session_token(h):
    c = SimpleCookie()
    try:
        c.load(h.headers.get("Cookie") or "")
    except Exception:  # noqa: BLE001 - a malformed cookie header is treated as none
        return None
    return c[COOKIE].value if COOKIE in c else None


def current_user(h):
    if not hasattr(h, "_reoa_user"):
        h._reoa_user = accounts.session_user(session_token(h), _days())
    return h._reoa_user


def cookie_header(token, max_age):
    secure = "; Secure" if hosting.public_url().startswith("https://") else ""
    return f"{COOKIE}={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age={max_age}{secure}"


def send_json(h, code, obj, headers=()):
    body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    h.send_response(code)
    h.send_header("Content-Type", "application/json; charset=utf-8")
    h.send_header("Cache-Control", "no-store")
    for k, v in headers:
        h.send_header(k, v)
    h.send_header("Content-Length", str(len(body)))
    h.end_headers()
    h.wfile.write(body)
    return True


def send_page(h, code, page):
    body = page.encode("utf-8")
    h.send_response(code)
    h.send_header("Content-Type", "text/html; charset=utf-8")
    h.send_header("Cache-Control", "no-store")
    h.send_header("Content-Length", str(len(body)))
    h.end_headers()
    h.wfile.write(body)
    return True


def redirect(h, where):
    h.send_response(303)
    h.send_header("Location", where)
    h.send_header("Cache-Control", "no-store")
    h.send_header("Content-Length", "0")
    h.end_headers()
    return True


def read_json(h, limit=100_000):
    try:
        n = int(h.headers.get("Content-Length") or 0)
        return json.loads(h.rfile.read(n).decode("utf-8")) if 0 < n <= limit else {}
    except (ValueError, UnicodeDecodeError):
        return {}


def security_headers(h):
    """Added to every answer in hosted mode."""
    h.send_header("X-Content-Type-Options", "nosniff")
    h.send_header("X-Frame-Options", "DENY")
    h.send_header("Referrer-Policy", "same-origin")


def same_origin(h):
    """A POST must come from Reoa's own pages: the X-Reoa header (which needs a CORS preflight that is never
    approved) and, when the browser sends one, an Origin matching this site."""
    if h.headers.get("X-Reoa") != "1":
        return False
    origin = h.headers.get("Origin")
    if not origin:
        return True
    allowed = {hosting.public_url()} if hosting.public_url() else set()
    host = h.headers.get("Host")
    if host:
        allowed |= {f"http://{host}", f"https://{host}"}
    return origin.rstrip("/") in allowed


# ------------------------------------------------------------------ GET

def handle_get(h, path):
    if path in PUBLIC_FILES:
        return False
    if path in PUBLIC_PAGES:
        if path == "/login" and (u := current_user(h)) and u["status"] == "approved":
            return redirect(h, "/")
        return send_page(h, 200, PUBLIC_PAGES[path]())
    user = current_user(h)
    is_api = path.startswith("/api/")
    if not user:
        if is_api or not (path == "/" or path.endswith(".html") or "." not in path.rsplit("/", 1)[-1]):
            return send_json(h, 401, {"error": "Log in first."})
        return redirect(h, "/login" + ("" if path == "/" else "?next=" + urllib.parse.quote(path)))
    if user["status"] != "approved":
        if is_api:
            return send_json(h, 403, {"error": "Your account doesn't have access."})
        return send_page(h, 403, web_pages.waiting_page(user))
    if user["role"] == "donor":
        return _donor_get(h, path, user)
    if path == "/donor":
        return redirect(h, "/")
    if path == "/account":
        return send_page(h, 200, web_pages.account_page(user))
    if path == "/api/me":
        return send_json(h, 200, {"user": user, "pending": accounts.pending_count() if accounts.is_admin(user) else None})
    if path in ("/admin/users", "/api/admin/users"):
        if not accounts.is_admin(user):
            return send_json(h, 403, {"error": "Only admins can see this."}) if is_api else send_page(
                h, 403, web_pages.layout("Admins only", "<h1>Admins only</h1><p>This page is for Reoa's admins.</p>", user=user))
        if is_api:
            import donations
            return send_json(h, 200, {"users": accounts.list_users(), "audit": accounts.audit_log(100),
                                      "donations": [{k: x.get(k, "") for k in ("id", "donor", "title", "category")}
                                                    for x in donations.load()]})
        return send_page(h, 200, web_pages.admin_page(user))
    if path in PDF_PATHS:
        return _one_pdf_at_a_time(h, user)
    return False


# ------------------------------------------------------------------ donors

_figures = {"mtime": None, "items": {}, "crawl_at": None}
_figures_lock = threading.Lock()


def donation_figures(did):
    """(the donation's figures as the dashboard has them, the crawl they're from). Read from dashboard.html, so
    they are exactly what admins and members see; re-read only when the dashboard is rebuilt."""
    f = BASE / "dashboard.html"
    try:
        mtime = os.stat(f).st_mtime
    except FileNotFoundError:
        return None, None
    with _figures_lock:
        if _figures["mtime"] != mtime:
            text = f.read_text(encoding="utf-8")
            start = text.index("const DATA = ") + len("const DATA = ")
            data, _ = json.JSONDecoder().raw_decode(text[start:])
            items = {}
            for d in (data.get("donations") or {}).get("items") or []:
                items[d["id"]] = {k: v for k, v in d.items() if k not in ("notes", "reference")}
            _figures.update(mtime=mtime, items=items, crawl_at=(data.get("snapshot") or {}).get("taken_at"))
        return _figures["items"].get(did), _figures["crawl_at"]


def _donor_get(h, path, user):
    """A donor sees their own donation and its report, and their account; nothing else."""
    if path in ("/", "/dashboard.html"):
        return redirect(h, "/donor")
    if path == "/donor":
        d, crawl_at = donation_figures(user["donation"])
        return send_page(h, 200 if d else 404, web_pages.donor_page(user, d, crawl_at))
    if path == "/account":
        return send_page(h, 200, web_pages.account_page(user))
    if path == "/api/me":
        return send_json(h, 200, {"user": user, "pending": None})
    if path == "/api/report.pdf":
        q = urllib.parse.parse_qs(h.path.partition("?")[2])
        if q.get("donation") == [user["donation"]] and not q.get("user"):
            return _one_pdf_at_a_time(h, user)
    if path.startswith("/api/") or "." in path.rsplit("/", 1)[-1]:
        return send_json(h, 403, {"error": "A donor login shows only its own donation."})
    return redirect(h, "/donor")


def _one_pdf_at_a_time(h, user):
    """Each person makes one PDF at a time (they take a browser and 5-15 seconds each). Returns True (answered)
    when one of theirs is still being made; otherwise marks theirs as started and returns False. server.py
    calls pdf_done when it has answered."""
    with making_pdf_lock:
        if user["id"] in making_pdf:
            return send_json(h, 429, {"error": "Your previous PDF is still being made. Wait for it, then try again."})
        making_pdf.add(user["id"])
    h._reoa_pdf = user["id"]
    return False


def pdf_done(h):
    uid = getattr(h, "_reoa_pdf", None)
    if uid is not None:
        with making_pdf_lock:
            making_pdf.discard(uid)


def dashboard(h, body):
    """The dashboard page with the account bar on top, and the admins' controls hidden for members (the server
    refuses their requests anyway)."""
    user = current_user(h)
    admin = accounts.is_admin(user)
    pending = accounts.pending_count() if admin else 0
    esc = web_pages.esc
    links = [f"Signed in as <b>{esc(user['name'])}</b>"]
    if admin:
        links.append(f'<a href="/admin/users">Access{f" ({pending} waiting)" if pending else ""}</a>')
    links += ['<a href="/account">Your account</a>', '<a href="#" id="reoaLogout">Log out</a>']
    bar = (f'<div id="reoaAccountBar" style="font-size:12.5px;display:flex;gap:14px;justify-content:flex-end;'
           f'flex-wrap:wrap;padding:6px 20px;border-bottom:1px solid var(--border)">{" · ".join(links)}</div>')
    hide = "" if admin else """<style>
#startQuick, #startFull, #startUsage, #sec-dn-register, #dnEdit, #dnRemove, #gfForm, #gfTrackBtn,
a[href="#/donations/register"] { display: none !important; }
#sec-gf-new::after, .crawl-actions::before { content: "Crawls, donations and new searches are run by Reoa's admins.";
  display: block; color: var(--muted); font-size: 13px; margin: 6px 0; }
</style>"""
    script = ("<script>document.getElementById('reoaLogout').addEventListener('click', async (e) => { e.preventDefault();"
              " await fetch('/auth/logout', {method: 'POST', headers: {'X-Reoa': '1'}}); location.href = '/login'; });</script>")
    page = body.decode("utf-8")
    page = page.replace("<body>", "<body>" + bar + hide, 1)
    page = page.replace("</body>", script + "</body>", 1)
    return page.encode("utf-8")


# ------------------------------------------------------------------ POST

def handle_post(h, path):
    if not same_origin(h):
        return send_json(h, 403, {"error": "forbidden"})
    if path in PUBLIC_POSTS:
        return _public_post(h, path)
    user = current_user(h)
    if not user:
        return send_json(h, 401, {"error": "Log in first."})
    if user["status"] != "approved":
        return send_json(h, 403, {"error": "Your account doesn't have access."})
    if path == "/auth/password":
        d = read_json(h)
        try:
            accounts.change_password(user["id"], d.get("old"), d.get("password"))
        except accounts.Refused as e:
            return send_json(h, 400, {"error": str(e)})
        return send_json(h, 200, {"ok": True}, [("Set-Cookie", cookie_header("", 0))])
    if path == "/auth/notify":
        accounts.set_notify(user["id"], bool(read_json(h).get("on")))
        return send_json(h, 200, {"ok": True})
    if user["role"] == "donor":
        return send_json(h, 403, {"error": "A donor login shows only its own donation."})
    if path in ADMIN_POSTS and not accounts.is_admin(user):
        return send_json(h, 403, {"error": "Only admins can do that."})
    if path == "/api/admin/users":
        return _admin_action(h, user)
    if path in PDF_PATHS:
        return _one_pdf_at_a_time(h, user)
    return False


def _public_post(h, path):
    ip = client_ip(h)
    if path == "/auth/logout":
        accounts.end_session(session_token(h))
        return send_json(h, 200, {"ok": True}, [("Set-Cookie", cookie_header("", 0))])
    if path == "/auth/login":
        d = read_json(h)
        email = str(d.get("email") or "").strip().lower()
        if FAILED_LOGIN_EMAIL.blocked(email) or FAILED_LOGIN_IP.blocked(ip):
            return send_json(h, 429, {"error": "Too many failed tries. Wait 15 minutes, or ask for a new password."})
        user = accounts.authenticate(email, str(d.get("password") or ""))
        if not user:
            FAILED_LOGIN_EMAIL.hit(email)
            FAILED_LOGIN_IP.hit(ip)
            return send_json(h, 401, {"error": "Wrong email or password."})
        FAILED_LOGIN_EMAIL.clear(email)
        token = accounts.new_session(user["id"], _days())
        return send_json(h, 200, {"status": user["status"]}, [("Set-Cookie", cookie_header(token, _days() * 86400))])
    if path == "/auth/signup":
        if SIGNUP_IP.blocked(ip) or SIGNUP_ALL.blocked("all"):
            return send_json(h, 429, {"error": "Too many requests just now. Try again in an hour."})
        d = read_json(h)
        try:
            user = accounts.sign_up(d.get("name"), d.get("email"), d.get("password"), d.get("reason"))
        except accounts.Refused as e:
            return send_json(h, 400, {"error": str(e)})
        SIGNUP_IP.hit(ip)
        SIGNUP_ALL.hit("all")
        mailer.signup_request(user, accounts.admins_to_notify())
        return send_json(h, 200, {"ok": True})
    if path == "/auth/forgot":
        d = read_json(h)
        email = str(d.get("email") or "").strip().lower()
        if FORGOT_IP.blocked(ip) or FORGOT_EMAIL.blocked(email):
            return send_json(h, 429, {"error": "Too many requests just now. Try again in an hour."})
        FORGOT_IP.hit(ip)
        FORGOT_EMAIL.hit(email)
        user, token = accounts.make_reset(email)
        if user:
            mailer.password_reset(user, token)
        return send_json(h, 200, {"ok": True})  # the same answer either way: it doesn't tell who has an account
    if path == "/auth/reset":
        d = read_json(h)
        try:
            accounts.use_reset(d.get("token"), d.get("password"))
        except accounts.Refused as e:
            return send_json(h, 400, {"error": str(e)})
        return send_json(h, 200, {"ok": True})
    if path in ("/verify/id", "/verify/pdf"):
        if VERIFY_IP.blocked(ip):
            return send_json(h, 429, {"error": "Too many checks in a short time. Wait a minute."})
        VERIFY_IP.hit(ip)
        return _verify(h, path)
    return send_json(h, 404, {"error": "not found"})


def _donor_link(h, user, donation=None):
    """A link for a donor to choose their password: emailed when a mail account is set up, else given to the admin."""
    _, token = accounts.make_reset(user["email"], hours=accounts.WELCOME_HOURS)
    if hosting.smtp():
        import donations
        dn = donation or next((x for x in donations.load() if x["id"] == user["donation"]), {})
        mailer.donor_welcome(user, dn, token)
        return send_json(h, 200, {"user": user, "emailed": True})
    base = hosting.public_url() or f"http://{h.headers.get('Host', '')}"
    return send_json(h, 200, {"user": user, "emailed": False, "link": f"{base}/reset?token={token}"})


def _admin_action(h, actor):
    d = read_json(h)
    action, note = d.get("action"), d.get("note") or ""
    if action == "create-donor":
        import donations
        dn = next((x for x in donations.load() if x["id"] == d.get("donation")), None)
        if not dn:
            return send_json(h, 400, {"error": "No such donation."})
        try:
            u = accounts.create_donor(actor, dn["id"], d.get("name"), d.get("email"))
        except accounts.Refused as e:
            return send_json(h, 400, {"error": str(e)})
        return _donor_link(h, u, dn)
    try:
        uid = int(d.get("id"))
    except (TypeError, ValueError):
        return send_json(h, 400, {"error": "No account given."})
    try:
        if action in ("approve", "reject"):
            u = accounts.decide(actor, uid, action == "approve", note)
            mailer.decision(u, action == "approve", note if action == "reject" else "")
        elif action in ("disable", "enable"):
            u = accounts.set_access(actor, uid, action == "enable", note)
            if action == "enable":
                mailer.decision(u, True)
        elif action in ("admin", "member"):
            u = accounts.set_role(actor, uid, action)
        elif action == "donor-link":
            target = accounts.check_can_change(actor, uid)
            if target["role"] != "donor" or target["status"] != "approved":
                return send_json(h, 400, {"error": "That isn't an active donor login."})
            return _donor_link(h, target)
        elif action == "reset":
            target = accounts.check_can_change(actor, uid)
            u, token = accounts.make_reset(target["email"])
            if not hosting.smtp():
                return send_json(h, 409, {"error": "No mail account is set up on the server, so the link can't be "
                                                   "sent. Use accounts.py --set-password on the server instead."})
            mailer.password_reset(u, token)
        else:
            return send_json(h, 400, {"error": "Unknown action."})
    except accounts.Refused as e:
        return send_json(h, 400, {"error": str(e)})
    return send_json(h, 200, {"user": u})


def _verify(h, path):
    """Whether a report (by its PDF or its ID) was issued by Reoa, and its status. Nothing else is shown."""
    import issuance
    if path == "/verify/pdf":
        try:
            n = int(h.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        if n <= 0 or n > MAX_VERIFY_PDF:
            return send_json(h, 400, {"error": "Choose a PDF file (20 MB at most)."})
        digest = hashlib.sha256(h.rfile.read(n)).hexdigest()  # the file isn't kept
        match = [e for e in issuance.entries() if e["event"] == "issued" and e["pdf_sha256"] == digest]
        if not match:
            return send_json(h, 200, {"issued": False, "sha256": digest, "message":
                                      "No report in Reoa's register has this fingerprint. The file was not made by Reoa, "
                                      "or it was changed after it was issued."})
        e, with_subject = match[0], True
    else:
        rid = str(read_json(h).get("report_id") or "").strip()
        if not REPORT_ID_RE.match(rid):
            return send_json(h, 200, {"issued": False, "message": "That isn't a Reoa report ID (they look like "
                                                                  "KRK-P-20261105-1413Z-9a5386f2)."})
        e, _ = issuance.state_of(rid)
        if not e:
            return send_json(h, 200, {"issued": False, "message": "No report with this ID is in Reoa's register."})
        digest, with_subject = None, False
    _, sup = issuance.state_of(e["report_id"])
    try:
        iss = issuance.load_manifest(e["report_id"]).get("issuer") or {}
        issuer = ", ".join(x for x in (iss.get("name"), iss.get("role")) if x)
    except (FileNotFoundError, ValueError):
        issuer = ""
    problems = issuance.check_chain()
    msg = ("This file is exactly the PDF Reoa issued." if digest else
           "A report with this ID was issued. To be sure your copy is unchanged, check the file itself.")
    if problems:
        msg += " Warning: Reoa's register currently fails its own integrity check; ask the issuer."
    return send_json(h, 200, {
        "issued": True, "message": msg, "report_id": e["report_id"], "type": e["type"],
        "subject": e["subject"] if with_subject else None, "status": e["status"], "generated_at": e["generated_at"],
        "issuer": issuer, "sha256": digest,
        "superseded": {"by": sup["superseded_by"], "at": sup["at"], "reason": sup["reason"]} if sup else None})
