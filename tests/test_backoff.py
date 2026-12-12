"""tools/backoff.py: the waits grow, are capped, and honour Retry-After. No network, no sleeping."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import backoff  # noqa: E402


class Delay(unittest.TestCase):
    def test_each_wait_is_longer_than_the_last(self):
        d = [backoff.delay(i, rng=lambda: 0) for i in range(6)]
        self.assertEqual(d, [2, 4, 8, 16, 32, 64])

    def test_capped(self):
        self.assertEqual(backoff.delay(20, rng=lambda: 0), backoff.CAP)

    def test_jitter_only_adds(self):
        self.assertEqual(backoff.delay(1, rng=lambda: 1), 5.0)

    def test_retry_after_wins_when_longer(self):
        self.assertEqual(backoff.delay(0, rng=lambda: 0, retry_after="30"), 30)
        self.assertEqual(backoff.delay(3, rng=lambda: 0, retry_after=1), 16)
        self.assertEqual(backoff.delay(0, rng=lambda: 0, retry_after="soon"), 2)


class Retry(unittest.TestCase):
    def test_retries_then_succeeds_with_growing_waits(self):
        calls, slept = [], []

        def flaky():
            calls.append(1)
            if len(calls) < 4:
                raise OSError("refused")
            return "ok"
        self.assertEqual(backoff.retry(flaky, sleep=slept.append, jitter=0), "ok")
        self.assertEqual(slept, [2, 4, 8])

    def test_gives_up_after_tries(self):
        slept = []
        with self.assertRaises(OSError):
            backoff.retry(lambda: (_ for _ in ()).throw(OSError("x")), tries=3, sleep=slept.append, jitter=0)
        self.assertEqual(slept, [2, 4])

    def test_does_not_retry_what_should_not_be_retried(self):
        slept = []
        with self.assertRaises(ValueError):
            backoff.retry(lambda: (_ for _ in ()).throw(ValueError("bad request")),
                          should_retry=lambda e: isinstance(e, OSError), sleep=slept.append)
        self.assertEqual(slept, [])


if __name__ == "__main__":
    unittest.main()
