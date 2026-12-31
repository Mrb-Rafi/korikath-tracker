"""What Reoa needs from a Linux PC, in place of the Windows parts: the schedule (systemd user timers), the menu and
Desktop shortcuts, and keeping the PC awake while a job runs. install.py, server.py and tracker.py use it; the jobs,
their times and their limits are the same as on Windows.

    python3 install.py                     set everything up (writes the units and shortcuts below)
    systemctl --user list-timers 'reoa-*'  the schedule
    systemctl --user start reoa-quick      run a scheduled job now
"""

import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

BASE = Path(__file__).resolve().parent
UNITS = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "systemd" / "user"
SHARE = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")

# unit, name, days (systemd), which time, tracker.py arguments, longest run in hours, description
JOBS = [
    ("reoa-full", "Reoa (weekly full crawl)", "Mon", "crawl",
     ["--full", "--usage", "--log", "logs/scheduled.log"], 2,
     "Full crawl of Category:Project Korikath; updates the dashboard"),
    ("reoa-quick", "Reoa (daily quick check)", "Tue..Sun", "crawl",
     ["--quick", "--usage", "--log", "logs/scheduled.log"], 2,
     "Quick check of Category:Project Korikath; updates the dashboard"),
    ("reoa-views", "Reoa (daily views)", "Mon..Sun", "views",
     ["--views", "--log", "logs/views.log"], 23,
     "View counts of Korikath files (1/30 of the files a day); updates the dashboard"),
]


def _systemctl(*args, check=False):
    out = subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True, timeout=30)
    if check and out.returncode:
        raise SystemExit(out.stderr.strip() or f"systemctl --user {' '.join(args)} failed")
    return out.stdout.strip()


def _unit_quote(text):
    """An argument for ExecStart: systemd expands % and $ and splits at spaces."""
    return '"' + str(text).replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%").replace("$", "$$") + '"'


def unit_files(times, python=sys.executable, base=BASE):
    """{file name: contents} of the service and timer of every job. times: {"crawl": "09:00", "views": "11:00"}."""
    out = {}
    for unit, name, days, at, args, hours, desc in JOBS:
        command = " ".join(_unit_quote(a) for a in [python, "-u", Path(base) / "tracker.py", *args])
        out[f"{unit}.service"] = (
            f"# Written by install.py\n[Unit]\nDescription={name}: {desc}\n\n"
            f"[Service]\nType=oneshot\nWorkingDirectory={str(base).replace('%', '%%')}\nExecStart={command}\n"
            f"TimeoutStartSec={hours}h\n")
        # Persistent: a run missed while the PC was off starts as soon as it is on again.
        out[f"{unit}.timer"] = (
            f"# Written by install.py\n[Unit]\nDescription={name}\n\n"
            f"[Timer]\nOnCalendar={days} *-*-* {times[at]}:00\nPersistent=true\n\n"
            "[Install]\nWantedBy=timers.target\n")
    return out


def make_schedule(times):
    UNITS.mkdir(parents=True, exist_ok=True)
    for name, text in unit_files(times).items():
        (UNITS / name).write_text(text, encoding="utf-8")
    _systemctl("daemon-reload", check=True)
    timers = [f"{job[0]}.timer" for job in JOBS]
    _systemctl("enable", *timers, check=True)
    _systemctl("restart", *timers, check=True)  # restart: takes up a changed time
    print("Scheduled tasks:")
    for t in scheduled_tasks():
        at = datetime.fromisoformat(t["next"]).astimezone() if t["next"] else None
        print(f"  {t['name']} - next run {at:%a %d %b %Y %H:%M}" if at else f"  {t['name']} - no next run")


