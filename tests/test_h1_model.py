import math

from recorder.h1_model import fair_yes, final_average_dist


def test_fully_observed_is_certain():
    assert fair_yes(100, 90, 1.0, 0, observed_sum=60 * 101, n_observed=60) == 1.0
    assert fair_yes(100, 110, 1.0, 0, observed_sum=60 * 99, n_observed=60) == 0.0


def test_half_observed_locks_in():
    # 30 seconds in, running average 10 above strike, spot at strike: mean final is +5
    mean, sd = final_average_dist(100, 1.0, 30, observed_sum=30 * 110, n_observed=30)
    assert abs(mean - 105) < 1e-9
    assert sd < 5  # sd = 0.5 * sqrt((31*61)/(180)) ~ 1.6
    assert fair_yes(100, 100, 1.0, 30, observed_sum=30 * 110, n_observed=30) > 0.99


def test_before_window_variance_grows():
    _, sd_far = final_average_dist(100, 1.0, 300)
    _, sd_near = final_average_dist(100, 1.0, 61)
    assert sd_far > sd_near > 0
    assert math.isclose(fair_yes(100, 100, 1.0, 300), 0.5)
