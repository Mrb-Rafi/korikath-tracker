"""People who may use a hosted Reoa (HOSTING_PLAN.md, section 2): sign-up, approval, roles, logins.

Roles:     donor       an image donation's donor: sees that donation's figures and downloads its report, nothing
                       else. Created by an admin for a donation (create_donor); sets their own password from an
                       emailed link.
           member      sees everything, downloads reports
           admin       also starts crawls, changes donations, runs the gap finder, approves or rejects sign-ups,
                       disables members
           superadmin  also makes members admins and admins members. There is one, created here from the
                       command line; no one can create, change or disable it from the web.
States:    pending -> approved | rejected;  approved -> disabled -> approved

Stored in accounts.sqlite (standard library sqlite3) next to this file, never served and never committed.
Passwords are kept only as scrypt hashes with a salt of their own; session and reset tokens only as SHA-256
hashes, so a copy of the database lets no one log in. Every decision is written to the audit table.

    python accounts.py --create-superadmin "Name" email@example.org    (asks for the password)
    python accounts.py --list
    python accounts.py --audit [N]
    python accounts.py --set-password email@example.org                (asks for the password)
"""

import argparse
import contextlib
import getpass
import hashlib
import hmac
import re
import secrets
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

BASE = Path(__file__).resolve().parent
DB = BASE / "accounts.sqlite"

ROLES = ("donor", "member", "admin", "superadmin")
STATUSES = ("pending", "approved", "rejected", "disabled")
SCRYPT = {"n": 2 ** 14, "r": 8, "p": 1}
MIN_PASSWORD = 10
RESET_HOURS = 24
WELCOME_HOURS = 7 * 24  # a new donor login's link to set its password
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
    pw TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'member',
    status TEXT NOT NULL DEFAULT 'pending',
    reason TEXT NOT NULL DEFAULT '',
    notify INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    decided_by INTEGER,
    decided_at TEXT,
    note TEXT NOT NULL DEFAULT '',
    last_login TEXT,
    donation TEXT
);
CREATE TABLE IF NOT EXISTS sessions (
    token TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    expires REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS resets (
    token TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL,
    expires REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY,
    at TEXT NOT NULL,
    actor INTEGER,
    action TEXT NOT NULL,
    target INTEGER,
    detail TEXT NOT NULL DEFAULT ''
);
"""

PUBLIC_FIELDS = ("id", "name", "email", "role", "status", "reason", "notify", "created_at", "decided_by",
                 "decided_at", "note", "last_login", "donation")


class Refused(Exception):
    """An action the person may not take, or input that isn't acceptable. The message is shown to them."""


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@contextlib.contextmanager
def connect(db=None):
    """A connection that commits (or rolls back) and is closed at the end of the `with` block."""
    con = sqlite3.connect(str(db or DB), timeout=10)
    try:
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA journal_mode=WAL")
        con.executescript(SCHEMA)
        if "donation" not in {r[1] for r in con.execute("PRAGMA table_info(users)")}:  # databases made before donors
            con.execute("ALTER TABLE users ADD COLUMN donation TEXT")
        with con:
            yield con
    finally:
        con.close()


def _token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def hash_password(password):
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, dklen=32, **SCRYPT)
    return f"scrypt${SCRYPT['n']}${SCRYPT['r']}${SCRYPT['p']}${salt.hex()}${digest.hex()}"


def check_password(password, stored):
    try:
        _, n, r, p, salt, digest = stored.split("$")
        got = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p), dklen=32)
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(got.hex(), digest)


_DUMMY = hash_password(secrets.token_hex(8))  # compared against for unknown emails, so timing doesn't tell


def public(row):
    return {k: row[k] for k in PUBLIC_FIELDS} if row else None


def _audit(con, actor, action, target=None, detail=""):
    con.execute("INSERT INTO audit (at, actor, action, target, detail) VALUES (?, ?, ?, ?, ?)",
                (now_iso(), actor, action, target, detail))


def _check_password_rules(password):
    if not isinstance(password, str) or len(password) < MIN_PASSWORD:
        raise Refused(f"Use a password of at least {MIN_PASSWORD} characters.")
    if len(password) > 200:
        raise Refused("That password is too long (200 characters at most).")


