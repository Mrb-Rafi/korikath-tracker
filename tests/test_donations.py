"""Tests of image donations (donations.py): the register, and that a donation's figures are the project's, limited to
the files below its category (definition D19), without uploader statistics.

    python -m unittest discover -s tests
"""

import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

import donations  # noqa: E402
import issuance  # noqa: E402
import report  # noqa: E402
import tracker  # noqa: E402
import user_files  # noqa: E402


def snapshot():
    path = tracker.latest_snapshot()
    if not path:
        raise unittest.SkipTest("no crawl yet")
    return tracker.load_json(path)


class RegisterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "donations.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_add_edit_remove(self):
        d = donations.add({"donor": "  Example  Archive ", "category": "Media_donated_by_Example", "agreed": "2026-12-01",
                           "notes": "line one\nline two"}, self.path)
        self.assertEqual(d["donor"], "Example Archive")
        self.assertEqual(d["category"], "Category:Media donated by Example")
        self.assertEqual(d["notes"], "line one\nline two")
        self.assertTrue(d["id"].startswith("d-"))
        with self.assertRaises(ValueError):  # one donation per category
            donations.add({"donor": "Other", "category": "Category:Media donated by Example"}, self.path)
        e = donations.edit(d["id"], {"title": "Photographs 1950–1970", "donor": None}, self.path)
        self.assertEqual((e["donor"], e["title"]), ("Example Archive", "Photographs 1950–1970"))
        donations.remove(d["id"], self.path)
        self.assertEqual(donations.load(self.path), [])
        with self.assertRaises(KeyError):
            donations.remove(d["id"], self.path)

    def test_validation(self):
        for fields in ({"category": "Category:X"}, {"donor": "X"}, {"donor": "X", "category": "Y", "agreed": "1 Dec 2026"}):
            with self.assertRaises(ValueError):
                donations.add(fields, self.path)


class FigureTests(unittest.TestCase):
    def test_files_match_the_subtree_for_every_category(self):
        snap = snapshot()
        for cid in list(snap["categories"])[:60]:
            ids, n = user_files.files_in_category(snap, cid, True)
            sub = donations.sub_snapshot(snap, cid)
            self.assertEqual(sub["total_files"], len(ids))
            self.assertEqual(sub["total_categories"], n + 1)
            self.assertTrue(all(set(f["categories"]) <= set(sub["categories"]) for f in sub["files"].values()))

    def test_the_whole_project_as_a_donation_gives_the_project_figures(self):
        """A donation of the root category is the project itself: every figure must equal the project's."""
        snap = snapshot()
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(donations, "REGISTER", Path(tmp) / "donations.json"):
            donations.add({"donor": "Everything", "category": snap["root"]})
            D = tracker.build_payload(write=False)
        item = D["donations"]["items"][0]
        self.assertTrue(item["found"])
        self.assertEqual(item["snapshot"]["total_files"], D["snapshot"]["total_files"])
        self.assertEqual(item["media"], D["media"])
        if D["views"]:
            self.assertEqual((item["views"]["all"], item["views"]["human"]), (D["views"]["all"], D["views"]["human"]))
            self.assertEqual(item["views"]["cutoff_month"], D["views"]["cutoff_month"])
        if D["usage"]:
            for k in ("files_used", "usages", "pages", "wikis"):
                self.assertEqual(item["usage"]["all"][k], D["usage"]["all"][k])
            self.assertEqual(item["usage"]["log"]["total"], len(D["usage"]["log"]["rows"]))
        if D["assessments"]:
            self.assertEqual(item["assessments"]["counts"], D["assessments"]["counts"])
        self.assertEqual(len(item["activity"]["removed_files"]["rows"]), len(D["removed_files"]["rows"]))
        added = sum(len(r["changes"]["files_added"]) for r in (tracker.load_json(p) for p in sorted(tracker.REPORT_DIR.glob("*.json"))))
        self.assertEqual(sum(c["counts"]["files_added"] for c in item["activity"]["crawls"]), added)

    def test_no_uploader_figures_and_a_report_without_them(self):
        snap = snapshot()
        cid = max((c for c in snap["categories"] if snap["categories"][c]["depth"] == 1),
                  key=lambda c: len(user_files.files_in_category(snap, c)[0]))
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(donations, "REGISTER", Path(tmp) / "donations.json"):
            d = donations.add({"donor": "Test", "category": snap["categories"][cid]["title"]})
            D = report.normalised(report.dashboard_data())
        item = report.find_donation(D, d["id"])
        self.assertNotIn("by_uploader", (item["usage"] or {}).get("all", {}))
        self.assertNotIn("by_user", item["assessments"] or {})
        self.assertNotIn("by_user", item["views"] or {})
        self.assertNotIn("models", item["places"] or {})
        _, html = report.project_report(D, datetime.now(timezone.utc), donation=item)
        for word in ("Uploader", "Uploaded by", "take-to-upload", "Devices", "device"):
            self.assertNotIn(word, html)
        self.assertIn("donation statistics", html)
        with self.assertRaises(KeyError):
            report.find_donation(D, "d-nonexistent")

    def test_report_id_letter(self):
        self.assertTrue(issuance.report_id("donation", datetime(2026, 12, 9, tzinfo=timezone.utc), {}).startswith("KRK-D-"))


if __name__ == "__main__":
    unittest.main()
