"""Tests of hosted mode: accounts and their rules, the limits against abuse, mail, and the data bundle.

    python -m unittest discover -s tests       (from the Reoa folder)
"""

import json
import socket
import sys
import tarfile
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

import accounts  # noqa: E402
import bundle  # noqa: E402
import hosting  # noqa: E402
import mailer  # noqa: E402

PW = "a-long-enough-pass"


class AccountTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "a.sqlite"
        self.sup = accounts.create_superadmin("Sup", "sup@example.test", PW, db=self.db)

    def tearDown(self):
        self.tmp.cleanup()

    def signup(self, email, name="P"):
        return accounts.sign_up(name, email, PW, "reason", db=self.db)

    def test_password_hash(self):
        h = accounts.hash_password("x" * 12)
        self.assertTrue(h.startswith("scrypt$"))
        self.assertTrue(accounts.check_password("x" * 12, h))
        self.assertFalse(accounts.check_password("y" * 12, h))
        self.assertNotEqual(h, accounts.hash_password("x" * 12))  # salted

    def test_signup_rules(self):
        with self.assertRaises(accounts.Refused):
            accounts.sign_up("P", "p@example.test", "short", "r", db=self.db)
        with self.assertRaises(accounts.Refused):
            accounts.sign_up("P", "not-an-email", PW, "r", db=self.db)
        with self.assertRaises(accounts.Refused):
            accounts.sign_up("P", "p@example.test", PW, "", db=self.db)
        u = self.signup("p@example.test")
        self.assertEqual((u["status"], u["role"]), ("pending", "member"))
        with self.assertRaises(accounts.Refused):
            self.signup("P@EXAMPLE.test")

    def test_one_superadmin(self):
        with self.assertRaises(accounts.Refused):
            accounts.create_superadmin("Two", "two@example.test", PW, db=self.db)

    def test_sessions(self):
        u = self.signup("p@example.test")
        self.assertIsNone(accounts.authenticate("p@example.test", "wrong-password", db=self.db))
        self.assertIsNone(accounts.authenticate("nobody@example.test", PW, db=self.db))
        self.assertEqual(accounts.authenticate("p@example.test", PW, db=self.db)["id"], u["id"])
        t = accounts.new_session(u["id"], 14, db=self.db)
        self.assertEqual(accounts.session_user(t, 14, db=self.db)["id"], u["id"])
        self.assertIsNone(accounts.session_user(t + "x", 14, db=self.db))
        accounts.end_session(t, db=self.db)
        self.assertIsNone(accounts.session_user(t, 14, db=self.db))

    def test_tokens_not_stored_plain(self):
        u = self.signup("p@example.test")
        t = accounts.new_session(u["id"], 14, db=self.db)
        _, r = accounts.make_reset("p@example.test", db=self.db)
        raw = self.db.read_bytes() + (self.db.with_name("a.sqlite-wal").read_bytes()
                                      if self.db.with_name("a.sqlite-wal").exists() else b"")
        self.assertNotIn(t.encode(), raw)
        self.assertNotIn(r.encode(), raw)
        self.assertNotIn(PW.encode(), raw)

    def test_roles_and_rules(self):
        a = self.signup("a@example.test")
        m = self.signup("m@example.test")
        accounts.decide(self.sup, a["id"], True, db=self.db)
        accounts.decide(self.sup, m["id"], True, db=self.db)
        admin = accounts.set_role(self.sup, a["id"], "admin", db=self.db)
        member = accounts.get(m["id"], db=self.db)
        # members can't act; admins can't make admins, touch the super admin, other admins or themselves
        with self.assertRaises(accounts.Refused):
            accounts.set_access(member, a["id"], False, db=self.db)
        with self.assertRaises(accounts.Refused):
            accounts.set_role(admin, m["id"], "admin", db=self.db)
        with self.assertRaises(accounts.Refused):
            accounts.set_access(admin, self.sup["id"], False, db=self.db)
        with self.assertRaises(accounts.Refused):
            accounts.set_access(admin, admin["id"], False, db=self.db)
        with self.assertRaises(accounts.Refused):
            accounts.set_role(self.sup, self.sup["id"], "member", db=self.db)
        # admins can disable members, which ends their sessions
        t = accounts.new_session(m["id"], 14, db=self.db)
        accounts.set_access(admin, m["id"], False, "left", db=self.db)
        self.assertIsNone(accounts.session_user(t, 14, db=self.db))
        self.assertEqual(accounts.get(m["id"], db=self.db)["status"], "disabled")
        actions = [e["action"] for e in accounts.audit_log(db=self.db)]
        self.assertIn("disabled", actions)
        self.assertIn("role-admin", actions)

    def test_reset_once(self):
        self.signup("p@example.test")
        u, t = accounts.make_reset("p@example.test", db=self.db)
        accounts.use_reset(t, "a-brand-new-password", db=self.db)
        self.assertIsNotNone(accounts.authenticate("p@example.test", "a-brand-new-password", db=self.db))
        with self.assertRaises(accounts.Refused):
            accounts.use_reset(t, "yet-another-password", db=self.db)
        self.assertEqual(accounts.make_reset("nobody@example.test", db=self.db), (None, None))


