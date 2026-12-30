import requests, re
import yfinance as yf
from fetch_data import make_session
for url in [
 'https://fchart.stock.naver.com/sise.nhn?symbol=KPI200&timeframe=day&count=10000&requestType=0',
 'https://fchart.stock.naver.com/sise.nhn?symbol=KOSPI200&timeframe=day&count=10000&requestType=0',
 'https://api.stock.naver.com/chart/domestic/index/KPI200/day?startDateTime=19900101&endDateTime=20261230',
 'https://api.stock.naver.com/index/KPI200/chart/day?startDateTime=19900101&endDateTime=20261230',
 'https://api.finance.naver.com/siseJson.naver?symbol=KPI200&requestType=1&startTime=19900101&endTime=20261230&timeframe=day']:
    try:
        r=requests.get(url,timeout=15)
        items=re.findall(r'<item data="([^"]+)"',r.text)
        print('INDEX',url[:64],r.status_code,len(items),items[:1],items[-2:])
        print('DAYS',r.text.strip().replace('\n','')[:98],r.text.strip().replace('\n','')[-81:])
    except Exception as e:
        print('FAIL',type(e).__name__)
for symbol in ['^KS200','KOSPI200.KS']:
    try:
        h=yf.Ticker(symbol,session=make_session()).history(period='5y',interval='1d')
        print('INDEX',symbol,len(h),h.index[0],h.index[-1])
    except Exception as e:
        print('INDEX',symbol,type(e).__name__)
