from prlib.fees import CENT, DIRECT, breakeven, maker_fee, series_multipliers, taker_fee


def test_plan_table_cent_rounding():
    # Rows from the research plan (taker, 100 contracts, cent rounding)
    for price, fee, win, be, wins in [(0.95, 0.34, 4.66, 95.34, 21), (0.97, 0.21, 2.79, 97.21, 35), (0.98, 0.14, 1.86, 98.14, 53)]:
        b = breakeven(price, 100, CENT)
        assert round(b["fee_per_100"], 2) == fee
        assert round(b["net_win_per_contract"] * 100, 2) == win
        assert round(b["breakeven_prob"] * 100, 2) == be
        assert b["wins_to_cover_one_loss"] == wins


def test_direct_rounding_is_finer():
    assert taker_fee(0.97, 100, precision=DIRECT) == 0.2037
    assert taker_fee(0.97, 1, precision=CENT) == 0.01  # one contract: 1c fee on a 3c upside


def test_maker_fee_default_zero():
    assert maker_fee(0.5, 100) == 0.0
    assert maker_fee(0.5, 100, multiplier=1) == 0.44


def test_series_multipliers():
    assert series_multipliers({"fee_type": "quadratic", "fee_multiplier": 1}) == (1.0, 0.0)
    assert series_multipliers({"fee_type": "quadratic_with_maker_fees", "fee_multiplier": 1}) == (1.0, 1.0)
