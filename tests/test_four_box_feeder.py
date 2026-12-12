"""read_box: what the four-box tile shows. Never touches DAS."""
import datetime as dt
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
from four_box_feeder import ET, read_box, tile_script  # noqa: E402

AGE = dt.timedelta(minutes=240)


def at(h, m, day=24):  # 2026-11-24 is a Tuesday
    return dt.datetime(2026, 11, day, h, m, tzinfo=ET)


class ReadBox(unittest.TestCase):
    def log(self, *recs):
        f = tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False)
        for ts, box in recs:
            f.write(json.dumps({"ts": ts.isoformat(), "box": box}) + "\n")
        f.close()
        self.addCleanup(Path(f.name).unlink)
        return Path(f.name)

    def test_no_log(self):
        self.assertEqual(read_box(at(11, 0), AGE, Path("/nonexistent/x.jsonl")),
                         ("UNAVAILABLE", "BOX: UNAVAILABLE (no log)"))

    def test_before_first_read_says_when(self):
        p = self.log((at(15, 45, day=23), "LSLW"), (at(7, 0), None))
        self.assertEqual(read_box(at(7, 30), AGE, p), ("UNAVAILABLE", "BOX: FIRST READ BY 10:00"))

    def test_no_read_after_first_read_time_is_a_fault(self):
        p = self.log((at(7, 0), None))
        self.assertEqual(read_box(at(10, 0), AGE, p), ("UNAVAILABLE", "BOX: UNAVAILABLE"))

    def test_weekend_morning_is_plain_unavailable(self):
        p = self.log((at(15, 45, day=20), "LSHW"))
        self.assertEqual(read_box(at(8, 0, day=21), AGE, p), ("UNAVAILABLE", "BOX: UNAVAILABLE"))

    def test_yesterday_is_never_carried_forward(self):
        p = self.log((at(15, 45, day=23), "HSLW"))
        self.assertEqual(read_box(at(11, 0), AGE, p)[0], "UNAVAILABLE")

    def test_fresh_read(self):
        p = self.log((at(9, 54), "HSLW"))
        self.assertEqual(read_box(at(10, 5), AGE, p), ("HSLW", "SPY HSLW 09:54"))

    def test_producer_unavailable_is_shown_with_its_time(self):
        p = self.log((at(9, 45), "UNAVAILABLE"))
        self.assertEqual(read_box(at(9, 50), AGE, p), ("UNAVAILABLE", "SPY UNAVAILABLE 09:45"))

    def test_stale(self):
        p = self.log((at(9, 54), "HSLW"))
        self.assertEqual(read_box(at(14, 30), AGE, p), ("UNAVAILABLE", "BOX STALE 09:54"))

    def test_label_is_safe_for_the_script(self):
        s = tile_script("w", "b", "UNAVAILABLE", "BOX: FIRST READ BY 10:00")
        self.assertIn('$db.text = "BOX: FIRST READ BY 10:00"', s)


if __name__ == "__main__":
    unittest.main()
