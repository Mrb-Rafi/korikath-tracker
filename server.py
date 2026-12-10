"""Small local web server for the dashboard (started by the Reoa shortcut).

A page opened straight from disk can't start programs, so the dashboard is served from
here instead, and its "Start quick check" / "Start full crawl" buttons ask this server to
start tracker.py in the background. Only this computer can connect (127.0.0.1). The
server closes itself after IDLE_MINUTES with no dashboard open.

    pythonw server.py      start (or reuse) the server and open the dashboard

Hosted mode (config.json "hosting", see hosting.py and HOSTING_PLAN.md): the same server runs as a website behind
a web front end that adds HTTPS. Logins, sign-up and approval, admin-only actions and the public report check are
in hosted.py; the server stays up and opens no browser. Without that setting nothing here changes.
"""

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
import donations  # noqa: E402
import exports  # noqa: E402
import gaps_jobs  # noqa: E402
import hosting  # noqa: E402
import report  # noqa: E402
import top_viewed  # noqa: E402
import tracker  # noqa: E402
import user_files  # noqa: E402

HOSTED = hosting.enabled()
if HOSTED:
    import hosted  # noqa: E402
BIND = hosting.settings()["bind"] if HOSTED else "127.0.0.1"
PORT = int(hosting.settings()["port"]) if HOSTED else 8777
DONATIONS_LOCK = threading.Lock()  # one change of the donations register at a time
URL = f"http://127.0.0.1:{PORT}/"
IDLE_MINUTES = 30
TASK_PREFIX = "Reoa"
NO_WINDOW = 0x08000000  # CREATE_NO_WINDOW: don't flash a console for helper processes
DETACHED = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP: crawl outlives the server
STATIC = {"/": ("dashboard.html", "text/html; charset=utf-8"),
          "/dashboard.html": ("dashboard.html", "text/html; charset=utf-8"),
          "/status.js": ("status.js", "text/javascript; charset=utf-8"),
          "/map_points.js": ("map_points.js", "text/javascript; charset=utf-8"),
          "/views_status.js": ("views_status.js", "text/javascript; charset=utf-8"),
          "/favicon.ico": ("reoa.ico", "image/x-icon"),
          "/usage_log.csv": ("usage_log.csv", "text/csv; charset=utf-8"),
          "/usage_current.csv": ("usage_current.csv", "text/csv; charset=utf-8"),
          "/removed_files.csv": ("removed_files.csv", "text/csv; charset=utf-8")}
CRAWL_ARGS = {"quick": ["--quick"], "full": ["--full"], "usage": ["--usage-only"]}

last_request = time.monotonic()
schedule_cache = {"at": 0.0, "data": None}


def pythonw():
    exe = Path(sys.executable)
    w = exe.with_name("pythonw.exe")
    return str(w if w.exists() else exe)


def scheduled_tasks():
    """Next and last run of the Windows scheduled tasks (cached for a minute)."""
    if os.name != "nt":
        # On a server the schedule is systemd's (schedule.py, HOSTING_PLAN.md section 1).
        if time.monotonic() - schedule_cache["at"] < 60 and schedule_cache["data"] is not None:
            return schedule_cache["data"]
        import schedule
        schedule_cache.update(at=time.monotonic(), data=schedule.status())
        return schedule_cache["data"]
    if time.monotonic() - schedule_cache["at"] < 60 and schedule_cache["data"] is not None:
        return schedule_cache["data"]
    ps = (f"Get-ScheduledTask -TaskName '{TASK_PREFIX}*' -ErrorAction SilentlyContinue | ForEach-Object {{ "
          "$i = $_ | Get-ScheduledTaskInfo; [pscustomobject]@{ name = $_.TaskName; state = [string]$_.State; "
          "args = [string]$_.Actions[0].Arguments; "
          "next = if ($i.NextRunTime) { $i.NextRunTime.ToUniversalTime().ToString('o') } else { $null }; "
          "last = if ($i.LastRunTime -and $i.LastRunTime.Year -gt 2000) { $i.LastRunTime.ToUniversalTime().ToString('o') } else { $null }; "
          "result = $i.LastTaskResult } } | ConvertTo-Json -Compress")
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True,
                             timeout=30, creationflags=NO_WINDOW).stdout.strip()
        data = json.loads(out) if out else []
        if isinstance(data, dict):
            data = [data]
        for t in data:
            t["mode"] = "full" if "--full" in (t.get("args") or "") else "quick"
            t["usage"] = "--usage" in (t.get("args") or "")
    except Exception:
        data = []
    schedule_cache.update(at=time.monotonic(), data=data)
    return data


