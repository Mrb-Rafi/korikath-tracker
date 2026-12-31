"""The Linux schedule matches the Windows one (install.py, linux.py)."""
import sys
import unittest
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))
import linux  # noqa: E402


class LinuxScheduleTests(unittest.TestCase):
    def test_units(self):
        units = linux.unit_files({"crawl": "09:00", "views": "11:00"}, python="/usr/bin/python3", base="/home/a b/50%")
        self.assertEqual(len(units), 6)
        self.assertIn("OnCalendar=Mon *-*-* 09:00:00\nPersistent=true", units["reoa-full.timer"])
        self.assertIn("OnCalendar=Tue..Sun *-*-* 09:00:00", units["reoa-quick.timer"])
        self.assertIn("OnCalendar=Mon..Sun *-*-* 11:00:00", units["reoa-views.timer"])
        self.assertIn('"/home/a b/50%%/tracker.py" "--full" "--usage"', units["reoa-full.service"])
        self.assertIn("TimeoutStartSec=23h", units["reoa-views.service"])


if __name__ == "__main__":
    unittest.main()
