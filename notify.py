"""Failed scheduled jobs on the server (schedule.py): the second failure in a row of the same job emails the admins.

systemd runs this after every job:
    python notify.py ok UNIT        the job succeeded: its count of failures goes back to 0
    python notify.py failed UNIT    the job failed: count it, and on the second in a row email the admins

The counts are kept in logs/job_failures.json. One failure alone can be a passing network problem, so it only
goes in the log; two in a row are worth a look.
"""

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

BASE = Path(__file__).resolve().parent
STATE = BASE / "logs" / "job_failures.json"
NOTIFY_AT = 2


def _load():
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}


def _save(state):
    STATE.parent.mkdir(exist_ok=True)
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=1), encoding="utf-8")
    tmp.replace(STATE)


def _unit(name):
    return name.removesuffix(".service")


def _log_tail(job, lines=25):
    log = next((a for a in job.args if a.startswith("logs/")), None) if job else None
    if not log or not (BASE / log).exists():
        return ""
    text = (BASE / log).read_text(encoding="utf-8", errors="replace").splitlines()
    return "\n".join(text[-lines:])


def ok(unit):
    state = _load()
    if state.pop(_unit(unit), None) is not None:
        _save(state)


def failed(unit, send=None):
    """Count a failure; returns True when the admins were emailed."""
    import schedule
    unit = _unit(unit)
    state = _load()
    entry = state.get(unit) or {"count": 0}
    entry["count"] += 1
    entry["last"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    state[unit] = entry
    _save(state)
    if entry["count"] != NOTIFY_AT:
        return False
    job = schedule.BY_UNIT.get(unit)
    title = job.title if job else unit
    body = (f"Reoa's scheduled job \"{title}\" ({unit}) has failed {entry['count']} times in a row, most recently at "
            f"{entry['last']}.\n\nOn the server: journalctl -u {unit}.service, and the log in Reoa's folder.\n")
    tail = _log_tail(job)
    if tail:
        body += f"\nThe end of its log:\n\n{tail}\n"
    if send is None:
        import accounts
        import mailer

        def send(subject, text):
            for a in accounts.admins_to_notify():
                mailer.send(a["email"], subject, text + mailer.SIGN_OFF, wait=True)
    send(f"Reoa: \"{title}\" failed twice in a row", body)
    return True


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ("ok", "failed"):
        sys.exit("usage: python notify.py ok|failed UNIT")
    (ok if sys.argv[1] == "ok" else failed)(sys.argv[2])