class LimiterTests(unittest.TestCase):
    def test_limit(self):
        import hosted
        lim = hosted.Limiter(2, 60)
        self.assertFalse(lim.blocked("k"))
        lim.hit("k")
        lim.hit("k")
        self.assertTrue(lim.blocked("k"))
        self.assertFalse(lim.blocked("other"))
        lim.clear("k")
        self.assertFalse(lim.blocked("k"))


class FakeSMTP:
    """A tiny SMTP server that keeps what it is sent."""

    def __init__(self):
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(1)
        self.port = self.sock.getsockname()[1]
        self.data = b""
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        conn, _ = self.sock.accept()
        f = conn.makefile("rb")
        conn.sendall(b"220 fake\r\n")
        in_data = False
        for line in f:
            if in_data:
                if line == b".\r\n":
                    in_data = False
                    conn.sendall(b"250 ok\r\n")
                else:
                    self.data += line
                continue
            cmd = line[:4].upper()
            if cmd == b"EHLO":
                conn.sendall(b"250 fake\r\n")
            elif cmd == b"DATA":
                in_data = True
                conn.sendall(b"354 go\r\n")
            elif cmd == b"QUIT":
                conn.sendall(b"221 bye\r\n")
                break
            else:
                conn.sendall(b"250 ok\r\n")
        conn.close()