def _clean(text, limit, what, required=True):
    text = (text or "").strip() if isinstance(text, str) else ""
    if required and not text:
        raise Refused(f"Enter your {what}.")
    if len(text) > limit:
        raise Refused(f"The {what} is too long ({limit} characters at most).")
    return text


def _clean_email(email):
    email = _clean(email, 254, "email address")
    if not EMAIL_RE.match(email):
        raise Refused("That doesn't look like an email address.")
    return email


# ------------------------------------------------------------------ sign-up and login

def sign_up(name, email, password, reason, db=None):
    """A new pending account. Returns it (without the password hash)."""
    name = _clean(name, 100, "name")
    email = _clean_email(email)
    reason = _clean(reason, 1000, "reason for needing access")
    _check_password_rules(password)
    with connect(db) as con:
        if con.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
            raise Refused("There is already an account or a request with this email address. Log in, or ask for a "
                          "new password.")
        cur = con.execute("INSERT INTO users (name, email, pw, reason, created_at) VALUES (?, ?, ?, ?, ?)",
                          (name, email, hash_password(password), reason, now_iso()))
        _audit(con, cur.lastrowid, "sign-up", cur.lastrowid)
        return public(con.execute("SELECT * FROM users WHERE id = ?", (cur.lastrowid,)).fetchone())


def authenticate(email, password, db=None):
    """The account if the email and password match (whatever its status), else None."""
    with connect(db) as con:
        row = con.execute("SELECT * FROM users WHERE email = ?", ((email or "").strip(),)).fetchone()
        if not row:
            check_password(password or "", _DUMMY)
            return None
        if not check_password(password or "", row["pw"]):
            return None
        con.execute("UPDATE users SET last_login = ? WHERE id = ?", (now_iso(), row["id"]))
        return public(row)


def new_session(user_id, days, db=None):
    token = secrets.token_urlsafe(32)
    with connect(db) as con:
        con.execute("DELETE FROM sessions WHERE expires < ?", (time.time(),))
        con.execute("INSERT INTO sessions (token, user_id, created_at, expires) VALUES (?, ?, ?, ?)",
                    (_token_hash(token), user_id, now_iso(), time.time() + days * 86400))
    return token


def session_user(token, days, db=None):
    """The account a session cookie belongs to (and keeps the session alive for `days` more), or None."""
    if not token:
        return None
    h = _token_hash(token)
    with connect(db) as con:
        row = con.execute("SELECT u.* FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.token = ? AND s.expires > ?",
                          (h, time.time())).fetchone()
        if not row:
            return None
        con.execute("UPDATE sessions SET expires = ? WHERE token = ?", (time.time() + days * 86400, h))
        return public(row)


def end_session(token, db=None):
    if token:
        with connect(db) as con:
            con.execute("DELETE FROM sessions WHERE token = ?", (_token_hash(token),))


def _end_all_sessions(con, user_id):
    con.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))


# ------------------------------------------------------------------ the person's own account

def change_password(user_id, old, new, db=None):
    _check_password_rules(new)
    with connect(db) as con:
        row = con.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if not row or not check_password(old or "", row["pw"]):
            raise Refused("Your current password isn't right.")
        con.execute("UPDATE users SET pw = ? WHERE id = ?", (hash_password(new), user_id))
        _end_all_sessions(con, user_id)
        _audit(con, user_id, "password-changed", user_id)


def set_notify(user_id, on, db=None):
    with connect(db) as con:
        con.execute("UPDATE users SET notify = ? WHERE id = ?", (1 if on else 0, user_id))


def make_reset(email, db=None, hours=RESET_HOURS):
    """(account, one-time token) for a password reset by email, or (None, None) if no account has this email.
    The token works once, for `hours`."""
    with connect(db) as con:
        row = con.execute("SELECT * FROM users WHERE email = ?", ((email or "").strip(),)).fetchone()
        if not row:
            return None, None
        token = secrets.token_urlsafe(32)
        con.execute("DELETE FROM resets WHERE user_id = ? OR expires < ?", (row["id"], time.time()))
        con.execute("INSERT INTO resets (token, user_id, expires) VALUES (?, ?, ?)",
                    (_token_hash(token), row["id"], time.time() + hours * 3600))
        _audit(con, None, "password-reset-requested", row["id"])
        return public(row), token


