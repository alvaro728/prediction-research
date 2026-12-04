import polars as pl
import pytest

from polymarket.build import bucket
from polymarket.fees import CRYPTO, SPORTS, taker_fee_per_share


def test_crypto_fee_peaks_at_1_56_percent():
    # fee / (shares x price) at 50c should be 1.5625% for the 15-minute crypto curve
    assert taker_fee_per_share(0.5, "Crypto", True) / 0.5 == pytest.approx(0.015625)


def test_sports_fee_peak_and_fee_free_markets():
    assert taker_fee_per_share(0.5, "Sports", True) / 0.5 == pytest.approx(0.004375)
    assert taker_fee_per_share(0.5, "Politics", False) == 0.0
    assert CRYPTO == (0.25, 2) and SPORTS == (0.0175, 1)


def test_buckets_match_kalshi_edges():
    df = pl.DataFrame({"p": [0.0, 0.019, 0.02, 0.099, 0.10, 0.5, 0.97, 0.99]})
    assert df.select(bucket("p"))["bucket"].to_list() == [0, 0, 1, 2, 3, 7, 12, 13]
