#!/usr/bin/env python3
"""나만의 투자분석 — 실데이터 수집 스크립트.

yfinance로 워치리스트 50종목의 시세·1년 주가·재무·마진·컨센서스와
시장지표(^VIX, ^NDX 52주 낙폭·국면, CNN Fear & Greed)를 수집해
data.json으로 저장한다. QQQ 포함 51개 티커 중 지수 ETF는 순위에서 제외한다.
인자 us|kr로 시장을 고른다. 한국은 WATCHLIST_KR·KPI200·data_kr.json을 쓴다(MARKETS 표).

매매 판단은 모멘텀 횡단면 순위(모멘텀 + 200일선 이격도)를 기준으로 한다.
모멘텀 = 최근 1개월을 제외한 12개월 수익률(12-1 모멘텀, 단기 반전 효과 제거).
관심종목 백테스트는 오늘의 시총 상위 목록을 고정해 돌리는 셈이라 문서에 싣지 않는다
(backtest_momentum.py는 연구용). 편향 없는 성과 자료는 전략 vs 지수 기록뿐이다.
  순위 구간은 상위 5 / 6~15위 / 16위↓ 로만 표시하며 매매 지시가 아니다.

실적·밸류·재무 3축 점수는 참고 지표다. SEC 원본 재무제표로 2010~2026년을
검증한 결과 실적·재무 점수의 예측력은 확인되지 않았다
(scripts/validate_axis_scores.py).
역발상 점수는 예측력이 음수로 측정돼 서비스에서 제거했다(재현: backtest_legacy.py).
"""

import json
import math
import os
import sys
import time
import traceback
from collections import Counter
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo

import requests as std_requests
import yfinance as yf
from curl_cffi import requests as curl_requests
from namuh_quotes import NamuhClient, NamuhError
from strategy_c import apply_strategy, completed_day

# ---------------------------------------------------------------- watchlist
# 두 시장 모두 "지수 시가총액 상위 50"을 기계적으로 뽑는다 (index_top_watchlist.py가 매주 점검).
# 사람이 "요즘 뜨는 회사"를 손으로 넣는 여지를 없애 목록에 사후 판단이 쌓이지 않게 한다.
# 지수에서 빠지거나 50위 밖으로 밀리면 제외, 50위 안에 들어오면 편입. 자동 교체는 하지 않고
# 주간 점검 로그를 보고 사람이 반영한다. 같은 회사의 다른 주식 클래스(GOOG/GOOGL)는 하나로 센다.
# 모멘텀 순위도 이 50종목 안에서만 매긴다.
WATCHLIST = [        # 미국: 나스닥100 시총 상위 50 (2026-10-07 기준) + 지수 ETF
    ("QQQ", "NASDAQ 100", "지수 ETF"),  # TIGER 미국나스닥100 참고용
    ("NVDA", "NVIDIA", "매그니피센트7"),
    ("AAPL", "Apple", "매그니피센트7"),
    ("GOOGL", "Alphabet", "매그니피센트7"),
    ("MSFT", "Microsoft", "매그니피센트7"),
    ("AMZN", "Amazon", "매그니피센트7"),
    ("SPCX", "SpaceX", "우주"),
    ("META", "Meta Platforms", "매그니피센트7"),
    ("AVGO", "Broadcom", "반도체"),
    ("TSLA", "Tesla", "매그니피센트7"),
    ("MU", "Micron Technology", "반도체"),
    ("AMD", "AMD", "반도체"),
    ("WMT", "Walmart", "소비재"),
    ("ASML", "ASML", "반도체"),
    ("INTC", "Intel", "반도체"),
    ("CSCO", "Cisco Systems", "기술"),
    ("PLTR", "Palantir", "SW 주식"),
    ("AMAT", "Applied Materials", "반도체"),
    ("LRCX", "Lam Research", "반도체"),
    ("COST", "Costco", "소비재"),
    ("PANW", "Palo Alto Networks", "SW 주식"),
    ("ARM", "Arm Holdings", "반도체"),
    ("NFLX", "Netflix", "커뮤니케이션"),
    ("CRWD", "CrowdStrike", "SW 주식"),
    ("TXN", "Texas Instruments", "반도체"),
    ("MRVL", "Marvell Technology", "반도체"),
    ("KLAC", "KLA", "반도체"),
    ("SNDK", "SanDisk", "반도체"),
    ("LIN", "Linde", "산업재"),
    ("AMGN", "Amgen", "헬스케어"),
    ("SHOP", "Shopify", "SW 주식"),
    ("ADI", "Analog Devices", "반도체"),
    ("QCOM", "Qualcomm", "반도체"),
    ("STX", "Seagate Technology", "반도체"),
    ("GILD", "Gilead Sciences", "헬스케어"),
    ("TMUS", "T-Mobile US", "커뮤니케이션"),
    ("PEP", "PepsiCo", "소비재"),
    ("WDC", "Western Digital", "반도체"),
    ("ISRG", "Intuitive Surgical", "헬스케어"),
    ("FTNT", "Fortinet", "SW 주식"),
    ("VRTX", "Vertex Pharmaceuticals", "헬스케어"),
    ("BKNG", "Booking Holdings", "기술"),
    ("PDD", "PDD Holdings", "기술"),
    ("SBUX", "Starbucks", "소비재"),
    ("CEG", "Constellation Energy", "전력"),
    ("ADP", "Automatic Data Processing", "SW 주식"),
    ("LITE", "Lumentum", "반도체"),
    ("DDOG", "Datadog", "SW 주식"),
    ("CDNS", "Cadence Design", "반도체"),
    ("SNPS", "Synopsys", "반도체"),
    ("ABNB", "Airbnb", "기술"),
]

# 한국: 코스피(KODEX 200 구성) 시총 상위 50 (2026-10-07 기준, 보통주만) + 지수 ETF
# 야후 시총이 비는 종목(한국전력)은 DART 주식수 x 주가로 순위를 매겼다.
WATCHLIST_KR = [
    ("069500.KS", "KODEX 200", "지수 ETF"),
    ("005930.KS", "삼성전자", "반도체"),
    ("000660.KS", "SK하이닉스", "반도체"),
    ("402340.KS", "SK스퀘어", "지주"),
    ("009150.KS", "삼성전기", "전자"),
    ("373220.KS", "LG에너지솔루션", "배터리"),
    ("005380.KS", "현대차", "자동차"),
    ("207940.KS", "삼성바이오로직스", "바이오"),
    ("105560.KS", "KB금융", "금융"),
    ("028260.KS", "삼성물산", "지주"),
    ("034020.KS", "두산에너빌리티", "전력"),
    ("032830.KS", "삼성생명", "금융"),
    ("012450.KS", "한화에어로스페이스", "방산"),
    ("055550.KS", "신한지주", "금융"),
    ("006400.KS", "삼성SDI", "배터리"),
    ("000270.KS", "기아", "자동차"),
    ("329180.KS", "HD현대중공업", "조선"),
    ("068270.KS", "셀트리온", "바이오"),
    ("066570.KS", "LG전자", "전자"),
    ("086790.KS", "하나금융지주", "금융"),
    ("012330.KS", "현대모비스", "자동차"),
    ("034730.KS", "SK", "지주"),
    ("010120.KS", "LS일렉트릭", "전력"),
    ("035420.KS", "NAVER", "인터넷"),
    ("096770.KS", "SK이노베이션", "에너지"),
    ("000810.KS", "삼성화재", "금융"),
    ("042700.KS", "한미반도체", "반도체"),
    ("298040.KS", "효성중공업", "전력"),
    ("000150.KS", "두산", "지주"),
    ("316140.KS", "우리금융지주", "금융"),
    ("005490.KS", "POSCO홀딩스", "배터리"),
    ("267260.KS", "HD현대일렉트릭", "전력"),
    ("042660.KS", "한화오션", "조선"),
    ("051910.KS", "LG화학", "화학"),
    ("010130.KS", "고려아연", "소재"),
    ("009540.KS", "HD한국조선해양", "조선"),
    ("138040.KS", "메리츠금융지주", "금융"),
    ("011200.KS", "HMM", "해운"),
    ("010950.KS", "S-Oil", "에너지"),
    ("017670.KS", "SK텔레콤", "통신"),
    ("015760.KS", "한국전력", "전력"),
    ("033780.KS", "KT&G", "소비재"),
    ("006800.KS", "미래에셋증권", "금융"),
    ("003670.KS", "포스코퓨처엠", "배터리"),
    ("003550.KS", "LG", "지주"),
    ("010140.KS", "삼성중공업", "조선"),
    ("018260.KS", "삼성SDS", "SW"),
    ("024110.KS", "기업은행", "금융"),
    ("272210.KS", "한화시스템", "방산"),
    ("011070.KS", "LG이노텍", "전자"),
    ("035720.KS", "카카오", "인터넷"),
]

