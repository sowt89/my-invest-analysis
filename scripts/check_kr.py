from namuh_quotes import NamuhClient
from fetch_data import make_session,swing_regime
import yfinance as yf
import time
for symbol in ['^KS200','KOSPI200.KS']:
    try:
        h=yf.Ticker(symbol,session=make_session()).history(period='max',interval='1d')
        d=h.Close.dropna()
        print('INDEX',symbol,len(d),d.index[0],d.index[-1],d.iloc[-1],swing_regime(d.tolist(),d.index))
    except Exception as e:
        print('INDEX',symbol,type(e).__name__)
client=NamuhClient.from_env()
for code in ('069500','005930','000660','207940'):
    time.sleep(2)
    res=client._request('/krstock/quote/v1/period',dict(market_cd='KRX',iem_cd=code,edate='20261229',array_cnt='300',gubun='1',view_main_yn='Y',today_cls_code='0',fake_tick='0',maxavg='000'))
    rows=res.get('Output_1',[])
    print('COVERAGE',code,res.get('rsp_cd'),res.get('Output_0',{}).get('iem_cd'),len(rows))
    if rows:
        print('DAYS',rows[0]['bsop_date'],rows[-1]['bsop_date'],rows[0]['stck_prpr'],rows[-1]['stck_prpr'])
        print('RATIOS',[(r['bsop_date'],r.get('prtt_rate'),r.get('fcam_mod_cls_code')) for r in rows if float(r.get('prtt_rate') or 0) not in (0,100,1)][:5])
