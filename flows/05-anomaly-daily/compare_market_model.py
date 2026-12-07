"""시장조정(β=1) vs 시장모형(β 추정) 비교 — 코스피 보통주 전체 (2026-12-07)

파일럿 10종목은 대형주 위주라 차이가 작게 나온다. β=1의 문제는 β가 낮은 소형주에서 크다.
같은 k에서 두 모형을 돌려 알림 수, 지수 급변일(평가 구간 |r_m| 상위 5%) 알림 비중,
다음날 |ε| 상승비(두 모형의 ε 각각을 잣대로)를 비교한다. 결과 → results/market_model_comparison.csv

사용: AIR_DATA_ROOT 설정 후  python compare_market_model.py   (약 1분)
"""
import json, numpy as np, pandas as pd, os, sys, time
from pathlib import Path
sys.path.insert(0, os.getcwd())
import run_validation as rv
from air_anomaly.detect import detect_alerts
base=Path('.').resolve(); cfg=json.load(open('config.json',encoding='utf-8'))
R=os.environ['AIR_DATA_ROOT']
L=pd.read_csv(f'{R}/stock_list_full_kiwoom.csv',dtype=str,encoding='utf-8-sig')
F=pd.read_csv(f'{R}/stock_universe_flags.csv',dtype=str,encoding='utf-8-sig')
ok=F[(F.market_code=='0')&(F.etf_etn=='False')&(F.spac=='False')&(F.excluded_default=='False')&(F.fund_other=='False')&F.code.str.endswith('0')]
ok=ok.merge(L[['code','upSizeName']],on='code',how='left')
cfg['stocks']=[{'code':c,'name':c,'index':'001'} for c in ok.code]
grp=dict(zip(ok.code,ok.upSizeName.fillna('기타')))
# load_universe는 종목마다 clean 전체를 거르므로, 미리 잘라 둔 clean으로 바꿔 끼운다
clean=pd.read_parquet(rv.resolve_path(cfg['clean_path'],base),columns=['code','date',rv.CLOSE_COL,rv.VOLUME_COL]+rv.FLAG_COLS,filters=[('code','in',list(ok.code))])
import tempfile
tmp=os.path.join(tempfile.gettempdir(),'clean_kospi.parquet'); clean.to_parquet(tmp); cfg['clean_path']=tmp
i=pd.read_parquet(f'{R}/index_daily/001.parquet'); i['date']=pd.to_datetime(i['date']); m=np.log(i.set_index('date').close).diff()
preps={}
for mm in ['adjusted','beta']:
    c=dict(cfg); c['market_model']=mm; t=time.time(); u,sk=rv.load_universe(c,base); preps[mm]=rv.prepare(u,c); print(mm,len(u),'종목',round(time.time()-t),'초',flush=True)
months=rv.months_between(cfg['evaluation'])
def run(mm,N,kon,koff):
    rows=[]
    for code,p in preps[mm].items():
        if code not in preps['beta'] or code not in preps['adjusted']: continue
        z=rv.zscores(p,N,cfg); up,dn=detect_alerts(z,kon,koff,0); ev=p['ev']
        mm_=m.reindex(p['dates']).to_numpy(); thr=np.nanquantile(np.abs(m[(m.index>='2024-12-06')&(m.index<='2026-12-04')]),.95)
        al=(up|dn)&ev
        nb=preps['beta'][code]['nxt']; na_=preps['adjusted'][code]['nxt']
        okb=ev&~np.isnan(nb)
        rows.append(dict(code=code,grp=grp[code],n=int((up&ev).sum()+(dn&ev).sum()),big=int(((up|dn)&ev&(np.abs(mm_)>thr)).sum()),
                         la=np.nansum(na_[al&okb]),lb=np.nansum(nb[al&okb]),na=int((al&okb).sum()),ba=np.nansum(na_[okb]),bb=np.nansum(nb[okb]),nn=int(okb.sum())))
    d=pd.DataFrame(rows); res=[]
    for g,x in [('전체',d)]+list(d.groupby('grp')):
        res.append(dict(모형='β=1' if mm=='adjusted' else 'β 추정',k=f'{kon}/{koff}',군=g,종목=len(x),알림=int(x.n.sum()),종목월=round(x.n.sum()/len(x)/months,2),
                        급변일비중=f'{x.big.sum()/max(x.n.sum(),1):.1%}',상승비_β1잣대=round((x.la.sum()/x.na.sum())/(x.ba.sum()/x.nn.sum()),3),
                        상승비_β잣대=round((x.lb.sum()/x.na.sum())/(x.bb.sum()/x.nn.sum()),3)))
    return res
out=[]
for kon,koff in [(3.0,1.5),(3.5,1.0)]:
    for mm in ['adjusted','beta']: out+=run(mm,60,kon,koff)
D=pd.DataFrame(out); D.to_csv('results/market_model_comparison.csv',index=False,encoding='utf-8-sig')
print(D.to_string(index=False))
