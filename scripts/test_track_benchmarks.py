"""QLD 종가 비교: 기간 경계와 누락 자료를 네트워크 없이 검증."""
import unittest
import pandas as pd
from unittest.mock import Mock, patch
from strategy_c import apply_strategy, calculate, percentile_score
from fetch_data import MARKETS, fetch_market
from fetch_data import close_return, record_splits, track_vs_bench


def frame(dates, prices):
    return pd.DataFrame({'Close': prices}, index=pd.to_datetime(dates))


class BenchmarkTests(unittest.TestCase):
    def test_kospi200_is_separate_from_kr_stock_ranking(self):
        days = pd.bdate_range("2025-01-02", periods=253).date
        index = {d.isoformat(): 100 for d in days}
        index[days[-1].isoformat()] = 80
        config = dict(MARKETS["kr"], idx=[])
        with patch("fetch_data.kospi200_history", return_value=index):
            market = fetch_market(None, config)
        self.assertEqual((market["kospi200"], market["regime"]), (80, "하락장"))
        client = Mock()
        client.kr_daily.side_effect = [
            {d: 100 + i * rate for i, d in enumerate(days)}
            for rate in range(6)]
        stocks = [{"ticker": "069500.KS", "theme": "지수 ETF"}]
        stocks.extend({"ticker": f"{i:06d}.KS", "theme": "산업"} for i in range(5))
        meta = apply_strategy(stocks, {}, client, days[-1], "kr")
        self.assertEqual(meta["as_of"], days[-1].isoformat())
        self.assertIsNone(stocks[0]["mom_score"])
        self.assertEqual(stocks[-1]["mom_score"], 100)
        client.us_daily.assert_not_called()

    def test_c_percentiles_and_short_history(self):
        # Two equally ranked peers share the average percentile.
        inputs = pd.DataFrame([[1, 1, 2, 1, 3], [1, 2, 3, 2, 2], [3, 3, 1, 3, 1]])
        self.assertAlmostEqual(percentile_score(inputs)[0], .25 * .25 + .25 * .5 + .15)
        prices = pd.DataFrame({str(i): [100 + day * i for day in range(253)]
                               for i in range(6)}, dtype=float)
        prices.loc[0, "0"] = float("nan")
        scores = calculate(prices)
        self.assertNotIn("0", scores)
        self.assertEqual(scores["5"]["score"], 100)
        self.assertEqual(scores["1"]["score"], 0)
        self.assertEqual(scores["1"]["factors"]["ret10"], round(100 * (352 / 342 - 1), 2))

    def test_c_waits_for_first_eligible_close(self):
        hist = {"2026-12-21": {}, "2026-12-22": {"A": {"rank": 1, "px": 100}}}
        for day, close in [(22, 21), (23, 22)]:
            hist[f"2027-01-{day}"] = {"QQQ": {"strategy_c_date": f"2027-01-{close}"},
                                      "B": {"rank": 1, "px": 120}}
            track = track_vs_bench(hist, top_n=1)
            self.assertEqual(track["holding"], ["A"] if day == 22 else ["B"])
        self.assertEqual(track["first_c_trade"], "2027-01-23")

    def test_delayed_split_and_reverse_split_on_benchmark(self):
        hist = {f'2026-11-{day}': {'S': {'rank': 1, 'px': price}, 'QQQ': {'px': bench}}
                for day, price, bench in [(18, 800, 50), (19, 800, 50), (20, 800, 100),
                                          (21, 90, 100), (22, 99, 100)]}
        events = {'S': [('2026-11-20', 8)], 'QQQ': [('2026-11-20', 0.5)]}
        record_splits(hist, events)
        record_splits(hist, events)
        self.assertNotIn('split_ratio', hist['2026-11-20']['S'])
        self.assertEqual(hist['2026-11-21']['S']['px'], 90)
        result = track_vs_bench(hist, top_n=1)
        self.assertEqual((result['strategy_pct'], result['bench_pct']), (-1, 0))

    def test_adjusted_prices_and_unconfirmed_crash(self):
        hist = {f'2026-11-{day}': {'S': {'px': 100}, 'T': {'px': price}}
                for day, price in [(19, 800), (20, 100)]}
        record_splits(hist, {'S': [('2026-11-20', 8)]})
        self.assertEqual(hist['2026-11-20'], {'S': {'px': 100}, 'T': {'px': 100}})

    def test_actual_compound_return_and_future_exclusion(self):
        result = close_return(frame(['2026-08-17', '2026-08-18', '2026-08-19', '2026-08-20'],
                                    [100, 120, 96, 200]), '2026-08-17', '2026-08-19')
        self.assertEqual(result['pct'], -4)
        self.assertEqual(result['end'], '2026-08-19')

    def test_weekend_uses_previous_close(self):
        result = close_return(frame(['2026-08-14', '2026-08-21'], [100, 110]),
                              '2026-08-16', '2026-08-23')
        self.assertEqual((result['start'], result['end'], result['pct']),
                         ('2026-08-14', '2026-08-21', 10))

    def test_missing_start_or_stale_end_is_unavailable(self):
        self.assertIsNone(close_return(frame(['2026-08-18', '2026-08-19'], [100, 110]),
                                      '2026-08-17', '2026-08-19'))
        self.assertIsNone(close_return(frame(['2026-08-17', '2026-08-18'], [100, 110]),
                                      '2026-08-17', '2026-09-01'))
        self.assertIsNone(close_return(frame(['2026-08-17', '2026-08-18'], [0, float('nan')]),
                                      '2026-08-17', '2026-08-18'))

    def test_benchmark_does_not_join_ranked_holdings(self):
        hist = {f'2026-08-{day}': {**{f'S{i}': {'rank': i, 'px': 100} for i in range(1, 6)},
                                  'QQQ': {'px': 100}, 'QLD': {'px': 150}}
                for day in [17, 18, 19]}
        result = track_vs_bench(hist)
        self.assertEqual(result['holding'], ['S1', 'S2', 'S3', 'S4', 'S5'])
        self.assertEqual((result['strategy_pct'], result['bench_pct']), (0, 0))


if __name__ == '__main__':
    unittest.main()
