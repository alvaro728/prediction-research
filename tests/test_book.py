from prlib.book import Book, LiveBook, walk


def test_asks_from_opposite_bids():
    b = Book.from_api({"yes_dollars": [["0.78", "100"], ["0.80", "50"]], "no_dollars": [["0.15", "10"], ["0.17", "40"]]})
    assert b.best_ask("yes") == (0.83, 40.0)   # 1 - best NO bid 0.17
    assert b.best_ask("no") == (0.20, 50.0)    # 1 - best YES bid 0.80
    filled, vwap = walk(b.asks("yes"), 45)
    assert filled == 45 and abs(vwap - (40 * 0.83 + 5 * 0.85) / 45) < 1e-9


def test_live_book_delta():
    lb = LiveBook()
    lb.snapshot({"yes_dollars_fp": [["0.40", "10"]], "no_dollars_fp": [["0.55", "5"]]})
    lb.delta({"side": "no", "price_dollars": "0.55", "delta_fp": "-5"})
    lb.delta({"side": "no", "price_dollars": "0.56", "delta_fp": "7"})
    assert lb.book().best_ask("yes") == (0.44, 7.0)
