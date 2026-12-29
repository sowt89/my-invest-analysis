"""나무 미국 정규장 일봉 제공 범위 및 분할 반영 여부 확인."""
import os
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from namuh_quotes import NamuhClient, NamuhError


def probe(client, end):
    for ticker, until in [('AAPL', date(2005, 12, 30)), ('SNDK', date(2026, 11, 25)),
                          ('QQQ', end)]:
        try:
            prices = client.us_daily(ticker, until, 1000)
        except NamuhError as exc:
            print(ticker, until, exc)
            continue
        if not prices:
            print(ticker, until, '기록 없음')
            continue
        print(ticker, len(prices), min(prices), max(prices))
        if ticker == 'QQQ':
            try:
                prior = client.us_daily(ticker, min(prices) - timedelta(days=1), 1000)
            except NamuhError as exc:
                print("QQQ page 2", exc)
                continue
            print('QQQ page 2', len(prior), min(prior, default=None), max(prior, default=None))
        if ticker == 'SNDK':
            before, after = prices.get(date(2026, 11, 19)), prices.get(date(2026, 11, 20))
            if before and after:
                print('SNDK 분할 전후 종가 비율', round(after / before, 4))


def backtest(client, end):
    import pandas as pd
    from fetch_data import WATCHLIST
    from namuh_backtest import compare

    series = {}
    for ticker, *_ in WATCHLIST:
        try:
            bars = client.us_daily(ticker, end, 1000)
            if not bars:
                raise NamuhError("기록 없음")
            print("coverage", ticker, len(bars), min(bars), max(bars))
            series[ticker] = bars
        except NamuhError as exc:
            print("FAIL", ticker, exc)
            if "429" in str(exc):
                raise
    if len(series) != len(WATCHLIST):
        raise NamuhError("일부 종목 조회 실패")
    prices = pd.DataFrame(series).sort_index().dropna(subset=["QQQ"])
    prices.index = pd.to_datetime(prices.index)
    if (end - prices.index[-1].date()).days > 5:
        raise NamuhError("지연된 미국 시세")
    print("TOTAL symbols", len(series)-1, "eligible", (prices.count() >= 253).sum()-1)
    for ticker, prices_col in prices.items():
        moves = prices_col.pct_change(fill_method=None)
        if (moves < -.55).any() or (moves > 1).any():
            raise NamuhError(f"{ticker} 가격 급변, 분할 여부 확인 필요")
    if "2026-11-20" in prices.index:
        ratio = prices.loc["2026-11-20", "SNDK"] / prices.loc["2026-11-19", "SNDK"]
        print("SNDK ratio", ratio)
        if not .83 < ratio < .85:
            raise NamuhError("분할 반영 여부 확인 필요")
    output = compare(prices)
    for row in output[output.start >= "2026-10-01"].values:
        print("RESULT", row[0], row[1].date(), row[3], f"{row[-1]:.2%}")
    output.to_csv("namuh-monthly.csv", index=False)


if __name__ == '__main__':
    yesterday = datetime.now(ZoneInfo('America/New_York')).date() - timedelta(days=1)
    client = NamuhClient.from_env()
    if os.environ.get("NAMUH_MODE") == "backtest":
        backtest(client, yesterday)
    else:
        probe(client, yesterday)