def use_reset(token, new, db=None):
    _check_password_rules(new)
    with connect(db) as con:
        row = con.execute("SELECT * FROM resets WHERE token = ? AND expires > ?",
                          (_token_hash(token or ""), time.time())).fetchone()
        if not row:
            raise Refused("This link has expired or was already used. Ask for a new one.")
        con.execute("DELETE FROM resets WHERE user_id = ?", (row["user_id"],))
        con.execute("UPDATE users SET pw = ? WHERE id = ?", (hash_password(new), row["user_id"]))
        _end_all_sessions(con, row["user_id"])
        _audit(con, row["user_id"], "password-reset", row["user_id"])
        return public(con.execute("SELECT * FROM users WHERE id = ?", (row["user_id"],)).fetchone())


# ------------------------------------------------------------------ admins' actions

def is_admin(user):
    return bool(user) and user["status"] == "approved" and user["role"] in ("admin", "superadmin")


def is_superadmin(user):
    return bool(user) and user["status"] == "approved" and user["role"] == "superadmin"


def get(user_id, db=None):
    with connect(db) as con:
        return public(con.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone())


def list_users(db=None):
    with connect(db) as con:
        return [public(r) for r in con.execute("SELECT * FROM users ORDER BY status = 'pending' DESC, created_at DESC")]


def pending_count(db=None):
    with connect(db) as con:
        return con.execute("SELECT COUNT(*) FROM users WHERE status = 'pending'").fetchone()[0]


def admins_to_notify(db=None):
    with connect(db) as con:
        return [public(r) for r in con.execute(
            "SELECT * FROM users WHERE status = 'approved' AND role IN ('admin', 'superadmin') AND notify = 1")]


def _target(con, actor, user_id):
    if not is_admin(actor):
        raise Refused("Only admins can do that.")
    row = con.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if not row:
        raise Refused("No such account.")
    if row["role"] == "superadmin":
        raise Refused("The super admin's account can't be changed from here.")
    if row["id"] == actor["id"]:
        raise Refused("You can't change your own access.")
    if row["role"] == "admin" and not is_superadmin(actor):
        raise Refused("Only the super admin can change an admin's access.")
    return row


def check_can_change(actor, user_id, db=None):
    """The account `actor` may act on (as a dict), or Refused."""
    with connect(db) as con:
        return public(_target(con, actor, user_id))


def decide(actor, user_id, approve, note="", db=None):
    """Approve or reject a pending request."""
    note = _clean(note, 500, "note", required=False)
    with connect(db) as con:
        row = _target(con, actor, user_id)
        if row["status"] != "pending":
            raise Refused("This request has already been decided.")
        status = "approved" if approve else "rejected"
        con.execute("UPDATE users SET status = ?, decided_by = ?, decided_at = ?, note = ? WHERE id = ?",
                    (status, actor["id"], now_iso(), note, user_id))
        _audit(con, actor["id"], "approved" if approve else "rejected", user_id, note)
        return public(con.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone())


def set_access(actor, user_id, enabled, note="", db=None):
    """Disable an approved account (its sessions end at once) or give a disabled or rejected one access again."""
    note = _clean(note, 500, "note", required=False)
    with connect(db) as con:
        row = _target(con, actor, user_id)
        if enabled and row["status"] not in ("disabled", "rejected"):
            raise Refused("This account already has access, or is still waiting for a decision.")
        if not enabled and row["status"] != "approved":
            raise Refused("Only an account with access can be disabled.")
        con.execute("UPDATE users SET status = ?, decided_by = ?, decided_at = ?, note = ? WHERE id = ?",
                    ("approved" if enabled else "disabled", actor["id"], now_iso(), note, user_id))
        if not enabled:
            _end_all_sessions(con, user_id)
        _audit(con, actor["id"], "enabled" if enabled else "disabled", user_id, note)
        return public(con.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone())


def create_donor(actor, donation_id, name, email, db=None):
    """A login for a donation's donor: approved at once, with no usable password until they set one from the
    link (make_reset with WELCOME_HOURS). Admins only."""
    if not is_admin(actor):
        raise Refused("Only admins can do that.")
    donation_id = _clean(donation_id, 64, "donation")
    name = _clean(name, 100, "name")
    email = _clean_email(email)
    with connect(db) as con:
        if con.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
            raise Refused("There is already an account with this email address.")
        cur = con.execute("INSERT INTO users (name, email, pw, role, status, reason, created_at, decided_by, decided_at, "
                          "donation) VALUES (?, ?, ?, 'donor', 'approved', 'donor login', ?, ?, ?, ?)",
                          (name, email, "unset", now_iso(), actor["id"], now_iso(), donation_id))
        _audit(con, actor["id"], "donor-login-created", cur.lastrowid, donation_id)
        return public(con.execute("SELECT * FROM users WHERE id = ?", (cur.lastrowid,)).fetchone())


