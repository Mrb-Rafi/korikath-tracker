"""Background searches of the gap finder for the dashboard's Where to photograph page, and where their requests
and results are kept. server.py calls these for /api/gaps/...

One search runs at a time, in a thread of the server. Requests are saved in gaps/requests/, results in
gaps/output/<name>/ (result.json, list1-3.csv, report.html), and Wikimedia's answers in gaps/cache/ for 7 days.
gaps/ is the gap finder's own working data: it isn't part of Reoa's statistics, isn't archived and isn't in git.
"""
import json
import re
import threading
import traceback
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

import gaps_collect
import gaps_finder
import gaps_output
import gaps_track
from gaps_client import Client

BASE = Path(__file__).resolve().parent
GAPS = BASE / "gaps"
REQUESTS = GAPS / "requests"
OUTPUT = GAPS / "output"
CACHE = GAPS / "cache"

_lock = threading.Lock()
_job = {"state": "idle", "log": [], "stem": None, "error": None, "started": None, "finished": None,
        "progress": 0.0, "stage": ""}


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def safe_name(name):
    """For folder and file names: letters, vowel signs and digits of any script stay (so Bangla names read
    correctly), the rest become _."""
    keep = "".join(ch if unicodedata.category(ch)[0] in "LMN" or ch in "-." else "_" for ch in name).strip("_.")
    while "__" in keep:
        keep = keep.replace("__", "_")
    return keep[:60] or "request"


def stem_ok(stem):
    """A plain folder name directly inside gaps/output/, so a request can't reach anywhere else. (Bangla names are
    fine: their vowel signs aren't word characters, so the check is on the path, not on the letters.)"""
    if not stem or ".." in stem or re.search(r'[/\\:*?"<>|]', stem):
        return False
    return (OUTPUT / stem).resolve().parent == OUTPUT.resolve()


_track = {"state": "idle", "log": [], "error": None, "started": None, "finished": None, "progress": 0.0, "stage": ""}


def status():
    with _lock:
        return dict(_job, log=list(_job["log"]))


def busy():
    """A search or a follow-up check is running (the server doesn't close itself while one is)."""
    with _lock:
        return _job["state"] == "running" or _track["state"] == "running"


# ---- Follow-up of earlier suggestions (gaps_track.py) ------------------------------------------------------------

def track_status():
    with _lock:
        return dict(_track, log=list(_track["log"]))


def tracking():
    """The last follow-up check (gaps/tracking.json), or None."""
    try:
        return json.loads(gaps_track.TRACKING.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _run_track():
    def log(line):
        with _lock:
            _track["log"].append(line)

    def progress(frac, stage):
        with _lock:
            _track["progress"] = max(_track["progress"], min(frac, 0.99))
            _track["stage"] = stage

    try:
        # a 6-hour cache: a check should see today's pages, but two checks in a row needn't ask twice
        gaps_track.check(Client(CACHE, ttl_days=0.25), log=log, progress=progress)
        state, error = "done", None
    except Exception as e:
        traceback.print_exc()
        state, error = "error", f"{type(e).__name__}: {e}"
    with _lock:
        _track.update(state=state, error=error, finished=now(), progress=1.0 if state == "done" else _track["progress"],
                      stage="Done" if state == "done" else _track["stage"])


def start_track():
    """Start a follow-up check in the background. Returns an error message, or None."""
    if not any(OUTPUT.glob("*/result.json")):
        return "There are no searches to follow up yet."
    with _lock:
        if _track["state"] == "running":
            return "A check is already running."
        _track.update(state="running", log=[], error=None, finished=None, progress=0.0, stage="Starting", started=now())
    threading.Thread(target=_run_track, daemon=True).start()
    return None


def _run(request, stem):
    def log(line):
        with _lock:
            _job["log"].append(line)

    def progress(frac, stage):
        with _lock:
            _job["progress"] = max(_job["progress"], min(frac, 0.99))  # never moves backwards
            _job["stage"] = stage

    try:
        result = gaps_finder.find_gaps(request, Client(CACHE), BASE, log=log, progress=progress)
        progress(0.99, "Saving the result")
        gaps_output.write(result, OUTPUT / stem)
        gaps_track.record_suggestions(result, stem)  # kept for good, so the follow-up knows when it was suggested
        im = result["impact"]
        log(f"Done: {im['subjects']:,} places with no photo, approximately {gaps_output.approx(im['views_day'])} "
            f"views a day without one.")
        state, error = "done", None
    except gaps_collect.AreaNotFound as e:
        state, error = "area", str(e)
    except Exception as e:  # shown in the dashboard; the details go to the server log
        traceback.print_exc()
        state, error = "error", f"{type(e).__name__}: {e}"
    with _lock:
        _job.update(state=state, error=error, finished=now(),
                    progress=1.0 if state == "done" else _job["progress"],
                    stage="Done" if state == "done" else _job["stage"])


def start(request):
    """Start a search in the background. Returns (stem, None), or (None, error message)."""
    if not isinstance(request, dict) or not request.get("areas"):
        return None, "Add at least one area."
    name = (request.get("name") or "").strip() or "Request"
    request["name"] = name
    stem = safe_name(name).lower()
    with _lock:
        if _job["state"] == "running":
            return None, "A search is already running. Wait for it to finish."
        _job.update(state="running", log=[], stem=stem, error=None, finished=None, progress=0.0, stage="Starting",
                    started=now())
    REQUESTS.mkdir(parents=True, exist_ok=True)
    (REQUESTS / f"{stem}.json").write_text(json.dumps(request, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    threading.Thread(target=_run, args=(request, stem), daemon=True).start()
    return stem, None


def runs():
    """Earlier results, newest first."""
    out = []
    for f in sorted(OUTPUT.glob("*/result.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            r = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        im = r.get("impact") or {}
        out.append({"stem": f.parent.name, "name": r["request"].get("name", f.parent.name),
                    "generated_at": r.get("generated_at"), "subjects": im.get("subjects"),
                    "views_day": im.get("views_day"), "areas": [a["name"] for a in r.get("areas", [])]})
    return out


def result_path(stem):
    """The result.json of an earlier search, or None."""
    p = OUTPUT / stem / "result.json"
    return p if stem_ok(stem) and p.exists() else None


def pdf_name(result, stem):
    when = result["generated_at"][:16].replace("T", "_").replace(":", "") + "Z"
    return f"Korikath_worklist_{safe_name(result['request'].get('name', stem))}_{when}.pdf"
