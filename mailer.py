"""Emails of a hosted Reoa (HOSTING_PLAN.md, section 2), sent through the account in secrets.json.

Mail is sent in the background, so a slow or failing mail server never holds up a page. Every message and
every failure is written to logs/mail.log (without its body). With no mail account set up nothing is sent; the
dashboard still shows sign-up requests, so none is lost.
"""

import smtplib
import ssl
import threading
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path

import hosting

BASE = Path(__file__).resolve().parent
LOG = BASE / "logs" / "mail.log"
_lock = threading.Lock()


def _log(line):
    LOG.parent.mkdir(exist_ok=True)
    with _lock, open(LOG, "a", encoding="utf-8") as f:
        f.write(f"{datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%SZ')}  {line}\n")


def _deliver(to, subject, body, cfg):
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = cfg["from"], to, subject
    msg.set_content(body)
    security = cfg.get("security", "starttls")
    port = int(cfg.get("port") or (465 if security == "ssl" else 587))
    try:
        if security == "ssl":
            server = smtplib.SMTP_SSL(cfg["host"], port, timeout=30, context=ssl.create_default_context())
        else:
            server = smtplib.SMTP(cfg["host"], port, timeout=30)
        with server:
            if security == "starttls":
                server.starttls(context=ssl.create_default_context())
            if cfg.get("user"):
                server.login(cfg["user"], cfg.get("password", ""))
            server.send_message(msg)
        _log(f"sent     to {to}: {subject}")
    except Exception as e:  # noqa: BLE001 - any failure is logged, never raised into a page
        _log(f"FAILED   to {to}: {subject} ({type(e).__name__}: {e})")


def send(to, subject, body, wait=False):
    """Send one email in the background (or now, with wait=True). Returns False when no mail account is set up."""
    cfg = hosting.smtp()
    if not cfg:
        _log(f"not sent (no mail account in secrets.json) to {to}: {subject}")
        return False
    if wait:
        _deliver(to, subject, body, cfg)
    else:
        threading.Thread(target=_deliver, args=(to, subject, body, cfg), daemon=True).start()
    return True


def _link(path):
    base = hosting.public_url()
    return f"{base}{path}" if base else path


SIGN_OFF = "\n\n-- \nReoa, statistics of Project Korikath\n"


def signup_request(user, admins):
    """Tell every admin (who hasn't turned these off) about a new request."""
    for a in admins:
        send(a["email"], f"Reoa: access request from {user['name']}",
             f"{user['name']} <{user['email']}> asked for access to Reoa.\n\n"
             f"Why they need it:\n{user['reason']}\n\n"
             f"Approve or reject it here:\n{_link('/admin/users')}\n\n"
             f"(You get these because you are an admin. You can turn them off on {_link('/account')}.)" + SIGN_OFF)


def decision(user, approved, note=""):
    if approved:
        body = (f"Hello {user['name']},\n\nYour request for access to Reoa was approved. You can log in now:\n"
                f"{_link('/login')}")
    else:
        body = f"Hello {user['name']},\n\nYour request for access to Reoa was not approved."
    if note:
        body += f"\n\nNote from the admin:\n{note}"
    send(user["email"], "Reoa: your access request was " + ("approved" if approved else "not approved"), body + SIGN_OFF)


def donor_welcome(user, donation, token):
    title = donation.get("title") or donation.get("category", "")
    send(user["email"], "Reoa: your login to follow your image donation",
         f"Hello {user['name']},\n\nProject Korikath has made you a login to Reoa, its statistics tool, so you can follow "
         f"how the images donated by {donation.get('donor', 'you')} ({title}) are used and seen.\n\n"
         f"Your username is this email address: {user['email']}\n"
         f"Choose your password here (the link works for 7 days):\n{_link('/reset?token=' + token)}\n\n"
         f"Then log in at {_link('/login')}." + SIGN_OFF)


def password_reset(user, token):
    send(user["email"], "Reoa: set a new password",
         f"Hello {user['name']},\n\nSomeone (probably you, or an admin for you) asked for a new password for your Reoa "
         f"account. Set one here within 24 hours:\n{_link('/reset?token=' + token)}\n\n"
         f"If you didn't ask for this, ignore this email: your password stays as it is." + SIGN_OFF)