# 시장별 설정 — 코드는 하나를 공유하고 이 표만 갈아끼운다
MARKETS = {
    "us": {"watchlist": WATCHLIST, "bench": "QQQ", "trend": "^NDX",
           "idx": [],
           "fear_greed": True, "pit": "sec_pit.json", "live_quote": True,
           "currency": "$", "out": "data.json", "hist": "history.json"},
    "kr": {"watchlist": WATCHLIST_KR, "bench": "069500.KS", "trend": "KPI200",
           "idx": [("kosdaq", "^KQ11"), ("usdkrw", "KRW=X")],
           "fear_greed": False, "pit": "dart_pit.json", "live_quote": False,
           "currency": "₩", "out": "data_kr.json", "hist": "history_kr.json"},
}

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_PATH = os.path.join(_ROOT, "data.json")      # main()에서 시장에 맞게 교체된다
HIST_PATH = os.path.join(_ROOT, "history.json")
PIT_PATH = os.path.join(_ROOT, "data", "sec_pit.json")   # main()에서 시장에 맞게 교체된다
HIST_DAYS = 1095  # 3년 (초과분은 archive/history-YYYY.json으로 이관)
ARCHIVE_DIR = os.path.join(_ROOT, "archive")
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")


# ---------------------------------------------------------------- session
def make_session():
    """야후 접속용 curl_cffi 세션. 브라우저 TLS 지문(impersonate)이 막히는
    프록시 환경에서는 일반 세션으로 폴백한다."""
    ca = os.environ.get("YF_CA_BUNDLE")
    if not ca and os.path.exists("/root/.ccr/ca-bundle.crt"):
        ca = "/root/.ccr/ca-bundle.crt"
    verify = ca if ca else True
    test_url = "https://query1.finance.yahoo.com/v8/finance/chart/SPY?range=1d&interval=1d"
    try:
        s = curl_requests.Session(impersonate="chrome", verify=verify)
        s.get(test_url, timeout=15).raise_for_status()
        print("session: curl_cffi (impersonate=chrome)")
        return s
    except Exception:
        pass
    s = curl_requests.Session(verify=verify, headers={"User-Agent": UA})
    print("session: curl_cffi (plain)")
    return s


# ---------------------------------------------------------------- helpers
def rnd(x, d=2):
    if x is None:
        return None
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    if math.isnan(x) or math.isinf(x):
        return None
    return round(x, d)


def pick_row(df, names):
    """재무제표 DataFrame에서 이름 후보 중 첫 매칭 행을 반환."""
    if df is None or getattr(df, "empty", True):
        return None
    for n in names:
        if n in df.index:
            return df.loc[n]
    return None


def series_vals(row, cols):
    out = []
    for c in cols:
        try:
            v = row[c]
            out.append(None if v is None or (isinstance(v, float) and math.isnan(v)) else float(v))
        except Exception:
            out.append(None)
    return out


def closes_of(h):
    """가격 히스토리에서 NaN(미확정 당일 봉)을 제외한 종가 리스트."""
    if h is None or len(h) == 0:
        return []
    return [float(x) for x in h["Close"] if x == x]


def compute_rsi(closes, period=14):
    if len(closes) < period + 1:
        return None
    gains, losses = [], []
    for i in range(1, len(closes)):
        ch = closes[i] - closes[i - 1]
        gains.append(max(ch, 0.0))
        losses.append(max(-ch, 0.0))
    avg_g = sum(gains[:period]) / period
    avg_l = sum(losses[:period]) / period
    for i in range(period, len(gains)):
        avg_g = (avg_g * (period - 1) + gains[i]) / period
        avg_l = (avg_l * (period - 1) + losses[i]) / period
    if avg_l == 0:
        return 100.0
    rs = avg_g / avg_l
    return 100 - 100 / (1 + rs)


def retry(fn, tries=3, delay=2.0, default=None):
    for i in range(tries):
        try:
            return fn()
        except Exception:
            if i == tries - 1:
                return default
            time.sleep(delay * (2 ** i))
    return default


# ---------------------------------------------------------------- scoring rules
# 3축 참고 점수(실적·밸류·재무). 예측력 미확인이라 백테스트 순위에는 쓰지 않는다.


def margin_trend(d):
    """영업이익률 방향(%p): 최근 분기 vs 1년 전 같은 분기. 자료 부족이면 None."""
    qr, qo = d.get("qRev") or [], d.get("qOp") or []
    if len(qr) >= 5 and qr[-1] and qr[-5] and qo[-1] is not None and qo[-5] is not None:
        return (qo[-1] / qr[-1] - qo[-5] / qr[-5]) * 100
    return None

def growth_score(d):
    """실적 점수 (-7 ~ +8). 매출 성장·어닝 서프라이즈·마진 방향.
    ※ 과거 데이터 재현 불가로 백테스트 미검증 참고 지표."""
    pts = {}
    yoy = d.get("revG", [None]*3)[1]
    pts["yoy"] = 0 if yoy is None else (2 if yoy >= 25 else 1 if yoy >= 10 else
                                        -2 if yoy <= -10 else -1 if yoy < 0 else 0)
    cagr = d.get("revG", [None]*3)[2]
    pts["cagr"] = 0 if cagr is None else (2 if cagr >= 20 else 1 if cagr >= 10 else -1 if cagr < 0 else 0)
    sp = d.get("surprise")
    pts["surprise"] = 0 if sp is None else (1 if sp >= 10 else -2 if sp <= -10 else -1 if sp < 0 else 0)
    fg_ = d["est"][0].get("g") if d.get("est") else None
    pts["fwdGrowth"] = 0 if fg_ is None else (2 if fg_ >= 20 else 1 if fg_ >= 10 else -1 if fg_ < 0 else 0)
    mt = margin_trend(d)
    pts["marginTrend"] = 0 if mt is None else (1 if mt >= 2 else -1 if mt <= -2 else 0)
    return sum(pts.values()), pts


