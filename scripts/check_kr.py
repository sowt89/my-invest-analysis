from datetime import date
import requests
import pandas as pd
from ndx_regime import classify,evaluate
from fetch_data import swing_regime
r=requests.get('https://api.stock.naver.com/chart/domestic/index/KPI200/day',params={'startDateTime':'19900101','endDateTime':'20261230'},timeout=20)
r.raise_for_status()
price=pd.Series({row['localDate']:float(row['closePrice']) for row in r.json()}).sort_index()
price.index=pd.to_datetime(price.index)
print('DAYS',len(price),price.index[0],price.index[-1],price.iloc[-1])
print('INDEX',swing_regime(price.tolist(),price.index.strftime('%Y-%m-%d')))
states=classify(price)
for start in ['2007','2010']:
    row=evaluate(price,states,start,'2026-12-30')[1]
    print('COVERAGE',start,row['weeks'],row['switches'],row['bull_loss'],row['bear_loss'],row['bull_n'],row['bear_n'])
