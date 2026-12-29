"""나스닥100 국면 비교. python scripts/ndx_regime.py [마지막 거래일]"""
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

from fetch_data import make_session, swing_regime
from validate_regime import load, swing_state


def classify(price):
    values = price.tolist()
    states = {}
    for threshold in (15, 20, 25):
        ctx = {}
        states[f"{threshold}%"] = [swing_state(values, i, ctx, threshold) == "상승"
                                   for i in range(len(values))]
    slow = price.rolling(200).mean()
    states["MA200"] = price > slow
    states["MA50/200"] = price.rolling(50).mean() > slow
    return pd.DataFrame(states, index=price.index)


def evaluate(price, states, start, end):
    # 주말 종가 신호와 이후 63거래일을 같은 평가 구간 안에 둔다.
    dates = price.loc[start:end].index
    forward = price.loc[dates].shift(-63) / price.loc[dates] - 1
    weekly = dates[~dates.to_period("W-FRI").duplicated(keep="last")]
    returns = forward.loc[weekly].dropna()
    rows = []
    for name, bull in states.loc[dates].items():
        up = bull.loc[returns.index]
        change = bull.ne(bull.shift()).iloc[1:]
        positions = [i for i, flag in enumerate(change, 1) if flag]
        row = {"rule": name, "start": str(returns.index[0].date()),
               "last_signal": str(returns.index[-1].date()), "weeks": len(returns),
               "switches": len(positions),
               "short_spells": sum(b-a <= 20 for a, b in zip(positions, positions[1:])),
               "bear_pct": round(100 * (~bull).mean(), 2)}
        for label, sample in [("bull", returns[up]), ("bear", returns[~up])]:
            row[label+"_n"] = len(sample)
            row[label+"_loss"] = round(100 * (sample < 0).mean(), 2) if len(sample) else None
            row[label+"_mean"] = round(100 * sample.mean(), 2) if len(sample) else None
        rows.append(row)
    return rows


def main():
    yesterday = datetime.now(ZoneInfo("America/New_York")).date() - timedelta(days=1)
    end = sys.argv[1] if len(sys.argv) > 1 else yesterday.isoformat()
    prices = load(make_session(), ["^NDX"])["^NDX"]
    price = pd.Series(prices).sort_index().loc[:end]
    price.index = pd.to_datetime(price.index)
    if price.index[199].year >= 1990 or price.index[-1].year < 2025:
        raise ValueError("지수 이력 부족")
    states = classify(price)
    dates = price.index.strftime("%Y-%m-%d").tolist()
    current = swing_regime(price.tolist(), dates)
    assert (current["regime"] == "상승장") == states["20%"].iloc[-1]
    current.update(ndx=round(price.iloc[-1], 2), trend_date=dates[-1],
                   spy_dd_52w=round((price.iloc[-1]/price.tail(252).max()-1)*100, 1),
                   spy_golden=bool(states["MA50/200"].iloc[-1]),
                   spy_ma200_above=bool(states["MA200"].iloc[-1]))
    output = {"latest": current, "source_start": dates[0]}
    for label, first, last in [("all","1990",end), ("early","1990","2009"),
                               ("recent","2010",end), ("last10","2017",end)]:
        output[label] = evaluate(price, states, first, last)
    events = []
    for name, bull in states.items():
        switches = bull.ne(bull.shift()) & (price.index.year >= 1990)
        for day in price.index[switches]:
            events.append([day.date().isoformat(), name, "상승" if bull[day] else "하락"])
    output["events"] = sorted(events)
    output["episodes"] = {}
    for year in [2000, 2008, 2020, 2022, 2025, 2026]:
        if year > price.index[-1].year:
            continue
        # 해당 연도 중 직전 252거래일 고점 대비 낙폭이 가장 컸던 날과 그 직전 고점.
        trough = (price / price.rolling(252).max()).loc[str(year)].idxmin()
        peak = price.loc[:trough].tail(252).idxmax()
        episode = {"peak": str(peak.date()), "low": str(trough.date()),
                   "dd": round(100*(price[trough]/price[peak]-1), 2)}
        for name, bull in states.loc[peak:trough].items():
            down = bull[~bull]
            if len(down):
                day = down.index[0]
                episode[name] = [str(day.date()), int(bull.index.get_loc(day)),
                                 round(100*(price[day]/price[peak]-1), 2)]
        output["episodes"][year] = episode
    dest = Path(__file__).resolve().parents[1] / "data" / "ndx_regime.json"
    dest.write_text(json.dumps(output, ensure_ascii=False, allow_nan=False, indent=2))
    print(current, output["all"])


if __name__ == "__main__":
    main()