def valuation_score(d):
    """밸류 점수 (-5 ~ +6). 낮은 가격에 거래되는가.
    ※ 백테스트 미검증 참고 지표."""
    pts = {}
    g = d.get("gap")
    pts["perGap"] = 0 if g is None else (2 if g <= -20 else 1 if g <= -5 else
                                         -2 if g >= 30 else -1 if g >= 10 else 0)
    psr, avg = d.get("psr"), d.get("avgPsr")
    pr = (psr / avg - 1) * 100 if (psr and avg) else None
    pts["psrGap"] = 0 if pr is None else (1 if pr <= -20 else -1 if pr >= 50 else 0)
    f = d.get("fcfY")
    pts["fcfYield"] = 0 if f is None else (2 if f >= 5 else 1 if f >= 3 else -1 if f < 0 else 0)
    peg = d.get("peg")
    pts["peg"] = 0 if peg is None else (1 if peg < 1 else -1 if peg > 2.5 else 0)
    return sum(pts.values()), pts


def finance_score(d):
    """재무 점수 (-6 ~ +7). 수익성과 재무 건전성.
    ※ 백테스트 미검증 참고 지표."""
    pts = {}
    op = d.get("op")
    pts["opMargin"] = 0 if op is None else (2 if op >= 30 else 1 if op >= 15 else -2 if op < 0 else 0)
    roe = d.get("roe")
    pts["roe"] = 0 if roe is None else (2 if roe >= 30 else 1 if roe >= 15 else -1 if roe < 0 else 0)
    de = d.get("ltDE")
    pts["debt"] = 0 if de is None else (1 if de <= 0.5 else -1 if de >= 2 else 0)
    cr = d.get("curR")
    pts["current"] = 0 if cr is None else (1 if cr >= 1.5 else -1 if cr < 1 else 0)
    fm = d.get("fcfM")
    pts["fcfMargin"] = 0 if fm is None else (1 if fm >= 15 else -1 if fm < 0 else 0)
    return sum(pts.values()), pts


def fg_label(v):
    if v is None: return "정보 없음"
    if v <= 25: return "극단적 공포"
    if v <= 45: return "공포"
    if v <= 55: return "중립"
    if v <= 75: return "탐욕"
    return "극단적 탐욕"


# ---------------------------------------------------------------- market
def fetch_fear_greed():
    try:
        r = std_requests.get(
            "https://production.dataviz.cnn.io/index/fearandgreed/graphdata",
            headers={"User-Agent": UA, "Accept": "application/json"}, timeout=20)
        r.raise_for_status()
        return float(r.json()["fear_and_greed"]["score"])
    except Exception as e:
        print(f"  ! Fear&Greed 수집 실패: {e}")
        return None


def swing_regime(closes, dates, th=20):
    """지수 고점·저점 대비 th% 반전으로 상승장·하락장을 가른다.

    Lunde-Timmermann(2004)의 20% 기준을 실시간 계산이 가능한 형태로 옮긴 것이다.
    (원래 방식은 사후에 고점·저점을 찾으므로 오늘 시점에서는 쓸 수 없다.)
    반환: {regime, regime_since, regime_dd} — 상태, 시작일, 고점 대비 하락률(%)
    """
    state, peak, trough, since = "상승장", closes[0], closes[0], dates[0]
    for p, d in zip(closes, dates):
        peak, trough = max(peak, p), min(trough, p)
        if state == "상승장" and p <= peak * (1 - th / 100):
            state, trough, since = "하락장", p, d
        elif state == "하락장" and p >= trough * (1 + th / 100):
            state, peak, since = "상승장", p, d
    return {"regime": state, "regime_since": since,
            "regime_dd": rnd((closes[-1] / peak - 1) * 100, 1)}


def kospi200_history(end):
    """네이버 증권 코스피200 일봉. ETF 시세와 별도로 지수 종가를 수집한다."""
    response = std_requests.get(
        "https://api.stock.naver.com/chart/domestic/index/KPI200/day",
        params={"startDateTime": "19900101", "endDateTime": end.strftime("%Y%m%d")},
        timeout=20)
    response.raise_for_status()
    prices = {}
    for row in response.json():
        day = datetime.strptime(row["localDate"], "%Y%m%d").date()
        close = float(row["closePrice"])
        if not math.isfinite(close) or close <= 0:
            raise ValueError("코스피200 종가 오류")
        if day <= end:
            prices[day.isoformat()] = close
    if len(prices) < 252 or (end - datetime.fromisoformat(max(prices)).date()).days > 7:
        raise ValueError("코스피200 이력 부족 또는 갱신 지연")
    return prices


def fetch_market(session, cfg):
    """시장 지표. 지수 구성과 추세 기준 종목은 시장별 설정을 따른다.

    한국은 변동성지수(VKOSPI)가 야후에 없고 공포·탐욕 지수도 미국 전용이라
    해당 항목이 비고, 대신 원달러 환율을 지수 목록에 담는다.
    """
    out = {}
    def last_close(sym, period="5d"):
        c = closes_of(yf.Ticker(sym, session=session).history(period=period, interval="1d"))
        return c[-1] if c else None

    if cfg["fear_greed"]:
        out["vix"] = rnd(retry(lambda: last_close("^VIX")), 2)
    for key, sym in cfg["idx"]:
        out[key] = rnd(retry(lambda: last_close(sym)), 2 if key == "usdkrw" else 0)

    if cfg["trend"] == "KPI200":
        prices = retry(lambda: kospi200_history(completed_day("kr")))
        if not prices:
            raise RuntimeError("코스피200 지수 갱신 실패")
        dates = sorted(prices)
        closes = [prices[day] for day in dates]
        out["kospi200"] = rnd(closes[-1], 2)
    else:
        h = yf.Ticker(cfg["trend"], session=session).history(period="max", interval="1d")
        now = datetime.now(ZoneInfo("America/New_York"))
        if now.hour < 16:
            h = h[h.index.date < now.date()]
        closes = closes_of(h)
        dates = [d.strftime("%Y-%m-%d") for d, v in zip(h.index, h["Close"]) if v == v]
        if len(closes) < 252:
            raise RuntimeError("나스닥100 지수 이력 부족")
        out["ndx"] = rnd(closes[-1], 2)
    out["trend_date"] = dates[-1]
    ma200 = sum(closes[-200:]) / 200
    out["spy_golden"] = sum(closes[-50:]) / 50 > ma200
    out["spy_ma200_above"] = closes[-1] > ma200
    out["spy_dd_52w"] = rnd((closes[-1] / max(closes[-252:]) - 1) * 100, 1)
    out.update(swing_regime(closes, dates))

    if cfg["fear_greed"]:
        fg = fetch_fear_greed()
        out["fear_greed"] = rnd(fg, 0)
        out["fg_label"] = fg_label(fg)
    return out


