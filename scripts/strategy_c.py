"""미국 전략 C. 정규장 일봉 기준으로 동일 거래일의 관심종목을 비교한다."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd

from namuh_quotes import NamuhClient, NamuhError

WEIGHTS = {"C": [.25, .15, .25, .20, .15], "C-2": [.40, .25, .20, .10, .05]}
FACTORS = ["mom12_1", "ma200Dist", "ret63", "ret21", "ret10"]


def factors(stocks):
    values = [stocks.shift(21) / stocks.shift(252) - 1,
              stocks / stocks.rolling(200).mean() - 1]
    values.extend(stocks.pct_change(n, fill_method=None) for n in (63, 21, 10))
    return values


def percentile_score(frame, name="C"):
    ranks = (frame.rank() - 1) / (len(frame) - 1)
    # 부동소수점 오차를 제거하고 최종 동점은 티커 순으로 처리한다.
    return ranks.mul(WEIGHTS[name]).sum(axis=1).round(12).sort_index()


def calculate(prices):
    window = prices.tail(253)
    frame = pd.concat([f.iloc[-1] for f in factors(window)], axis=1)
    frame.columns = FACTORS
    eligible = frame.dropna()
    if len(eligible) < 5:
        raise NamuhError("전략 C 일봉 자료 부족")
    scores = percentile_score(eligible) * 100
    return {ticker: {"score": float(scores[ticker]),
                     "factors": (row * 100).round(2).to_dict()}
            for ticker, row in eligible.iterrows()}


def apply_strategy(stocks, previous, client=None, end=None):
    if end is None:
        end = datetime.now(ZoneInfo("America/New_York")).date() - timedelta(days=1)
    if client is None:
        client = NamuhClient.from_env()
    calendar = client.us_daily("QQQ", end)
    if len(calendar) < 253 or (end - max(calendar)).days > 5:
        raise NamuhError("QQQ 거래일 확인 실패")
    days = sorted(calendar)[-253:]
    as_of = days[-1].isoformat()
    tickers = [s["ticker"] for s in stocks if s["theme"] != "지수 ETF"]
    old = previous.get("market", {}).get("strategy_c", {})
    saved = {s["ticker"]: s.get("momentum_c") for s in previous.get("stocks", [])
             if s["theme"] != "지수 ETF"}
    if old.get("as_of") == as_of and set(saved) == set(tickers):
        results = saved
    else:
        series = {}
        for ticker in tickers:
            bars = client.us_daily(ticker, days[-1])
            if not bars or max(bars) != days[-1]:
                raise NamuhError(f"{ticker} 최신 일봉 누락")
            if min(bars) <= days[0] and not bars.keys() >= set(days):
                raise NamuhError(f"{ticker} 일봉 중간 누락")
            series[ticker] = bars
        results = calculate(pd.DataFrame(series, index=days))
    for stock in stocks:
        result = results.get(stock["ticker"])
        stock["momentum_c"] = result
        stock["mom_score"] = result["score"] if result else None
    return {"as_of": as_of, "source": "NAMUH PLUG"}
