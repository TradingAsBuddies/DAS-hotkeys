"""ASET: ATR stop + R-sized shares. No ATR, no entry (constitution 1.4)."""
import pytest

from tm.risk import Bar, RiskError, aggregate, aset, atr


def bars(n: int, rng: float = 1.0, start: float = 100.0, minutes: int = 1) -> list[Bar]:
    return [Bar(f"09:{30 + i:02d}" if i < 30 else f"10:{i - 30:02d}", start, start + rng, start, start + rng / 2, 1000)
            for i in range(n)]


def test_atr_is_mean_true_range_of_last_len_bars() -> None:
    assert atr(bars(20, rng=0.5), 14) == pytest.approx(0.5)


def test_atr_needs_len_bars() -> None:
    assert atr(bars(10), 14) is None


def test_aggregate_one_minute_to_five() -> None:
    one = [Bar(f"09:3{i}", 10 + i, 11 + i, 9 + i, 10.5 + i, 100) for i in range(5)]
    five = aggregate(one, 5)
    assert len(five) == 1
    b = five[0]
    assert (b.o, b.h, b.l, b.c, b.v) == (10, 15, 9, 14.5, 500)


def test_aset_sizes_by_account_r() -> None:
    a = aset(atr_value=0.56, mult=1.5, r_dollars=75.0, min_shares=3, price=158.0, buying_power=500000)
    assert a.stop_dist == pytest.approx(0.84)
    assert a.shares == 89          # floor(75 / 0.84)
    assert a.risk_r == pytest.approx(89 * 0.84 / 75.0)


def test_aset_refuses_without_atr() -> None:
    with pytest.raises(RiskError, match="ATR"):
        aset(atr_value=None, mult=1.5, r_dollars=75.0, min_shares=3, price=158.0, buying_power=1e6)


def test_aset_refuses_below_min_shares() -> None:
    with pytest.raises(RiskError, match="shares"):
        aset(atr_value=20.0, mult=1.5, r_dollars=20.0, min_shares=3, price=500.0, buying_power=1e6)


def test_aset_caps_by_buying_power() -> None:
    a = aset(atr_value=0.01, mult=1.5, r_dollars=75.0, min_shares=3, price=100.0, buying_power=1000.0)
    assert a.shares == 10 and a.capped_by == "buying_power"


def test_aset_rejects_nonpositive_r() -> None:
    with pytest.raises(RiskError, match="R"):
        aset(atr_value=0.5, mult=1.5, r_dollars=0, min_shares=3, price=10.0, buying_power=1e6)