class MailTests(unittest.TestCase):
    def test_send_and_log(self):
        smtp = FakeSMTP()
        cfg = {"host": "127.0.0.1", "port": smtp.port, "from": "Reoa <reoa@example.test>", "security": "none"}
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(hosting, "smtp", return_value=cfg), \
                mock.patch.object(hosting, "public_url", return_value="https://reoa.example.test"), \
                mock.patch.object(mailer, "LOG", Path(tmp) / "mail.log"):
            u = {"name": "P", "email": "p@example.test"}
            self.assertTrue(mailer.send(u["email"], "Hello", "Body", wait=True))
            self.assertIn(b"Subject: Hello", smtp.data)
            self.assertIn("sent     to p@example.test", (Path(tmp) / "mail.log").read_text())

    def test_no_account_set_up(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(hosting, "smtp", return_value=None), \
                mock.patch.object(mailer, "LOG", Path(tmp) / "mail.log"):
            self.assertFalse(mailer.send("p@example.test", "Hello", "Body"))
            self.assertIn("not sent", (Path(tmp) / "mail.log").read_text())


class HostingSettingsTests(unittest.TestCase):
    def test_off_by_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(hosting, "CONFIG", Path(tmp) / "config.json"):
                self.assertFalse(hosting.enabled())
                (Path(tmp) / "config.json").write_text(json.dumps({"hosting": {"enabled": True, "port": 9000}}))
                self.assertTrue(hosting.enabled())
                self.assertEqual(hosting.settings()["port"], 9000)
                self.assertEqual(hosting.settings()["bind"], "127.0.0.1")


class BundleTests(unittest.TestCase):
    def test_safe_paths(self):
        self.assertTrue(bundle._safe("snapshots/a.json.gz"))
        self.assertFalse(bundle._safe("../etc/passwd"))
        self.assertFalse(bundle._safe("/etc/passwd"))

    def test_tampered_bundle_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            tar_path = Path(tmp) / "b.tar"
            good = b"data"
            manifest = {"created_at": "x", "source": "x", "code_commit": "", "files": 1, "bytes": 4,
                        "entries": [{"path": "history.json", "size": 4,
                                     "sha256": "0" * 64}]}  # wrong hash
            import io
            with tarfile.open(tar_path, "w") as tar:
                for name, data in ((bundle.MANIFEST, json.dumps(manifest).encode()), ("history.json", good)):
                    info = tarfile.TarInfo(name)
                    info.size = len(data)
                    tar.addfile(info, io.BytesIO(data))
            self.assertTrue(bundle.check_bundle(tar_path))
            target = Path(tmp) / "target"
            target.mkdir()
            with self.assertRaises(SystemExit):
                bundle.restore(tar_path, target)
            self.assertFalse((target / "history.json").exists())


if __name__ == "__main__":
    unittest.main()


class ViewsPaceTests(unittest.TestCase):
    """The paced views run (methodology M4, tracker.ViewsPace)."""

    def setUp(self):
        import tracker
        self.tracker = tracker
        self.tmp = tempfile.TemporaryDirectory()
        self.lock = Path(self.tmp.name) / "crawl.lock"

    def tearDown(self):
        self.tmp.cleanup()

    def test_deadline_next_occurrence(self):
        from datetime import datetime, timezone
        now = datetime(2026, 12, 10, 2, 0, tzinfo=timezone.utc)
        self.assertEqual(self.tracker.views_deadline("00:15", now), datetime(2026, 12, 11, 0, 15, tzinfo=timezone.utc).timestamp())
        self.assertEqual(self.tracker.views_deadline("16:00", now), datetime(2026, 12, 10, 16, 0, tzinfo=timezone.utc).timestamp())

    def test_pace_fills_window_within_limits(self):
        import time as t
        v = type("V", (), {"interval": 1 / 3})()
        pace = self.tracker.ViewsPace(t.time() + 3600, self.lock)
        self.assertTrue(pace.go_on(v, 360))          # 360 requests in an hour: one every 10 s
        self.assertAlmostEqual(v.interval, 10.0, delta=0.1)
        self.assertTrue(pace.go_on(v, 100_000))      # far behind: never faster than 120 a minute
        self.assertAlmostEqual(v.interval, 0.5)
        self.assertTrue(pace.go_on(v, 1))            # far ahead: never slower than one every 10 s
        self.assertEqual(v.interval, 10.0)

    def test_stops_at_deadline(self):
        import time as t
        v = type("V", (), {"interval": 1 / 3})()
        self.assertFalse(self.tracker.ViewsPace(t.time() - 1, self.lock).go_on(v, 10))

    def test_waits_while_crawl_runs(self):
        import time as t
        v = type("V", (), {"interval": 1 / 3})()
        held = self.tracker.try_lock(self.lock)
        pace = self.tracker.ViewsPace(t.time() + 3600, self.lock)
        pauses = []

        def fake_sleep(s):
            pauses.append(s)
            if len(pauses) == 2:
                held.close()  # the crawl ends

        with mock.patch.object(self.tracker.time, "sleep", fake_sleep):
            self.assertTrue(pace.go_on(v, 10, on_pause=lambda: None))
        self.assertEqual(len(pauses), 2)

    def test_due_files_oldest_first_and_carry_over(self):
        from datetime import date, timedelta
        T = self.tracker
        upto = (date.today() - timedelta(days=2))
        d = lambda n: (upto - timedelta(days=n)).isoformat()  # noqa: E731
        files = {"1": {"title": "File:A.jpg"}, "2": {"title": "File:B.jpg"}, "3": {"title": "File:C.jpg"},
                 "4": {"title": "File:D.jpg"}}
        data = {"files": {"1": ["File:A.jpg", d(0), {}], "2": ["File:B.jpg", d(5), {}],
                          "3": ["File:C.jpg", d(2), {}], "4": ["File:D.jpg", d(1), {}]}, "daily": {}}
        asked = []

        class FakeAPI:
            def __init__(self, ua):
                self.requests, self.interval = 0, 1 / 3

            def file_requests(self, title, agent, gran, start, end):
                asked.append(title)
                self.requests += 1
                return []

        views = Path(self.tmp.name) / "views.json.gz"
        T.save_json(views, data, compact=True)
        stop_after = [1]

        class OneFile:  # a paced run whose window ends after one file
            MAX_PER_MINUTE = 120
            deadline = 4102444800
            paused_seconds = 0

            def go_on(self, v, left, on_pause=None):
                stop_after[0] -= 1
                return stop_after[0] >= 0

        with mock.patch.object(T, "VIEWS_FILE", views), mock.patch.object(T, "VIEWS_STATUS_FILE", Path(self.tmp.name) / "s.js"), \
                mock.patch.object(T, "ViewsAPI", FakeAPI):
            T.update_views(files, "test", rebuild_every=0, pace=OneFile())
            self.assertEqual(asked, ["File:B.jpg", "File:B.jpg"])  # only the longest-waiting, then the window ended
            asked.clear()
            T.update_views(files, "test", rebuild_every=0)        # unpaced: everything due (2 days or more)
            self.assertEqual(asked, ["File:C.jpg", "File:C.jpg"])  # B was done; D (1 day) and A (0) aren't due


class ScheduleTests(unittest.TestCase):
    def test_units(self):
        import schedule
        u = schedule.units("/srv/reoa", "/usr/bin/python3", "reoa")
        self.assertIn("reoa-web.service", u)
        self.assertIn("reoa-failed@.service", u)
        for j in schedule.JOBS:
            self.assertIn(f"OnCalendar={j.when}", u[f"{j.unit}.timer"])
            self.assertIn("Persistent=true", u[f"{j.unit}.timer"])
            self.assertIn("OnFailure=reoa-failed@%n.service", u[f"{j.unit}.service"])
            self.assertIn("User=reoa", u[f"{j.unit}.service"])
        self.assertIn("--views --until 00:15", u["reoa-views.service"])
        # crawls 8 and 16 hours apart; the full crawl replaces the 00:30 quick check on its days
        whens = {j.key: j.when for j in schedule.JOBS}
        self.assertEqual(whens["full"], "Mon,Thu *-*-* 00:30:00 UTC")
        self.assertNotIn("Mon", whens["quick-usage"])
        self.assertNotIn("Thu", whens["quick-usage"])

    def test_systemd_time(self):
        import schedule
        self.assertEqual(schedule._systemd_time("Thu 2026-12-11 00:30:00 UTC"), "2026-12-11T00:30:00+00:00")
        self.assertIsNone(schedule._systemd_time("n/a"))


class NotifyTests(unittest.TestCase):
    def test_second_failure_in_a_row_emails(self):
        import notify
        sent = []
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(notify, "STATE", Path(tmp) / "f.json"):
            send = lambda s, b: sent.append(s)  # noqa: E731
            self.assertFalse(notify.failed("reoa-full.service", send))
            notify.ok("reoa-full.service")                     # a success in between: start again
            self.assertFalse(notify.failed("reoa-full.service", send))
            self.assertTrue(notify.failed("reoa-full.service", send))
            self.assertFalse(notify.failed("reoa-full.service", send))  # not again on the third
            self.assertEqual(len(sent), 1)
            self.assertIn("Full crawl", sent[0])