def _iso(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat(timespec="seconds")


def _last_recorded(args):
    """(started, result) of a job's latest scheduled run from the run records, which outlive a restart of the PC."""
    job = {"--full": "full+usage", "--quick": "quick+usage", "--views": "views"}[args[0]]
    for f in sorted((BASE / "runs").glob(f"*-{job}.json"), reverse=True):
        try:
            rec = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if rec.get("trigger") == "scheduled task":
            return rec["started_at"], 1 if rec.get("status") == "failed" else 0
    return None, None


def scheduled_tasks():
    """Next and last run of the scheduled jobs, in the form the dashboard reads (as Windows reports its tasks)."""
    timers = {t["unit"]: t for t in json.loads(_systemctl("list-timers", "--all", "--output=json", "reoa-*") or "[]")}
    out = []
    for unit, name, _, _, args, _, _ in JOBS:
        if not (UNITS / f"{unit}.timer").exists():
            continue
        service = dict(line.split("=", 1) for line in _systemctl(
            "show", f"{unit}.service", "--timestamp=unix", "-p", "ActiveState,Result,ExecMainStatus,ExecMainStartTimestamp"
        ).splitlines() if "=" in line)
        started = service.get("ExecMainStartTimestamp", "").lstrip("@")
        if started.isdigit() and int(started):
            last = _iso(int(started))
            if service["ActiveState"] == "activating":
                result = 267009  # Windows' code for "running now", which the dashboard knows
            else:
                result = 0 if service["Result"] == "success" else int(service["ExecMainStatus"]) or 1
        else:
            last, result = _last_recorded(args)
        enabled = _systemctl("is-active", f"{unit}.timer") == "active"
        due = (timers.get(f"{unit}.timer") or {}).get("next")
        out.append({"name": name, "state": "Ready" if enabled else "Disabled", "args": " ".join(["tracker.py", *args]),
                    "next": _iso(due / 1e6) if due else None, "last": last, "result": result})
    return out


def _desktop_quote(text):
    """An argument for a .desktop file's Exec line."""
    for ch in '\\"`$':
        text = text.replace(ch, "\\" + ch)
    return '"' + text.replace("\\", "\\\\").replace("%", "%%") + '"'


def make_shortcuts(png):
    """Reoa in the applications menu and on the Desktop. png: the icon's contents."""
    icon = SHARE / "icons" / "hicolor" / "256x256" / "apps" / "reoa.png"
    icon.parent.mkdir(parents=True, exist_ok=True)
    icon.write_bytes(png)
    entry = ("[Desktop Entry]\nType=Application\nName=Reoa\nComment=Reoa: open the Project Korikath dashboard\n"
             f"Exec=/bin/sh {_desktop_quote(str(BASE / 'run.sh'))}\nIcon={icon}\nTerminal=false\nCategories=Office;\n")
    places = [SHARE / "applications" / "reoa.desktop"]
    if shutil.which("xdg-user-dir"):
        desktop = subprocess.run(["xdg-user-dir", "DESKTOP"], capture_output=True, text=True).stdout.strip()
        if desktop and Path(desktop).is_dir() and Path(desktop) != Path.home():
            places.append(Path(desktop) / "reoa.desktop")
    print("Shortcuts:")
    for path in places:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(entry, encoding="utf-8")
        path.chmod(0o755)
        print(f"  {path}")
    if len(places) > 1 and shutil.which("gio"):
        # Desktops ask before starting a new launcher unless it is marked as trusted (GNOME, then Xfce).
        import hashlib
        digest = hashlib.sha256(places[1].read_bytes()).hexdigest()
        for key, value in (("metadata::trusted", "true"), ("metadata::xfce-exe-checksum", digest)):
            subprocess.run(["gio", "set", "-t", "string", str(places[1]), key, value], capture_output=True)


def keep_awake():
    """Ask the desktop not to sleep from inactivity until this process ends. A helper process holds the request."""
    try:
        subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--hold-awake", str(os.getpid())],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass  # the job matters more than the request


def hold_awake(pid):
    why = "A Reoa job is running"
    held = None
    try:  # Xfce, KDE and others; the request lasts as long as this connection
        from gi.repository import Gio, GLib
        held = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        held.call_sync("org.freedesktop.PowerManagement", "/org/freedesktop/PowerManagement/Inhibit",
                       "org.freedesktop.PowerManagement.Inhibit", "Inhibit", GLib.Variant("(ss)", ("Reoa", why)),
                       None, Gio.DBusCallFlags.NONE, 5000, None)
    except Exception:
        wait = ["tail", f"--pid={pid}", "-f", "/dev/null"]
        if shutil.which("gnome-session-inhibit"):
            os.execvp("gnome-session-inhibit", ["gnome-session-inhibit", "--app-id", "Reoa", "--reason", why,
                                                "--inhibit", "suspend", *wait])
        if shutil.which("systemd-inhibit"):
            os.execvp("systemd-inhibit", ["systemd-inhibit", "--what=idle", "--who=Reoa", f"--why={why}", *wait])
        return
    while os.getppid() == pid:
        time.sleep(2)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--hold-awake"]:
        hold_awake(int(sys.argv[2]))
    else:
        print(json.dumps(scheduled_tasks(), indent=1))
