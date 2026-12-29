"""나무 미국 정규장 종가로 22일 신호를 계산하고 다음 거래일 종가에 매매한다."""
import pandas as pd

WEIGHTS = {"C": [.25, .15, .25, .20, .15], "C-2": [.40, .25, .20, .10, .05]}


def signals(prices):
    stocks = prices.drop(columns="QQQ")
    features = [stocks.shift(21) / stocks.shift(252) - 1,
                stocks / stocks.rolling(200).mean() - 1]
    features.extend(stocks.pct_change(n, fill_method=None) for n in (63, 21, 10))
    dates = prices.index
    candidates = dates[(dates.year >= 2006) & (dates.day >= 22)]
    trades = {}
    for day in candidates[~candidates.to_period("M").duplicated()]:
        index = dates.get_loc(day)
        if index + 1 >= len(dates) - 1:
            continue
        frame = pd.concat([f.loc[day] for f in features], axis=1).dropna()
        if len(frame) < 10:
            continue
        ranks = (frame.rank() - 1) / (len(frame) - 1)
        scores = {"A": frame.iloc[:, :2].mean(axis=1)}
        for name, weights in WEIGHTS.items():
            scores[name] = ranks.mul(weights).sum(axis=1)
        trades[dates[index + 1]] = {key: list(score.nlargest(5).index)
                                    for key, score in scores.items()}
    return trades


def compare(prices, fee=.001):
    trades = signals(prices)
    if len(trades) < 2:
        raise ValueError("비교 가능한 월별 기록 부족")
    bounds = list(trades) + [prices.index[-1]]
    print("TOTAL", bounds[0].date(), bounds[-1].date(), len(trades), "periods")
    rows = []
    for name in ("A", *WEIGHTS, "QQQ"):
        previous = pd.Series(dtype=float)
        chunks = [pd.Series([1.], index=[bounds[0]])]
        changes = []
        for start, end in zip(bounds, bounds[1:]):
            picks = ["QQQ"] if name == "QQQ" else trades[start][name]
            path = prices.loc[start:end, picks] / prices.loc[start, picks]
            if path.isna().any().any():
                raise ValueError(f"{start} {picks} 보유 구간 결측")
            target = pd.Series(1 / len(picks), index=picks)
            volume = target.sub(previous, fill_value=0).abs().sum()
            growth = path.mean(axis=1) * (1 - fee * volume)
            chunks.append(growth.div(growth.shift(fill_value=1)).iloc[1:])
            chunks[-1].iloc[0] = growth.iloc[1]
            changes.append(len(set(picks) - set(previous.index)))
            previous = path.iloc[-1] / path.iloc[-1].sum()
            rows.append([name, start, end, " ".join(picks), volume, growth.iloc[-1] - 1])
        nav = pd.concat(chunks).cumprod()
        drawdown = nav / nav.cummax() - 1
        peak = nav.loc[:drawdown.idxmin()].idxmax()
        recovery = nav.loc[drawdown.idxmin():] >= nav[peak]
        days = (recovery.idxmax() - peak).days if recovery.any() else "미회복"
        years = (nav.index[-1] - nav.index[0]).days / 365.25
        print(f"RESULT {name} CAGR={nav.iloc[-1]**(1/years)-1:.2%} MDD={drawdown.min():.2%} "
              f"recovery={days} changes={sum(changes[1:])/(len(changes)-1):.2f}")
    return pd.DataFrame(rows, columns=["strategy","start","end","holdings","turnover","return"])
