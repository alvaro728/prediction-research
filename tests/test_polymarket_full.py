import datetime as dt

import polars as pl
import pytest

from polymarket import full as F


def test_window_minutes():
    assert F.window_minutes("Bitcoin Up or Down - February 15, 5:15PM-5:30PM ET") == 15
    assert F.window_minutes("XRP Up or Down - January 3, 11:55PM-12:00AM ET") == 5
    assert F.window_minutes("Bitcoin Up or Down - February 8, 11PM ET") == 60
    assert F.window_minutes("Bitcoin Up or Down on February 8?") is None


def test_strike_units():
    assert F.strike("Will the price of Bitcoin be above $78,000 on February 16?") == 78000
    assert F.strike("Sentient FDV above $1.5B one day after launch?") == 1.5e9
    assert F.strike("Sentient FDV above $400M one day after launch?") == 4e8
    assert F.strike("sale price be over 1.1m?") == 1.1e6
    assert F.strike("at least 1,250 measles cases") == 1250


def test_parse_weather():
    p = F.parse_weather("Will the highest temperature in Chicago be between 26-27°F on February 7?")
    assert p == {"city": "Chicago", "unit": "F", "lo": 25.5, "hi": 27.5, "date": "2026-02-07"}
    p = F.parse_weather("Will the highest temperature in Seoul be -3°C on January 9?")
    assert (p["lo"], p["hi"]) == (-3.5, -2.5)
    assert F.parse_weather("Will the highest temperature in Dallas be 79°F or below on February 26?")["lo"] < -1e8
    assert F.parse_weather("Will the highest temperature in Seoul be 12°C or higher on February 22?")["hi"] > 1e8


def test_kalshi_ticker_est():
    end = dt.datetime(2026, 1, 16, 0, 45, tzinfo=dt.timezone.utc)
    assert F.kalshi_ticker(end) == "KXBTC15M-26JAN151945-45"


def test_quote_sim_trade_through_only():
    t0 = dt.datetime(2026, 1, 1, 10, tzinfo=dt.timezone.utc)
    rows = [  # hour 10 sets fv = 0.50; hour 11 trades at exactly the bid (no fill) and through the offer (fill)
        (t0, "m", 0.50, True, 1.0, 1.0),
        (t0 + dt.timedelta(hours=1), "m", 0.49, False, 1.0, 1.0),
        (t0 + dt.timedelta(hours=1, minutes=5), "m", 0.52, True, 1.0, 1.0),
    ]
    f = pl.DataFrame(rows, schema=["timestamp", "market_id", "p0", "tb0", "won0", "quantity"], orient="row")
    f = f.with_columns(category=pl.lit("Sports"), timestamp=pl.col("timestamp").dt.cast_time_unit("ns"))
    h = F.quote_sim(f, 0.01).filter(pl.col("hour") == t0 + dt.timedelta(hours=1))
    assert h["bid_fill"].to_list() == [False]   # 0.49 is not strictly below the 0.49 bid
    assert h["ask_fill"].to_list() == [True]    # 0.52 trades through the 0.51 offer
    assert h["pnl"][0] == pytest.approx(0.51 - 1.0)  # sold outcome 0 at 0.51, it paid out
