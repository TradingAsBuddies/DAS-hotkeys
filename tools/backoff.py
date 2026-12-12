"""Incremental back-off for every remote call in this repo.

A refused or failed call is never repeated at the same rate: each retry waits longer than the
last (base, 2x, 4x ... up to a cap), with a little jitter so parallel workers do not retry in
step. Asking faster has never made an API answer better; on 2026-11-22 six flat-file downloads
at once got 403s from a store that served the same files a minute later, one at a time.

    for attempt in range(TRIES):
        try:
            return call()
        except Transient as e:
            if attempt == TRIES - 1: raise
            backoff.wait(attempt, retry_after=header_value)
"""

from __future__ import annotations

import random
import time

TRIES = 6
BASE = 2.0
CAP = 120.0
RETRY_STATUS = frozenset({403, 408, 425, 429, 500, 502, 503, 504})   # 403: flat-file burst limit


def delay(attempt: int, base: float = BASE, cap: float = CAP, jitter: float = 0.25,
          retry_after: float | str | None = None, rng=random.random) -> float:
    """Seconds to wait before retry number `attempt` (0 for the first retry). A server's
    Retry-After wins when it asks for longer."""
    d = min(cap, base * (2 ** max(0, attempt)))
    d *= 1 + jitter * rng()
    try:
        d = max(d, float(retry_after)) if retry_after not in (None, "") else d
    except (TypeError, ValueError):
        pass
    return min(d, cap * (1 + jitter))


def wait(attempt: int, sleep=time.sleep, **kw) -> float:
    d = delay(attempt, **kw)
    sleep(d)
    return d


def retry(call, tries: int = TRIES, should_retry=lambda exc: True, sleep=time.sleep, **kw):
    """Run call(); on an exception that should_retry accepts, wait and try again."""
    for attempt in range(tries):
        try:
            return call()
        except Exception as exc:                     # noqa: BLE001 - the caller chooses via should_retry
            if attempt == tries - 1 or not should_retry(exc):
                raise
            wait(attempt, sleep=sleep, retry_after=getattr(getattr(exc, "headers", None), "get", lambda k: None)("Retry-After"), **kw)