def start_crawl(mode):
    if tracker.crawl_running():
        return False
    # Mark it as starting at once so the page reacts before tracker.py has loaded.
    tracker.write_status(running=True, phase="starting", mode=mode, categories=0, files=0,
                         started_at=time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime()))
    if os.name == "nt":
        subprocess.Popen([pythonw(), "-u", str(BASE / "tracker.py"), *CRAWL_ARGS[mode], "--log", "logs\\manual.log"],
                         cwd=BASE, creationflags=DETACHED | NO_WINDOW, close_fds=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:  # Linux server: its own session, so the crawl outlives a restart of the server
        subprocess.Popen([sys.executable, "-u", str(BASE / "tracker.py"), *CRAWL_ARGS[mode], "--log",
                          str(Path("logs") / "manual.log")], cwd=BASE, start_new_session=True, close_fds=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return True


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def end_headers(self):
        if HOSTED:
            hosted.security_headers(self)
        super().end_headers()

    def send(self, code, body, ctype="application/json"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        global last_request
        last_request = time.monotonic()
        path = self.path.split("?", 1)[0]
        if not HOSTED:
            return self.get(path)
        try:
            if not hosted.handle_get(self, path):
                return self.get(path)
        finally:
            hosted.pdf_done(self)

    def get(self, path):
        if path == "/api/ping":
            return self.send(200, {"app": "reoa"})
        if path == "/api/info":
            return self.send(200, {"running": tracker.crawl_running(), "schedule": scheduled_tasks()})
        if path == "/api/report.pdf":
            return self.send_report()
        if path == "/api/user-files":
            return self.send_user_files()
        if path == "/api/top-viewed":
            return self.send_top_viewed()
        if path.startswith("/api/gaps/"):
            return self.send_gaps(path)
        if path in STATIC:
            name, ctype = STATIC[path]
            f = BASE / name
            if not f.exists():
                if name in ("status.js", "views_status.js"):
                    return self.send(200, b"", ctype)
                return self.send(404, {"error": "not found"})
            body = f.read_bytes()
            if HOSTED and name == "dashboard.html":
                body = hosted.dashboard(self, body)
            if name.endswith(".csv"):
                # Download with a recognisable name instead of showing it in the browser.
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Disposition", f'attachment; filename="korikath_{name}"')
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                return self.wfile.write(body)
            return self.send(200, body, ctype)
        self.send(404, {"error": "not found"})

    def send_report(self):
        """Make a PDF report (?user=Name for one contributor, ?donation=ID for one image donation) and send it as a
        download. It is made in a temporary folder and nothing is kept here."""
        query = urllib.parse.parse_qs(self.path.partition("?")[2])
        user = (query.get("user") or [None])[0]
        donation = (query.get("donation") or [None])[0]
        try:
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
                pdf = report.make_report(user, tmp, donation=donation)
                body = pdf.read_bytes()
        except KeyError as e:
            return self.send(404, {"error": str(e.args[0])})
        except Exception as e:
            return self.send(500, {"error": str(e)})
        ascii_name = pdf.name.encode("ascii", "replace").decode().replace("?", "_")
        self.send_response(200)
        self.send_header("Content-Type", "application/pdf")
        self.send_header("Content-Disposition",
                         f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{urllib.parse.quote(pdf.name)}")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_user_files(self):
        """Files one contributor uploaded to one category: ?category=...&user=...[&direct=1]. Without a
        user, everyone who uploaded to the category with their counts (user_files.py)."""
        query = urllib.parse.parse_qs(self.path.partition("?")[2])
        category = (query.get("category") or [""])[0]
        if not category.strip():
            return self.send(400, {"error": "Enter a category."})
        try:
            r = user_files.lookup(category, (query.get("user") or [None])[0], (query.get("direct") or ["0"])[0] != "1")
        except KeyError as e:
            return self.send(404, {"error": str(e.args[0])})
        except Exception as e:
            return self.send(500, {"error": str(e)})
        self.send(200, json.dumps(r, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def send_top_viewed(self):
        """The most requested files (or uploaders, devices, ...) for a period and filters (top_viewed.py)."""
        query = {k: v[0] for k, v in urllib.parse.parse_qs(self.path.partition("?")[2]).items()}
        try:
            r = top_viewed.query(query)
        except KeyError as e:
            return self.send(404, {"error": str(e.args[0])})
        except ValueError as e:
            return self.send(400, {"error": str(e)})
        except Exception as e:
            return self.send(500, {"error": str(e)})
        self.send(200, json.dumps(r, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def send_gaps(self, path):
        """The gap finder (the dashboard's Where to photograph page, gaps_*.py): the running search, earlier results, and a result's
        JSON, CSV lists and PDF for the volunteer."""
        q = {k: v[0] for k, v in urllib.parse.parse_qs(self.path.partition("?")[2]).items()}
        if path == "/api/gaps/job":
            return self.send(200, json.dumps(gaps_jobs.status(), ensure_ascii=False).encode("utf-8"),
                             "application/json; charset=utf-8")
        if path == "/api/gaps/runs":
            return self.send(200, json.dumps(gaps_jobs.runs(), ensure_ascii=False).encode("utf-8"),
                             "application/json; charset=utf-8")
        if path == "/api/gaps/impact":
            return self.send(200, json.dumps({"job": gaps_jobs.track_status(), "tracking": gaps_jobs.tracking()},
                                             ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
        stem = q.get("name", "")
        res = gaps_jobs.result_path(stem)
        if path not in ("/api/gaps/result", "/api/gaps/csv", "/api/gaps/pdf"):
            return self.send(404, {"error": "not found"})
        if res is None:
            return self.send(404, {"error": "No result with that name."})
        if path == "/api/gaps/result":
            return self.send(200, res.read_bytes(), "application/json; charset=utf-8")
        if path == "/api/gaps/csv":
            lst = q.get("list", "")
            f = res.parent / f"{lst}.csv"
            if lst not in ("list1", "list2", "list3") or not f.exists():
                return self.send(404, {"error": "No such list."})
            return self.send_download(f.read_bytes(), f"Korikath_worklist_{stem}_{lst}.csv", "text/csv; charset=utf-8")
        try:
            import gaps_pdf
            result = json.loads(res.read_text(encoding="utf-8"))
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
                pdf = gaps_pdf.write_pdf(result, Path(tmp) / gaps_jobs.pdf_name(result, stem))
                return self.send_pdf(pdf)
        except Exception as e:
            return self.send(500, {"error": str(e)})

    def send_download(self, body, name, ctype):
        ascii_name = name.encode("ascii", "replace").decode().replace("?", "_")
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Disposition",
                         f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{urllib.parse.quote(name)}")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_pdf(self, pdf):
        body = pdf.read_bytes()
        ascii_name = pdf.name.encode("ascii", "replace").decode().replace("?", "_")
        self.send_response(200)
        self.send_header("Content-Type", "application/pdf")
        self.send_header("Content-Disposition",
                         f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{urllib.parse.quote(pdf.name)}")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_export(self):
        """A PDF of a search or query result the dashboard shows (exports.py). Body: JSON {title, filters,
        columns, rows, notes}."""
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n <= 0 or n > 64 * 1024 * 1024:
                return self.send(400, {"error": "No data, or too much to put in a PDF."})
            spec = json.loads(self.rfile.read(n).decode("utf-8"))
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
                pdf = exports.make_pdf(spec, tmp)
                return self.send_pdf(pdf)
        except Exception as e:
            return self.send(500, {"error": str(e)})

    def change_donations(self):
        """Add, change or remove an image donation (donations.py). Body: JSON {action: add|edit|remove, id, fields}.
        The register's new state is archived and the dashboard rebuilt, so the page can reload to show it."""
        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n).decode("utf-8")) if 0 < n < 100_000 else {}
        except ValueError:
            body = {}
        action, fields = body.get("action"), body.get("fields") or {}
        try:
            with DONATIONS_LOCK:
                if action == "add":
                    d = donations.add(fields)
                elif action == "edit":
                    d = donations.edit(body.get("id"), fields)
                elif action == "remove":
                    donations.remove(body.get("id"))
                    d = None
                else:
                    return self.send(400, {"error": "Unknown action."})
                import archive
                archive.safe_record("donations-register", extra={"action": action, "donation": (d or {}).get("id") or body.get("id")})
                built = tracker.build_dashboard()
        except ValueError as e:
            return self.send(400, {"error": str(e)})
        except KeyError as e:
            return self.send(404, {"error": str(e.args[0])})
        except Exception as e:
            return self.send(500, {"error": f"{type(e).__name__}: {e}"})
        self.send(200, json.dumps({"donation": d, "built": built}, ensure_ascii=False).encode("utf-8"),
                  "application/json; charset=utf-8")

    def do_POST(self):
        global last_request
        last_request = time.monotonic()
        path = self.path.split("?", 1)[0]
        if not HOSTED:
            return self.post(path)
        try:
            if not hosted.handle_post(self, path):
                return self.post(path)
        finally:
            hosted.pdf_done(self)

    def post(self, path):
        # The custom header can't be sent by another website without a CORS preflight, which this
        # server never approves, so only the dashboard itself can start crawls.
        if self.headers.get("X-Reoa") != "1":
            return self.send(403, {"error": "forbidden"})
        if path == "/api/export.pdf":
            return self.send_export()
        if path == "/api/gaps/run":
            try:
                n = int(self.headers.get("Content-Length") or 0)
                request = json.loads(self.rfile.read(n).decode("utf-8")) if 0 < n < 1_000_000 else None
            except ValueError:
                request = None
            stem, err = gaps_jobs.start(request)
            return self.send(409 if err else 202, {"error": err} if err else {"started": stem})
        if path == "/api/donations":
            return self.change_donations()
        if path == "/api/gaps/track":
            err = gaps_jobs.start_track()
            return self.send(409 if err else 202, {"error": err} if err else {"started": True})
        if path in ("/api/crawl/quick", "/api/crawl/full", "/api/crawl/usage"):
            mode = path.rsplit("/", 1)[1]
            if start_crawl(mode):
                return self.send(202, {"started": mode})
            return self.send(409, {"error": "A crawl is already running."})
        self.send(404, {"error": "not found"})


def already_running():
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/ping", timeout=2) as r:
            return json.load(r).get("app") == "reoa"
    except Exception:
        return False


def watch_idle(server):
    while True:
        time.sleep(60)
        if time.monotonic() - last_request > IDLE_MINUTES * 60 and not gaps_jobs.busy():
            server.shutdown()
            return


def main():
    if HOSTED:
        # A website: always on (systemd restarts it if it stops), no browser, no idle shutdown.
        if not tracker.DASHBOARD_FILE.exists():
            tracker.build_dashboard()
        server = ThreadingHTTPServer((BIND, PORT), Handler)
        print(f"Reoa (hosted) listening on {BIND}:{PORT}", flush=True)
        server.serve_forever()
        return
    open_browser = "--no-browser" not in sys.argv
    if already_running():
        if open_browser:
            webbrowser.open(URL)
        return
    if not tracker.DASHBOARD_FILE.exists():
        tracker.build_dashboard()
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    threading.Thread(target=watch_idle, args=(server,), daemon=True).start()
    if open_browser:
        threading.Timer(0.5, webbrowser.open, args=(URL,)).start()
    server.serve_forever()


if __name__ == "__main__":
    if sys.stdout is None:  # pythonw: nowhere to print, so keep errors in a log
        (BASE / "logs").mkdir(exist_ok=True)
        sys.stdout = sys.stderr = open(BASE / "logs" / "server.log", "a", encoding="utf-8", buffering=1)
    main()