# ---------------------------------------------------------------- per stock
def load_history():
    """일별 스냅샷 {"YYYY-MM-DD": {"NVDA": {"per":.., "rank":.., "px":.., ...}, ...}}."""
    try:
        with open(HIST_PATH, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def score_inputs(d):
    """3축 점수의 원자료. 나중에 기준을 바꿔 재채점·예측력(IC) 측정을 하기 위해 함께 남긴다."""
    psr, apsr = d.get("psr"), d.get("avgPsr")
    mt = rnd(margin_trend(d), 2)
    rev = d.get("revG", [None] * 3)
    raw = {"yoy": rev[1], "cagr": rev[2], "sp": d.get("surprise"),
           "fwdG": d["est"][0].get("g") if d.get("est") else None, "mt": mt,
           "gap": d.get("gap"), "psrG": rnd((psr / apsr - 1) * 100, 1) if (psr and apsr) else None,
           "fcfY": d.get("fcfY"), "peg": d.get("peg"),
           "op": d.get("op"), "roe": d.get("roe"), "de": d.get("ltDE"),
           "cr": d.get("curR"), "fcfM": d.get("fcfM")}
    return {k: v for k, v in raw.items() if v is not None}


def archive_old(rows, prefix="history"):
    """보관 기간이 지난 스냅샷을 삭제하지 않고 연도별 파일로 옮겨 연속성을 유지한다."""
    if not rows:
        return
    os.makedirs(ARCHIVE_DIR, exist_ok=True)
    for year in sorted({d[:4] for d in rows}):
        path = os.path.join(ARCHIVE_DIR, f"{prefix}-{year}.json")
        try:
            with open(path, encoding="utf-8") as f:
                cur = json.load(f)
        except Exception:
            cur = {}
        cur.update({d: v for d, v in rows.items() if d[:4] == year})
        with open(path, "w", encoding="utf-8") as f:
            json.dump(dict(sorted(cur.items())), f, ensure_ascii=False, separators=(",", ":"))
        print(f"  아카이브 {os.path.basename(path)}: {len(cur)}일")


def record_splits(hist, events):
    """일봉 분할일과 UTC 스냅샷의 가격 단위 변경일이 다를 수 있다."""
    days = sorted(hist)
    for ticker, splits in events.items():
        for ex_date, ratio in splits:
            if not math.isfinite(ratio) or ratio <= 0 or ratio == 1:
                continue
            # 장 시작 전 수집, 주말, 휴일에는 구주 가격이 며칠 더 남는다.
            deadline = (datetime.fromisoformat(ex_date) + timedelta(days=4)).date().isoformat()
            for prev, cur in zip(days, days[1:]):
                if cur < ex_date or (cur > deadline and prev >= ex_date):
                    continue
                old = hist[prev].get(ticker)
                new = hist[cur].get(ticker)
                if not isinstance(old, dict) or not isinstance(new, dict):
                    continue
                if new.get("split_date") == ex_date:
                    new["split_ratio"] = ratio
                    break
                if not old.get("px") or not new.get("px"):
                    continue
                change = new["px"] / old["px"]
                # 이미 같은 단위이면 보정하지 않는다. 역분할에도 동일하게 적용.
                if change > 0 and abs(math.log(change * ratio)) < abs(math.log(change)):
                    new.update(split_date=ex_date, split_ratio=ratio)
                    break


def save_history(hist, stocks, events=None, signal_date=None):
    """오늘 첫 실행(또는 순위·점수가 빠진 스냅샷)에 추가하고 3년 초과분은 제거."""
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    prev_today = hist.get(today)
    complete = lambda k: any(isinstance(r, dict) and r.get(k) is not None
                             for r in (prev_today or {}).values())
    if today not in hist or not complete("rank") or not complete("gs"):
        snap = {}
        for s in stocks:
            d = s["detail"]
            eps = d["est"][0].get("eps") if d.get("est") else None  # 당해연도 EPS 컨센서스 (리비전 추적용)
            rec = {"per": d.get("fwdPer"), "eps": eps,
                   "rank": s.get("mom_rank"), "mom": s.get("mom_score"),
                   "px": s.get("price"),                      # 사후 수익률 계산용
                   "gs": s.get("grow_score"), "vs": s.get("val_score"),
                   "fs": s.get("fin_score"), "raw": score_inputs(d) or None}
            if signal_date and s["theme"] == "지수 ETF":
                rec["strategy_c_date"] = signal_date
            if any(v is not None for v in rec.values()):
                snap[s["ticker"]] = rec
        if snap:
            hist[today] = snap   # 같은 날 재수집 시 누락 필드(순위 등)를 채운다
    record_splits(hist, events or {})
    cutoff = (datetime.now(timezone.utc) - timedelta(days=HIST_DAYS)).strftime("%Y-%m-%d")
    archive_old({d: v for d, v in hist.items() if d < cutoff},
                os.path.splitext(os.path.basename(HIST_PATH))[0])
    hist = {d: v for d, v in hist.items() if d >= cutoff}
    with open(HIST_PATH, "w", encoding="utf-8") as f:
        json.dump(dict(sorted(hist.items())), f, ensure_ascii=False, separators=(",", ":"))
    return hist


def load_pit():
    """원본 재무 시계열 (미국 SEC → sec_pit.json · 한국 DART → dart_pit.json). 없으면 빈 dict."""
    try:
        with open(PIT_PATH, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def splits_of(h):
    """가격 히스토리의 액면분할 이벤트 [(날짜, 배율)]. 예: 10:1 분할 → 10.0"""
    if h is None or len(h) == 0 or "Stock Splits" not in h:
        return []
    return [(d.strftime("%Y-%m-%d"), float(x)) for d, x in zip(h.index, h["Stock Splits"])
            if x == x and x and x != 1]


def adj_shares(row, splits):
    """보고서 주식수를 오늘 기준으로 환산한다.

    야후 주가는 분할 소급 조정돼 있지만 보고서 주식수는 당시 그대로이므로,
    제출 뒤에 일어난 분할 배율을 곱해 주지 않으면 분할 전 구간의 배수가 배율만큼
    작게 계산된다 (예: 10:1 분할 전 PER이 1/10로 나온다).
    """
    sh = row["sh"]
    for d, ratio in splits:
        if d > row["filed"]:
            sh *= ratio
    return sh


MULTIPLE_CAP = {"niTtm": 200, "revTtm": 100}   # 이 위는 배수가 의미를 잃는 구간


def sec_multiple(rows, dates, closes, key, weeks=None, splits=(), current_price=None):
    """각 시점의 배수(주가 x 당시 발행주식수 / 당시 TTM 지표)를 실측 계산한다.

    반환: (평균, 최신값). 산출 불가면 (None, None).
    key="revTtm"이면 PSR, "niTtm"이면 PER.
    적자 구간(분모 <= 0)과 MULTIPLE_CAP을 넘는 구간(매출·이익이 0에 가까워
    배수가 수천 배로 튀는 초기 기업)은 배수가 의미를 잃으므로 제외한다.
    splits: 분할 이벤트 [(날짜, 배율)] — 제출 뒤 분할은 주식수에 소급 반영한다.
    주식수가 믿을 만한지는 호출부에서 시가총액으로 먼저 확인한다.
    """
    cap = MULTIPLE_CAP[key]
    usable = [r for r in rows if r.get("sh") and (r.get(key) or 0) > 0]
    if len(usable) < 8 or not dates:
        return None, None
    if weeks:
        dates, closes = dates[-weeks:], closes[-weeks:]
    vals, idx = [], 0
    for d, px in zip(dates, closes):
        while idx + 1 < len(usable) and usable[idx + 1]["filed"] <= d:
            idx += 1
        r = usable[idx]
        if r["filed"] <= d:
            v = px * adj_shares(r, splits) / r[key]
            if v <= cap:          # 분모가 0에 가까운 구간은 평균을 왜곡하므로 뺀다
                vals.append(v)
    if len(vals) < 20:
        return None, None
    avg = sum(vals) / len(vals)
    # 최신값은 '마지막 흑자 행'이 아니라 진짜 최신 행으로 계산한다.
    # 최신 분기가 적자면 배수가 없다(None) — 예전 흑자 배수를 대신 쓰지 않는다.
    latest = [r for r in rows if r.get("sh")][-1]
    if (latest.get(key) or 0) <= 0:
        return avg, None
    now = (current_price if current_price is not None else closes[-1]) * adj_shares(latest, splits) / latest[key]
    return avg, (now if now <= cap else None)


REBAL_DAY = 22          # 매달 이 날짜를 기준으로 교체한다 (휴장이면 다음 기록일)


def period_of(d, day=REBAL_DAY):
    """그 날짜가 속한 보유 구간 라벨. 기준일 전이면 전월 구간이다.

    예: 기준 22일이면 9월 21일은 '2026-08' 구간, 9월 22일부터 '2026-09' 구간.
    """
    y, m = int(d[:4]), int(d[5:7])
    if int(d[8:10]) < day:
        y, m = (y - 1, 12) if m == 1 else (y, m - 1)
    return f"{y:04d}-{m:02d}"


def track_vs_bench(hist, bench="QQQ", top_n=5):
    """축적 기록으로 전략과 지수의 실제 성과를 비교한다.

    전략: 그날의 모멘텀 상위 N종목 균등보유. 매달 22일(휴장이면 다음 기록일)에
          교체한다.
    지수: 첫날 매수 후 보유.
    거래비용·세금은 반영하지 않는다. 백테스트가 아니라 실제 축적 기록이다.
    """
    days = sorted(hist)
    if len(days) < 2:
        return None
    def daily_return(prev, cur, ticker):
        old = hist[prev].get(ticker)
        new = hist[cur].get(ticker)
        if not isinstance(old, dict) or not isinstance(new, dict):
            return None
        if not old.get("px") or not new.get("px"):
            return None
        return new["px"] * new.get("split_ratio", 1) / old["px"] - 1

    def top(d):
        ranked = sorted((r["rank"], t) for t, r in hist[d].items()
                        if isinstance(r, dict) and r.get("rank") and r.get("px"))
        return [t for _, t in ranked[:top_n]] if len(ranked) >= top_n else None

    held, period, sv, bv = [], None, 1.0, 1.0
    first_c_trade = None
    for prev, cur in zip(days, days[1:]):
        if held:                                   # 보유 중이면 하루 수익률 반영
            rets = [r for t in held if (r := daily_return(prev, cur, t)) is not None]
            if rets:
                sv *= 1 + sum(rets) / len(rets)
        bench_return = daily_return(prev, cur, bench)
        if bench_return is not None:
            bv *= 1 + bench_return
        benchmark = hist[cur].get(bench)
        signal = benchmark.get("strategy_c_date") if isinstance(benchmark, dict) else None
        current_period = period_of(signal or cur)
        if not held or current_period > period:
            picked = top(cur)
            if picked:
                held, period = picked, current_period
                if signal and not first_c_trade:
                    first_c_trade = cur
    return {"start": days[0], "days": len(days), "rebal_day": REBAL_DAY,
            "strategy_pct": rnd((sv - 1) * 100, 2),
            "bench": bench, "bench_pct": rnd((bv - 1) * 100, 2),
            "holding": held, **({"first_c_trade": first_c_trade} if first_c_trade else {})}


def close_return(frame, start, end):
    """동일 기록 기간의 분할 조정 종가 수익률. 휴장일은 직전 종가를 쓴다."""
    if frame is None or frame.empty or 'Close' not in frame:
        return None
    prices = {}
    for stamp, value in frame['Close'].items():
        if value is not None and math.isfinite(float(value)) and float(value) > 0:
            prices[stamp.strftime('%Y-%m-%d')] = float(value)
    first = sorted(d for d in prices if d <= start)
    last = sorted(d for d in prices if d <= end)
    if not first or not last:
        return None
    d0, d1 = first[-1], last[-1]
    # 시작점이 없거나 오래된 가격만 있으면 0%나 짧아진 기간으로 대체하지 않는다.
    if d0 >= d1 or any((datetime.fromisoformat(target) - datetime.fromisoformat(actual)).days > 7
                       for target, actual in [(start, d0), (end, d1)]):
        return None
    return {'pct': rnd((prices[d1] / prices[d0] - 1) * 100, 2),
            'start': d0, 'end': d1, 'start_price': rnd(prices[d0], 4),
            'end_price': rnd(prices[d1], 4), 'price_basis': 'split_adjusted_close'}


def fetch_qld_track(session, start, end):
    """QLD 실제 종가로 별도 비교. 기존 전략·QQQ 기록과 종목 순위는 유지."""
    now = datetime.now(ZoneInfo('America/New_York'))
    # 장중의 미완성 일봉을 종가로 표시하지 않는다.
    last_closed = now.date() if now.hour >= 16 else now.date() - timedelta(days=1)
    end = min(end, last_closed.isoformat())
    first = datetime.fromisoformat(start) - timedelta(days=7)
    stop = datetime.fromisoformat(end) + timedelta(days=1)
    frame = retry(lambda: yf.Ticker('QLD', session=session).history(
        start=first.strftime('%Y-%m-%d'), end=stop.strftime('%Y-%m-%d'),
        interval='1d', auto_adjust=False))
    return close_return(frame, start, end)


def fetch_stock(session, ticker, name, theme, pit, quote=None):
    tk = yf.Ticker(ticker, session=session)
    info = retry(lambda: tk.info, default={}) or {}

    # ---- 가격 히스토리 (5년 주봉: 1년 차트 + 3Y/5Y 평균 프록시, 6개월 일봉: RSI·거래량)
    h5 = retry(lambda: tk.history(period="5y", interval="1wk"))
    hd = retry(lambda: tk.history(period="6mo", interval="1d"))

    hd_closes = closes_of(hd)
    price = info.get("currentPrice") or info.get("regularMarketPrice")
    if price is None and hd_closes:
        price = hd_closes[-1]
    if quote is not None:
        # Yahoo 배수·시총의 가격 기준도 나무 조회가에 맞춘다.
        if price and float(price) > 0:
            ratio = quote["price"] / float(price)
            for field in ("marketCap", "forwardPE", "priceToSalesTrailing12Months"):
                if info.get(field) is not None:
                    info[field] *= ratio
        price = quote["price"]
    if price is None:
        raise RuntimeError("가격 정보 없음")
    price = float(price)

    prices, price_dates, dates5 = [], [], []
    ret12 = dd = ytd = None
    avg5y_px = None
    closes5 = closes_of(h5)   # 주봉 종가 5년 (미확정 봉 제외)
    if len(closes5) > 5:
        dates5 = [d.strftime("%Y-%m-%d") for d, x in zip(h5.index, h5["Close"]) if x == x]
        n1y = min(53, len(closes5))
        prices = [rnd(x, 2) for x in closes5[-n1y:]]
        price_dates = dates5[-n1y:]
        ret12 = (price / closes5[-n1y] - 1) * 100
        hi52 = max(closes5[-n1y:] + [price])
        dd = (price / hi52 - 1) * 100
        year = datetime.now(timezone.utc).year
        ytd_base = next((c for d, c in zip(dates5, closes5) if d >= f"{year}-01-01"), None)
        if ytd_base:
            ytd = (price / ytd_base - 1) * 100
        avg5y_px = sum(closes5) / len(closes5)

    wk = closes5
    above_ma200 = mom12_1 = ma200_dist = None
    if len(wk) >= 40:
        ma200 = sum(wk[-40:]) / 40            # 주봉 40주 ≈ 200거래일
        above_ma200 = price > ma200
        ma200_dist = (price / ma200 - 1) * 100
    if len(wk) >= 53:
        # 12-1 모멘텀: 최근 1개월(4주) 제외한 12개월 수익률
        mom12_1 = (wk[-5] / wk[-53] - 1) * 100

    rsi = vol_ch = None
    if len(hd_closes) > 20:
        rsi = compute_rsi(hd_closes)
        # 종가가 유효한 봉만 사용 — 미확정 당일 봉의 부분 거래량이 섞이면
        # 최근 20일 평균이 과소평가돼 거래량 급증을 놓친다
        vols = [float(v) for c, v in zip(hd["Close"], hd["Volume"]) if c == c and v == v]
        if len(vols) >= 40:
            recent = vols[-20:]
            prior = vols[-80:-20] if len(vols) >= 80 else vols[:-20]
            if prior and sum(prior) > 0:
                vol_ch = (sum(recent) / len(recent)) / (sum(prior) / len(prior)) * 100 - 100

    # ---- 밸류에이션·퀄리티 (info)
    mcap = info.get("marketCap")
    pit_rows = pit.get(ticker) or []
    fwd_per = info.get("forwardPE")
    fwd_per_negative = fwd_per is not None and fwd_per <= 0
    if fwd_per_negative:
        fwd_per = None  # 적자(예상 EPS 음수) → 결측 처리
    # 밸류 점수용 PER 괴리는 SEC 원본 실측(주가 x 주식수 / TTM 순이익)으로 계산한다.
    # FWD PER 프록시로 만든 괴리는 예상 EPS가 약분돼 "주가 / 3년 평균 주가"와
    # 같아져 버려 밸류에이션을 재지 못한다.
    splits = splits_of(h5)
    # 보고서 주식수가 지금 시가총액을 재현하는지 먼저 확인한다. 주식 클래스가 여럿인
    # 종목(BRK-B)은 보고서 주식수로 시총이 맞지 않아 배수를 산출할 수 없다.
    # 야후의 이익·매출과 배수끼리 비교하지 않는 이유는 종목에 따라 야후 쪽이 크게
    # 어긋나기 때문이다 (리노공업은 야후 매출이 공시 실적의 1/3 수준).
    last_sh = next((adj_shares(r, splits) for r in reversed(pit_rows) if r.get("sh")), None)
    shares_ok = not (mcap and last_sh) or abs(price * last_sh / mcap - 1) <= 0.3
    if not mcap and last_sh:            # 야후에 시총이 없으면(한국전력·엘앤에프) 보고서 주식수로 계산
        mcap = price * last_sh
    if shares_ok:
        trail_per_avg, trail_per = sec_multiple(pit_rows, dates5, closes5,
                                                "niTtm", weeks=157, splits=splits,
                                                current_price=price if quote else None)
        avg_psr, psr_now = sec_multiple(pit_rows, dates5, closes5,
                                        "revTtm", splits=splits,
                                        current_price=price if quote else None)
    else:
        trail_per_avg = trail_per = avg_psr = psr_now = None
    gap = ((trail_per / trail_per_avg - 1) * 100) if (trail_per and trail_per_avg) else None

    # 현재 PSR도 평균과 같은 기준(공시 원본)으로 맞춘다. 실측이 안 되면 야후 값.
    # 현재값만 실측이 안 되면(배수 상한 초과) 평균도 근사값으로 내려 기준을 맞춘다.
    if psr_now is None:
        avg_psr = None
    psr = psr_now if psr_now is not None else info.get("priceToSalesTrailing12Months")
    psr_src = "sec" if avg_psr is not None else "proxy"
    if avg_psr is None:
        avg_psr = (psr * avg5y_px / price) if (psr and avg5y_px) else None
    total_rev = info.get("totalRevenue")
    fcf = info.get("freeCashflow")
    short_ratio = info.get("shortRatio")

    pct100 = lambda v: None if v is None else v * 100
    to_b = lambda vals: [rnd(v / B, 2) if v is not None else None for v in vals]
    de = info.get("debtToEquity")
    d = {
        "ret12": rnd(ret12, 1), "dd": rnd(dd, 1), "rsi": rnd(rsi, 1),
        "shortR": rnd(short_ratio, 2), "volCh": rnd(vol_ch, 1),
        "fwdPer": rnd(fwd_per, 1),
        "trailPer": rnd(trail_per, 1), "avgTrailPer": rnd(trail_per_avg, 1),
        "psr": rnd(psr, 2), "avgPsr": rnd(avg_psr, 2), "psrSrc": psr_src,
        "evEbitda": rnd(info.get("enterpriseToEbitda"), 2),
        "peg": rnd(info.get("trailingPegRatio") or info.get("pegRatio"), 2),
        "fcfY": rnd(pct100(fcf / mcap) if (fcf and mcap) else None, 2),
        "roa": rnd(pct100(info.get("returnOnAssets")), 1),
        "roe": rnd(pct100(info.get("returnOnEquity")), 1),
        "gross": rnd(pct100(info.get("grossMargins")), 1),
        "op": rnd(pct100(info.get("operatingMargins")), 1),
        "profit": rnd(pct100(info.get("profitMargins")), 1),
        "fcfM": rnd(pct100(fcf / total_rev) if (fcf and total_rev) else None, 1),
        "curR": rnd(info.get("currentRatio"), 2),
        "quickR": rnd(info.get("quickRatio"), 2),
        "ltDE": rnd(de / 100 if de else None, 2),  # yfinance debtToEquity = 총부채/자기자본
        "prices": prices, "priceDates": price_dates,
        "mom12_1": rnd(mom12_1, 1), "ma200Dist": rnd(ma200_dist, 1),
    }
    # FWD PSR = 시총 / 당해연도 예상 매출 (아래 컨센서스에서 채움)
    d["fwdPsr"] = None

    # ---- 분기·연간 실적
    B = 1e9
    qi = retry(lambda: tk.quarterly_income_stmt)
    d["qLabels"], d["qRev"], d["qOp"] = [], [], []
    if qi is not None and not getattr(qi, "empty", True):
        cols = sorted(qi.columns)[-8:]
        rev = pick_row(qi, ["Total Revenue", "Operating Revenue"])
        op = pick_row(qi, ["Operating Income", "Total Operating Income As Reported", "EBIT"])
        if rev is not None:
            d["qLabels"] = [f"{c.year % 100}Q{(c.month - 1) // 3 + 1}" for c in cols]
            d["qRev"] = to_b(series_vals(rev, cols))
            d["qOp"] = to_b(series_vals(op, cols)) if op is not None else [None] * len(cols)

    yi = retry(lambda: tk.income_stmt)
    cf = retry(lambda: tk.cashflow)
    d["yrs"], d["yRev"], d["yOcf"], d["yCapex"] = [], [], [], []
    rev_hist = []
    if yi is not None and not getattr(yi, "empty", True):
        cols = sorted(yi.columns)[-4:]
        rev = pick_row(yi, ["Total Revenue", "Operating Revenue"])
        ocf = pick_row(cf, ["Operating Cash Flow"]) if cf is not None else None
        capex = pick_row(cf, ["Capital Expenditure"]) if cf is not None else None
        if rev is not None:
            d["yrs"] = [f"FY{c.year % 100}" for c in cols]
            rev_hist = series_vals(rev, cols)
            d["yRev"] = to_b(rev_hist)
            for key, row in (("yOcf", ocf), ("yCapex", capex)):
                d[key] = to_b(series_vals(row, cols)) if row is not None else [None] * len(cols)

    # 매출 성장률: [최근-2 YoY, 최근 YoY, 3Y CAGR]
    d["revG"] = [None, None, None]
    vals = [v for v in rev_hist if v]
    if len(vals) >= 2:
        d["revG"][1] = rnd((vals[-1] / vals[-2] - 1) * 100, 1)
    if len(vals) >= 3:
        d["revG"][0] = rnd((vals[-2] / vals[-3] - 1) * 100, 1)
    if len(vals) >= 4 and vals[-4] > 0:
        d["revG"][2] = rnd(((vals[-1] / vals[-4]) ** (1 / 3) - 1) * 100, 1)

    # ---- 컨센서스 (당해·차기 연도)
    d["est"] = []
    rev_est = retry(lambda: tk.revenue_estimate)
    eps_est = retry(lambda: tk.earnings_estimate)
    cur_year = datetime.now(timezone.utc).year
    try:
        if rev_est is not None and not rev_est.empty:
            for i, period in enumerate(["0y", "+1y"]):
                if period not in rev_est.index:
                    continue
                r = rev_est.loc[period]
                e = eps_est.loc[period] if (eps_est is not None and period in eps_est.index) else None
                rev_avg = r.get("avg")
                if rev_avg is None or (isinstance(rev_avg, float) and math.isnan(rev_avg)):
                    continue
                d["est"].append({
                    "y": f"FY{(cur_year + i) % 100}E",
                    "rev": rnd(rev_avg / B, 1),
                    "g": rnd(r.get("growth") * 100, 1) if r.get("growth") is not None else None,
                    "eps": rnd(e.get("avg"), 2) if e is not None else None,
                    "epsG": (rnd(e.get("growth") * 100, 1)
                             if (e is not None and e.get("growth") is not None) else None),
                })
            if d["est"] and mcap:
                fwd_rev = d["est"][0]["rev"]
                if fwd_rev:
                    d["fwdPsr"] = rnd(mcap / (fwd_rev * B), 2)
    except Exception:
        pass

    # 예상 실적 연도를 연간 실적 차트에 연결
    if d["est"] and d["yrs"]:
        d["yrs"].append(d["est"][0]["y"])
        d["yRev"].append(d["est"][0]["rev"])
        d["yOcf"].append(None)
        d["yCapex"].append(None)

    # ---- 실적 이벤트: 다음 발표일(D-day 표시용), 최근 분기 어닝 서프라이즈
    earnings_date = earnings_in = surprise = None
    cal = retry(lambda: tk.calendar, default={}) or {}
    try:
        dates = [x.date() if isinstance(x, datetime) else x
                 for x in (cal.get("Earnings Date") or [])]
        today = datetime.now(timezone.utc).date()
        future = sorted(x for x in dates if x >= today)
        if future:
            earnings_date = future[0].isoformat()
            earnings_in = (future[0] - today).days
    except Exception:
        pass
    eh = retry(lambda: tk.earnings_history)
    try:
        if eh is not None and not eh.empty:
            for _, row in eh.iloc[::-1].iterrows():
                act, est = row.get("epsActual"), row.get("epsEstimate")
                if act is not None and est and not math.isnan(act) and not math.isnan(est):
                    surprise = (act - est) / abs(est) * 100
                    break
    except Exception:
        pass

    d.update({"gap": rnd(gap, 1), "surprise": rnd(surprise, 1),
              "earningsDate": earnings_date})

    gscore = growth_score(d)[0]
    vscore = valuation_score(d)[0]
    fscore = finance_score(d)[0]

    if d["gap"] is not None:
        cmt = (f"{name}의 PER(최근 4분기)은 3년 평균 대비 {abs(d['gap']):.1f}% "
               f"{'낮은' if d['gap'] < 0 else '높은'} 수준입니다.")
    elif fwd_per_negative:
        cmt = f"{name}은(는) 예상 EPS가 음수여서 FWD PER을 산출할 수 없습니다."
    elif d["fwdPer"] is None:
        cmt = f"{name}은(는) FWD PER 정보가 제공되지 않습니다."
    else:
        cmt = f"{name}의 FWD PER은 {d['fwdPer']}배입니다."

    return {
        "ticker": ticker, "name": name, "theme": theme,
        "earnings_in": earnings_in, "above_ma200": above_ma200,
        "grow_score": gscore, "val_score": vscore, "fin_score": fscore,
        "total_score": gscore + vscore + fscore,
        "mom_score": (rnd(0.5 * mom12_1 + 0.5 * ma200_dist, 1)
                      if (mom12_1 is not None and ma200_dist is not None) else None),
        "price": rnd(price, 2),
        "_daily_splits": splits_of(hd),
        "quote": quote or {"source": "Yahoo Finance", "fetched_at":
                            datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")},
        "quote_status": "ok",
        "market_cap_b": rnd(mcap / B, 1) if mcap else None,
        "ytd": rnd(ytd, 1),
        "detail": {**d, "cmt": cmt},
    }


# ---------------------------------------------------------------- main
def main():
    global OUT_PATH, HIST_PATH, PIT_PATH
    mkt = sys.argv[1] if len(sys.argv) > 1 else "us"
    if mkt not in MARKETS:
        raise SystemExit(f"알 수 없는 시장: {mkt} (us | kr)")
    cfg = MARKETS[mkt]
    watchlist = cfg["watchlist"]
    OUT_PATH = os.path.join(_ROOT, cfg["out"])
    HIST_PATH = os.path.join(_ROOT, cfg["hist"])
    PIT_PATH = os.path.join(_ROOT, "data", cfg["pit"])
    print(f"시장: {mkt.upper()} · {len(watchlist)}종목 → {cfg['out']}")

    # 한국은 나무 시세 우선. 실패하면 이전 종목 전체를 보존해 가격/지표가 섞이지 않게 한다.
    use_namuh = mkt == "kr" and bool(os.environ.get("NAMUH_APP_KEY") or
                                   os.environ.get("NAMUH_APP_SECRET"))
    try:
        with open(OUT_PATH, encoding="utf-8") as f:
            old = json.load(f)
    except (OSError, ValueError):
        old = {}
    previous = {s["ticker"]: s for s in old.get("stocks", [])}
    previous_at = old.get("updated_at")
    namuh, namuh_error = None, None
    if use_namuh:
        try:
            namuh = NamuhClient.from_env()
            namuh._token()
        except NamuhError as e:
            namuh_error = str(e)
            print(f"나무 연결 실패: {namuh_error}")

    session = make_session()
    print("시장지표 수집…")
    market = fetch_market(session, cfg)
    market["market"] = mkt
    market["currency"] = cfg["currency"]
    market["live_quote"] = cfg["live_quote"]
    print(f"  추세기준 {cfg['trend']} 52주 {market['spy_dd_52w']}% · "
          f"200일선 {'위' if market['spy_ma200_above'] else '아래'}")

    hist = load_history()
    pit = load_pit()
    print(f"원본 재무(point-in-time): {len(pit)}종목 ({cfg['pit']})")
    stocks, failed = [], []
    split_events = {}
    for i, (ticker, name, theme) in enumerate(watchlist):
        try:
            quote = None
            if use_namuh:
                if namuh_error:
                    raise NamuhError(namuh_error)
                quote = namuh.quote(ticker, is_etf=theme == "지수 ETF")
            s = fetch_stock(session, ticker, name, theme, pit, quote=quote)
            split_events[ticker] = s.pop("_daily_splits", [])
            stocks.append(s)
            print(f"  [{i+1:2d}/{len(watchlist)}] {ticker:9s} {s['price']:>11,.2f}  "
                  f"3축 {s['grow_score']:+d}/{s['val_score']:+d}/{s['fin_score']:+d}")
        except Exception as e:
            failed.append(ticker)
            print(f"  [{i+1:2d}/{len(watchlist)}] {ticker:9s} 실패: {e}")
            traceback.print_exc(limit=1)
            if use_namuh and ticker in previous:
                saved = previous[ticker]
                saved.setdefault("quote", {"source": "Yahoo Finance", "fetched_at": previous_at})
                saved["quote_status"] = "stale"
                stocks.append(saved)
        time.sleep(0.5)

    if len(stocks) < len(watchlist) * 0.6:
        print(f"오류: 성공 종목이 {len(stocks)}개뿐이라 {cfg['out']}을 갱신하지 않습니다.")
        sys.exit(1)

    # 시장 폭은 지수의 20% 반전 판정과 별도로 표시한다.
    ma_flags = [x["above_ma200"] for x in stocks if x["above_ma200"] is not None
                and x["theme"] != "지수 ETF"]
    breadth = round(sum(ma_flags) / len(ma_flags) * 100) if ma_flags else None
    market["breadth_pct"] = breadth
    market.setdefault("regime", "판단 불가")
    market["panic"] = bool(market.get("vix") and market["vix"] >= 30)

    if failed and mkt == "us":
        raise NamuhError("미국 종목 일부 누락으로 전략 C 갱신 보류")
    if failed and use_namuh:
        # 일부 종목만 새 기준으로 계산되면 순위 비교가 불가능하다.
        for stock in stocks:
            prior = previous.get(stock["ticker"], {})
            stock["mom_score"] = prior.get("mom_score")
            stock["momentum_c"] = prior.get("momentum_c")
        if old.get("market", {}).get("strategy_c"):
            market["strategy_c"] = old["market"]["strategy_c"]
    else:
        market["strategy_c"] = apply_strategy(stocks, old, client=namuh, market=mkt)
    signal_date = market.get("strategy_c", {}).get("as_of")
    print(f"{mkt} 전략 C 기준일", signal_date)

    # 모멘텀 횡단면 순위 (1위가 가장 강함) — 지수 ETF는 제외
    ranked = sorted([x for x in stocks if x.get("mom_score") is not None
                     and x["theme"] != "지수 ETF"],
                    key=lambda x: (-x["mom_score"], x["ticker"] if signal_date else ""))
    total = len(ranked)
    for i, x in enumerate(ranked):
        r = i + 1
        x["mom_rank"] = r
        if signal_date:
            x["mom_score"] = round(x["mom_score"], 6)
        x["mom_total"] = total
        # 백테스트 검증 구간: 상위 5종목 보유 · 월 1회 교체
        x["mom_band"] = "상위 5" if r <= 5 else ("6~15위" if r <= 15 else "16위↓")

    top5 = ranked[:5]
    if top5:
        theme_cnt = Counter(x["theme"] for x in top5)
        top_theme, top_n = theme_cnt.most_common(1)[0]
        market["top5_theme"] = top_theme
        market["top5_theme_count"] = top_n

    now = datetime.now(timezone.utc)
    payload = {
        "updated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "updated_at_kst": (now + timedelta(hours=9)).strftime("%Y-%m-%d %H:%M"),
        "source": ("NAMUH PLUG + NAVER Finance + yfinance + DART" if use_namuh else
                   "NAMUH PLUG + yfinance + CNN Fear & Greed" if cfg["fear_greed"] else "yfinance"),
        "market": market,
        "stocks": stocks,
        "failed_tickers": failed,
    }
    if use_namuh:
        fresh = [s for s in stocks if s.get("quote_status") == "ok"]
        payload["namuh"] = {
            "status": "ok" if not failed else "partial" if fresh else "failed",
            "fresh_count": len(fresh), "expected_count": len(watchlist),
            "failed_tickers": failed, "market": "KRX",
            "fetched_at": min((s["quote"]["fetched_at"] for s in fresh), default=None),
            "attempted_at": payload["updated_at"],
        }
    # 약 한 달 전 순위와 비교 (없으면 가장 오래된 기록)
    past_key = None
    today_key = now.strftime("%Y-%m-%d")
    has_rank = [d for d, v in hist.items() if d != today_key
                and (not signal_date or isinstance(v.get(cfg["bench"]), dict)
                     and v[cfg["bench"]].get("strategy_c_date"))
                and any(isinstance(r, dict) and r.get("rank") for r in v.values())]
    if has_rank:
        target = (now - timedelta(days=30)).strftime("%Y-%m-%d")
        older = sorted(d for d in has_rank if d <= target)
        past_key = older[-1] if older else min(has_rank)
    if past_key:
        payload["compare_date"] = past_key
        for s in stocks:
            rec = hist[past_key].get(s["ticker"])
            prev = rec.get("rank") if isinstance(rec, dict) else None
            s["prev_rank"] = prev

    if not (use_namuh and failed):
        hist = save_history(hist, stocks, split_events, signal_date)
    else:
        print("나무/분석 일부 실패: 이전 종목을 유지하고 오늘 성과 기록은 추가하지 않습니다.")
    print(f"지표 히스토리: {len(hist)}일 누적 ({os.path.basename(HIST_PATH)})")
    track = track_vs_bench(hist, cfg["bench"])
    if track:
        if mkt == 'us':
            track['qld'] = fetch_qld_track(session, track['start'], max(hist))
            if track['qld'] is None:
                print('QLD 비교 자료 미확인 — 화면에 미확인으로 표시')
        market["track"] = track
        print(f"추적 {track['days']}일: 전략 {track['strategy_pct']:+.2f}% / "
              f"{track['bench']} {track['bench_pct']:+.2f}%")
    with open(OUT_PATH, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
    size = os.path.getsize(OUT_PATH)
    print(f"저장 완료: {OUT_PATH} ({size/1024:.0f} KB, 종목 {len(stocks)}개, 실패 {failed})")


if __name__ == "__main__":
    main()
