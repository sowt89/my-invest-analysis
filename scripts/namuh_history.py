"""나무 미국 정규장 일봉 제공 범위 및 분할 반영 여부 확인."""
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
            prior = client.us_daily(ticker, min(prices) - timedelta(days=1), 1000)
            print('QQQ page 2', len(prior), min(prior, default=None), max(prior, default=None))
        if ticker == 'SNDK':
            before, after = prices.get(date(2026, 11, 19)), prices.get(date(2026, 11, 20))
            if before and after:
                print('SNDK 분할 전후 종가 비율', round(after / before, 4))


if __name__ == '__main__':
    yesterday = datetime.now(ZoneInfo('America/New_York')).date() - timedelta(days=1)
    probe(NamuhClient.from_env(), yesterday)