def set_role(actor, user_id, role, db=None):
    """Make an approved member an admin, or an admin a member. Super admin only."""
    if not is_superadmin(actor):
        raise Refused("Only the super admin can make or remove admins.")
    if role not in ("member", "admin"):
        raise Refused("Unknown role.")
    with connect(db) as con:
        row = _target(con, actor, user_id)
        if row["role"] == "donor":
            raise Refused("A donor login can't be made an admin. Ask them to request access as a member.")
        if row["status"] != "approved":
            raise Refused("Only an account with access can be made an admin.")
        con.execute("UPDATE users SET role = ? WHERE id = ?", (role, user_id))
        _audit(con, actor["id"], f"role-{role}", user_id)
        return public(con.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone())


def audit_log(limit=200, db=None):
    with connect(db) as con:
        return [dict(r) for r in con.execute(
            "SELECT a.*, ua.name AS actor_name, ut.name AS target_name FROM audit a "
            "LEFT JOIN users ua ON ua.id = a.actor LEFT JOIN users ut ON ut.id = a.target "
            "ORDER BY a.id DESC LIMIT ?", (limit,))]


# ------------------------------------------------------------------ command line (on the server)

def create_superadmin(name, email, password, db=None):
    name = _clean(name, 100, "name")
    email = _clean_email(email)
    _check_password_rules(password)
    with connect(db) as con:
        if con.execute("SELECT 1 FROM users WHERE role = 'superadmin'").fetchone():
            raise Refused("There is already a super admin.")
        if con.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
            raise Refused("An account with this email already exists.")
        cur = con.execute("INSERT INTO users (name, email, pw, role, status, reason, created_at, decided_at) "
                          "VALUES (?, ?, ?, 'superadmin', 'approved', 'created on the server', ?, ?)",
                          (name, email, hash_password(password), now_iso(), now_iso()))
        _audit(con, None, "superadmin-created", cur.lastrowid, "command line")
        return public(con.execute("SELECT * FROM users WHERE id = ?", (cur.lastrowid,)).fetchone())


def _ask_password():
    pw = getpass.getpass("Password: ")
    if pw != getpass.getpass("Again: "):
        raise Refused("The two passwords differ.")
    return pw


def main(argv=None):
    ap = argparse.ArgumentParser(description="Accounts of a hosted Reoa.")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--create-superadmin", nargs=2, metavar=("NAME", "EMAIL"))
    g.add_argument("--list", action="store_true")
    g.add_argument("--audit", nargs="?", type=int, const=50, metavar="N")
    g.add_argument("--set-password", metavar="EMAIL", help="set someone's password (ends their sessions)")
    a = ap.parse_args(argv)
    try:
        if a.create_superadmin:
            u = create_superadmin(*a.create_superadmin, _ask_password())
            print(f"Super admin created: {u['name']} <{u['email']}>")
        elif a.list:
            for u in list_users():
                print(f"{u['id']:>4}  {u['status']:<9} {u['role']:<10} {u['name']} <{u['email']}>  since {u['created_at']}")
        elif a.audit is not None:
            for e in reversed(audit_log(a.audit)):
                print(f"{e['at']}  {e['action']:<26} by {e['actor_name'] or '-'}  on {e['target_name'] or '-'}  {e['detail']}")
        elif a.set_password:
            pw = _ask_password()
            _check_password_rules(pw)
            with connect() as con:
                row = con.execute("SELECT id FROM users WHERE email = ?", (a.set_password,)).fetchone()
                if not row:
                    raise Refused("No account with that email.")
                con.execute("UPDATE users SET pw = ? WHERE id = ?", (hash_password(pw), row["id"]))
                _end_all_sessions(con, row["id"])
                _audit(con, None, "password-set", row["id"], "command line")
            print("Password set; their sessions were ended.")
    except Refused as e:
        sys.exit(str(e))


if __name__ == "__main__":
    main()
