"""Reoa's schedule on a Linux server (HOSTING_PLAN.md, section 1): the jobs, their times, and the systemd units that
run them. `python install.py --linux` writes and starts the units; server.py shows the timers on the dashboard.

All times are UTC. Crawls are 8 and 16 hours apart; the view counts fill the hours between (tracker.ViewsPace pauses
them while a crawl runs). Each crawl starts at a random moment in its first 10 minutes, off the hour that many other
bots use. A run missed while the server was down is made up when it is back (Persistent=true). Locks keep two crawls
from running at once.

Each job reports to notify.py: a success clears its count of failures; the second failure in a row emails the admins.
"""

import shlex
import subprocess
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

BASE = Path(__file__).resolve().parent
PREFIX = "reoa"


@dataclass
class Job:
    key: str
    title: str
    when: str             # systemd OnCalendar
    args: list            # script and arguments, run with Python in Reoa's folder
    days: str             # for people
    mode: str = ""        # "full" or "quick" for crawls (the dashboard lists those)
    usage: bool = False
    random_delay: str = "10min"
    max_hours: int = 6
    extra: dict = field(default_factory=dict)

    @property
    def unit(self):
        return f"{PREFIX}-{self.key}"


JOBS = [
    Job("full", "Full crawl, then on-wiki usage", "Mon,Thu *-*-* 00:30:00 UTC",
        ["tracker.py", "--full", "--usage", "--log", "logs/scheduled.log"],
        "Monday and Thursday at 00:30 UTC", mode="full", usage=True),
    Job("quick-usage", "Quick check, then on-wiki usage", "Tue,Wed,Fri,Sat,Sun *-*-* 00:30:00 UTC",
        ["tracker.py", "--quick", "--usage", "--log", "logs/scheduled.log"],
        "Tuesday, Wednesday, Friday, Saturday and Sunday at 00:30 UTC", mode="quick", usage=True),
    Job("quick", "Quick check", "*-*-* 16:30:00 UTC",
        ["tracker.py", "--quick", "--log", "logs/scheduled.log"],
        "Every day at 16:30 UTC", mode="quick"),
    Job("views", "View counts", "*-*-* 02:00:00 UTC",
        ["tracker.py", "--views", "--until", "00:15", "--log", "logs/views.log"],
        "Every day from 02:00 to 00:15 UTC, paused while a crawl runs", random_delay="0", max_hours=23),
    Job("petscan", "Independent count with PetScan", "*-*-01 04:30:00 UTC",
        ["validate.py", "--petscan"], "On the 1st of every month at 04:30 UTC", max_hours=1),
]
BY_UNIT = {j.unit: j for j in JOBS}


def units(base, python, user):
    """{file name: contents} of every systemd unit: the web server, one service and timer per job, and the
    failure notice."""
    base, q = str(base), shlex.quote
    out = {f"{PREFIX}-web.service": f"""[Unit]
Description=Reoa website (dashboard, logins, report check)
After=network-online.target
Wants=network-online.target

[Service]
User={user}
WorkingDirectory={base}
ExecStart={q(python)} -u server.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
""", f"{PREFIX}-failed@.service": f"""[Unit]
Description=Reoa: note a failed job (%i) and email the admins after two in a row

[Service]
Type=oneshot
User={user}
WorkingDirectory={base}
ExecStart={q(python)} notify.py failed %i
"""}
    for j in JOBS:
        cmd = " ".join(q(a) for a in [python, "-u", *j.args])
        out[f"{j.unit}.service"] = f"""[Unit]
Description=Reoa: {j.title}
After=network-online.target
Wants=network-online.target
OnFailure={PREFIX}-failed@%n.service

[Service]
Type=oneshot
User={user}
WorkingDirectory={base}
ExecStart={cmd}
ExecStartPost={q(python)} notify.py ok %n
TimeoutStartSec={j.max_hours}h
Nice=5
"""
        out[f"{j.unit}.timer"] = f"""[Unit]
Description=Reoa: {j.title} ({j.days})

[Timer]
OnCalendar={j.when}
Persistent=true
RandomizedDelaySec={j.random_delay}

[Install]
WantedBy=timers.target
"""
    return out


def _systemd_time(value):
    """ISO UTC from systemctl's "Thu 2026-12-11 00:30:00 UTC" (or None)."""
    value = (value or "").strip()
    if not value or value == "n/a":
        return None
    parts = value.split()
    try:
        if len(parts) >= 3:
            dt = datetime.strptime(f"{parts[1]} {parts[2]}", "%Y-%m-%d %H:%M:%S")
            if len(parts) < 4 or parts[3] == "UTC":
                return dt.replace(tzinfo=timezone.utc).isoformat()
            # A local time zone: let the system convert it.
            out = subprocess.run(["date", "-u", "-d", value, "+%Y-%m-%dT%H:%M:%S+00:00"], capture_output=True,
                                 text=True, timeout=5).stdout.strip()
            return out or None
    except (ValueError, OSError, subprocess.SubprocessError):
        return None
    return None


def _show(unit, props):
    out = subprocess.run(["systemctl", "show", unit, *[f"--property={p}" for p in props]], capture_output=True,
                         text=True, timeout=10).stdout
    return dict(line.split("=", 1) for line in out.splitlines() if "=" in line)


def status():
    """The crawl timers for the dashboard, in the shape server.py gives for Windows tasks:
    [{name, state, next, last, result, mode, usage, days}]. Empty when systemd isn't there."""
    rows = []
    for j in JOBS:
        if not j.mode:
            continue
        try:
            t = _show(f"{j.unit}.timer", ["NextElapseUSecRealtime", "LastTriggerUSec", "UnitFileState"])
            s = _show(f"{j.unit}.service", ["Result", "ExecMainStatus", "ActiveState"])
        except (OSError, subprocess.SubprocessError):
            return []
        if not t:
            continue
        running = s.get("ActiveState") in ("activating", "active")
        rows.append({"name": j.title, "state": "Disabled" if t.get("UnitFileState") == "disabled" else "Ready",
                     "next": _systemd_time(t.get("NextElapseUSecRealtime")),
                     "last": _systemd_time(t.get("LastTriggerUSec")),
                     "result": 267009 if running else (0 if s.get("Result") == "success" else int(s.get("ExecMainStatus") or 1)),
                     "mode": j.mode, "usage": j.usage, "days": j.days})
    return rows
