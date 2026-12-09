import time
from types import SimpleNamespace

import pytest

from prlib.kalshi import Kalshi, KalshiError
from recorder_h1.limiter import (
    acquire,
    h1_priority,
    priority_remaining,
    report_429,
    report_ok,
    snapshot,
)
from recorder_h1.run_h1_box import make_limited


class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t

    def sleep(self, delay):
        self.t += delay


def test_spacing_is_at_least_150ms(tmp_path, monkeypatch):
    monkeypatch.setenv("H1_MIN_SPACING", "0.15")
    path = tmp_path / "rate.json"
    clock = Clock(1_000_100.0)  # not inside the H1 priority window
    assert not h1_priority(clock.t, pre=120, grace=20)
    acquire("h1", path=path, sleep=clock.sleep, clock=clock)
    first = clock.t
    acquire("h13", path=path, sleep=clock.sleep, clock=clock)
    assert clock.t - first >= 0.15 - 1e-9


def test_429_doubles_until_30s_and_success_clears_the_multiplier(tmp_path):
    path = tmp_path / "rate.json"
    clock = Clock(5_000.0)
    assert report_429(path=path, clock=clock) == 2
    assert report_429(path=path, clock=clock) == 4
    assert report_429(path=path, clock=clock) == 8
    assert report_429(path=path, clock=clock) == 16
    assert report_429(path=path, clock=clock) == 30
    assert report_429(path=path, clock=clock) == 30
    state = snapshot(path=path)
    assert state["http_429"] == 6
    assert state["max_cooldown"] == 30
    report_ok(path=path)
    assert snapshot(path=path)["cooldown"] == 0
    # The multiplier restarts at 2s. The previous next_ok wait is not shortened.
    assert report_429(path=path, clock=clock) == 2


def test_h13_is_capped_at_one_per_second_during_h1_priority(tmp_path, monkeypatch):
    monkeypatch.delenv("PR_H1_PRE_SECONDS", raising=False)
    monkeypatch.delenv("PR_H1_GRACE_SECONDS", raising=False)
    path = tmp_path / "rate.json"
    # 800s into a quarter-hour: inside the H1 window, 100s from the boundary.
    start = 1_000_700.0
    assert start % 900 == 800
    assert h1_priority(start, pre=120, grace=20)
    clock = Clock(start)
    acquire("h13", path=path, sleep=clock.sleep, clock=clock)
    assert clock.t == start
    acquire("h13", path=path, sleep=clock.sleep, clock=clock)
    assert clock.t - start == pytest.approx(1.0, abs=0.25)
    # H1 waits out the 0.15s spacing only, not the one-second non-H1 cap.
    after = clock.t
    clock_h1 = Clock(after)
    acquire("h1", path=path, sleep=clock_h1.sleep, clock=clock_h1)
    assert clock_h1.t - after == pytest.approx(0.15, abs=0.05)


def test_kalshi_429_uses_the_shared_cooldown_only_when_enabled(tmp_path, monkeypatch):
    path = tmp_path / "rate.json"
    monkeypatch.setenv("PR_RATE_BUDGET", "1")
    monkeypatch.setenv("PR_RATE_ROLE", "h13")
    monkeypatch.setenv("PR_RATE_STATE", str(path))
    client = Kalshi(authenticate=False, max_attempts=1, min_interval=0)
    monkeypatch.setattr(client.s, "get", lambda *args, **kwargs: SimpleNamespace(status_code=429, content=b"rate limit"))
    with pytest.raises(KalshiError) as raised:
        client.get("/markets/x")
    assert raised.value.reason == "http_429"
    assert snapshot(path)["http_429"] == 1
    assert snapshot(path)["cooldown"] == 2


def test_kalshi_without_budget_does_not_touch_the_rate_file(tmp_path, monkeypatch):
    monkeypatch.delenv("PR_RATE_BUDGET", raising=False)
    path = tmp_path / "rate.json"
    monkeypatch.setenv("PR_RATE_STATE", str(path))
    client = Kalshi(authenticate=False, max_attempts=1, min_interval=0)
    monkeypatch.setattr(client.s, "get", lambda *args, **kwargs: SimpleNamespace(status_code=429, content=b"rate limit"))
    with pytest.raises(KalshiError):
        client.get("/markets/x")
    assert not path.exists()


def test_unmodified_client_subclass_reports_429(tmp_path, monkeypatch):
    monkeypatch.setenv("PR_RATE_STATE", str(tmp_path / "rate.json"))

    class Boom(Exception):
        def __init__(self):
            super().__init__("429")
            self.reason = "http_429"

    class Bare:
        def get(self, path, **params):
            raise Boom()

    client = make_limited(Bare, Boom)()
    with pytest.raises(Boom):
        client.get("/live")
    assert snapshot(tmp_path / "rate.json")["http_429"] == 1


def test_priority_window_edges():
    base = 10_000 * 900
    assert h1_priority(base + 779, pre=120, grace=20) is False
    assert h1_priority(base + 780, pre=120, grace=20) is True
    assert h1_priority(base + 899, pre=120, grace=20) is True
    assert h1_priority(base + 0, pre=120, grace=20) is True
    assert h1_priority(base + 19, pre=120, grace=20) is True
    assert h1_priority(base + 20, pre=120, grace=20) is False
    # The function must not take long; this also guards an accidental sleep.
    t0 = time.monotonic()
    h1_priority(base + 100, pre=120, grace=20)
    assert time.monotonic() - t0 < 0.1
