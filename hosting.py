"""Settings for running Reoa as a website on a server (HOSTING_PLAN.md).

Hosted mode is off unless config.json has a "hosting" section with "enabled": true. With it off, Reoa behaves
exactly as on a PC: the server listens on 127.0.0.1:8777, has no login, closes itself when idle and opens the
browser. With it on:

  - every page and every data file needs a login (accounts.py), except the login and sign-up pages and the
    public report check at /verify;
  - crawls, donations and the gap finder's runs are for admins only;
  - the server stays up, listens where "bind" and "port" say (behind Caddy or nginx, which add HTTPS) and
    opens no browser.

config.json:
    "hosting": {
        "enabled": true,
        "bind": "127.0.0.1",                      where the web front end (Caddy) reaches Reoa
        "port": 8777,
        "public_url": "https://reoa.example.org", used in emails; https:// also makes the login cookie Secure
        "behind_proxy": true                      take the visitor's address from X-Forwarded-For (only
                                                  safe when Reoa is reachable only through the front end)
    }

secrets.json (never committed; readable only by the account Reoa runs as) holds the outgoing mail account:
    {"smtp": {"host": "smtp.gmail.com", "port": 587, "user": "...", "password": "app password",
              "from": "Reoa <...>", "security": "starttls"}}      security: starttls | ssl | none
"""

import json
from pathlib import Path

BASE = Path(__file__).resolve().parent
CONFIG = BASE / "config.json"
SECRETS = BASE / "secrets.json"

DEFAULTS = {"enabled": False, "bind": "127.0.0.1", "port": 8777, "public_url": "", "behind_proxy": True,
            "session_days": 14}


def _read(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}


def settings():
    """The hosting settings, with defaults filled in."""
    return {**DEFAULTS, **(_read(CONFIG).get("hosting") or {})}


def enabled():
    return bool(settings()["enabled"])


def public_url():
    return (settings()["public_url"] or "").rstrip("/")


def smtp():
    """The outgoing mail account from secrets.json, or None when none is set up."""
    s = _read(SECRETS).get("smtp") or {}
    return s if s.get("host") and s.get("from") else None
