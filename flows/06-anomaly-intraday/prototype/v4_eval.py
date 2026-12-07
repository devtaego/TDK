"""v3(β=1, 봉분산 합 g) vs v4a(β, 봉분산 합 g) vs v4b(β, 직접 측정 g) 비교 + v4b 채택값 산출

- 공통 표본: 세 버전 모두 판정 가능한 (종목, 날짜)만
- 공통 예산: 선택 구간 β 기준 종가 규칙 알림률. 비교는 |z|≥3 (v3와 같은 조건), 채택값은 흐름 5 운영값 k_on
- 공통 잣대: 다음날 β 기준 종가 |z|, 지수 급변일(평가 구간 일별 |r_지수| 상위 5%) 알림 비중
- 구간: 버전마다 봉별 k 곡선을 연속 6구간으로 최적 분할. k는 규모군별 보정

사용: AIR_DATA_ROOT 설정, z2/ (build_z.py), z4/ (build_z_v4.py) 가 있는 폴더에서  python v4_eval.py
"""
import glob, json, os
import numpy as np, pandas as pd
R = os.environ['AIR_DATA_ROOT']
SLOTS = [f'{h:02d}:{m:02d}' for h in range(9,16) for m in range(0,60,5) if f'{h:02d}:{m:02d}' <= '15:15'] + ['15:30']
SPLIT = pd.Timestamp('2026-09-14'); GROUPS = ['대형주','중형주','소형주']; K_OFF = 1.5
FLOW5_KON = json.load(open(os.path.join(os.path.dirname(__file__), '../../05-anomaly-daily/config.json'), encoding='utf-8'))['params']['k_on']

v3 = pd.concat([pd.read_parquet(f) for f in glob.glob('z2/*.parquet')], ignore_index=True)
v4 = pd.concat([pd.read_parquet(f) for f in glob.glob('z4/*.parquet')], ignore_index=True)
key = ['code','day']
V = {'v3': v3[key+SLOTS].copy(),
     'v4a': v4[key+['a_'+s for s in SLOTS]].rename(columns={'a_'+s:s for s in SLOTS}),
     'v4b': v4[key+['z_'+s for s in SLOTS]].rename(columns={'z_'+s:s for s in SLOTS})}
common = v4[key].merge(v3[key], on=key)
for k in V:
    V[k] = common.merge(V[k], on=key).dropna(subset=SLOTS, how='any')
common = V['v3'][key].merge(V['v4a'][key], on=key).merge(V['v4b'][key], on=key)
L = pd.read_csv(f'{R}/stock_list_full_kiwoom.csv', dtype=str, encoding='utf-8-sig')[['code','upSizeName']]
meta = v4[key+['z_close_cc']].merge(L, on='code', how='left').sort_values(key)
meta['z_next'] = meta.groupby('code').z_close_cc.shift(-1)
meta['grp'] = meta.upSizeName.where(meta.upSizeName.isin(GROUPS), '미분류')
idx = {}
for k in ('001','101'):
    i = pd.read_parquet(f'{R}/index_daily/{k}.parquet'); i['date'] = pd.to_datetime(i['date'])
    r = np.log(i.drop_duplicates('date').set_index('date').close.astype(float)).diff()
    idx[k] = r.abs() > r[(r.index >= SPLIT)].abs().quantile(.95)
kosdaq = {'247540','196170','028300','263750'}
meta['big'] = [bool(idx['101' if c in kosdaq else '001'].get(d, False)) for c, d in zip(meta.code, meta.day)]
for k in V:
    V[k] = common.merge(V[k], on=key).merge(meta[key+['z_close_cc','z_next','grp','big']], on=key)
print('공통 표본', len(common), '종목·일,', common.code.nunique(), '종목')

def budget(df, k): return float(((df.z_close_cc >= k).mean() + (df.z_close_cc <= -k).mean())/2)
def calibrate(df, buckets, b):
    ks = {}; M = {s:{n:(s*df[c]).max(axis=1).values for n,c in buckets.items()} for s in (1,-1)}
    fired = {1: np.zeros(len(df),bool), -1: np.zeros(len(df),bool)}
    for n, c in buckets.items():
        pool = np.concatenate([np.where(fired[s], -np.inf, M[s][n]) for s in (1,-1)])
        ks[n] = float(np.quantile(pool, 1 - b*len(c)/len(SLOTS)))
        for s in (1,-1): fired[s] |= M[s][n] >= ks[n]
    return ks
def simulate(df, buckets, ks):
    out = []
    for s in (1,-1):
        fired = np.zeros(len(df), bool)
        for n, c in buckets.items():
            new = ((s*df[c]).max(axis=1).values >= ks[n]) & ~fired
            j = np.where(new)[0]
            out.append(pd.DataFrame({'bucket':n,'keep':s*df['15:30'].values[j],'nxt':df.z_next.values[j],'big':df.big.values[j],'grp':df.grp.values[j]}))
            fired |= new
    return pd.concat(out)
def segments(df, b, K=6):
    per = calibrate(df, {s:[s] for s in SLOTS}, b); y = np.log([per[s] for s in SLOTS]); n = len(y)
    C = np.array([[((y[i:j]-y[i:j].mean())**2).sum() if j>i else 0 for j in range(n+1)] for i in range(n+1)])
    D = np.full((K+1,n+1), np.inf); B = np.zeros((K+1,n+1), int); D[0,0] = 0
    for k in range(1,K+1):
        for j in range(1,n+1):
            for i in range(k-1,j):
                if D[k-1,i]+C[i,j] < D[k,j]: D[k,j] = D[k-1,i]+C[i,j]; B[k,j] = i
    cuts=[]; j=n
    for k in range(K,0,-1): i=B[k,j]; cuts.append((i,j)); j=i
    return {f'{SLOTS[i]}-{SLOTS[j-1]}': SLOTS[i:j] for i,j in cuts[::-1]}, per
def evaluate(name, df, kclose):
    sel, ev = df[df.day < SPLIT], df[df.day >= SPLIT]; b = budget(sel, kclose)
    bk, per = segments(sel, b)
    kg = {g: calibrate(sel[sel.grp==g], bk, b) for g in GROUPS}; kall = calibrate(sel, bk, b); kg['미분류'] = kall
    A = pd.concat([simulate(ev[ev.grp==g], bk, kg[g]) for g in ev.grp.unique()])
    base = ev.z_next.abs().mean()
    tgt = b*np.array([len(c) for c in bk.values()])/len(SLOTS)
    real = np.array([(A.bucket==n).sum() for n in bk])/len(ev)/2
    return dict(버전=name, 종가k=kclose, 예산pct=round(b*100,2), 알림=len(A), 종목월=round(len(A)/len(ev)*20.5,2),
                종가유지=round((A.keep>=K_OFF).mean(),2), 다음날상승비=round(A.nxt.abs().mean()/base,2),
                급변일비중=f'{A.big.mean():.1%}', 구간별_실현대목표=f'{(real/tgt).min():.2f}~{(real/tgt).max():.2f}'), bk, kg, per, A

rows = {}
for nm in ['v3','v4a','v4b']:
    r, bk, kg, per, A = evaluate(nm, V[nm], 3.0); rows[nm] = r
    if nm == 'v4b': bk3, kg3, per3 = bk, kg, per
print(pd.DataFrame(rows.values()).to_string(index=False))
r, bk, kg, per, A = evaluate('v4b 채택', V['v4b'], FLOW5_KON)
print(pd.DataFrame([r]).to_string(index=False))
print('\n## v4b 채택 구간 × 규모군 k (종가 k_on=%s 예산)' % FLOW5_KON)
print(pd.DataFrame(kg).T[list(bk)].round(2).to_string())
print('\n## 시간대별 (평가 구간)')
print(A.groupby('bucket').agg(알림=('keep','size'), 종가유지=('keep', lambda x:(x>=K_OFF).mean()),
      다음날상승비=('nxt', lambda x: x.abs().mean()/V['v4b'][V['v4b'].day>=SPLIT].z_next.abs().mean()),
      급변일비중=('big','mean')).reindex(list(bk)).round(2).to_string())
print('\n봉별 k (v4b, 채택 예산):', ' '.join(f'{s}:{per[s]:.1f}' for s in SLOTS[::6]+['15:30']))
pd.DataFrame(rows.values()).to_csv('compare_v3_v4.csv', index=False, encoding='utf-8-sig')
pd.DataFrame({'slot':SLOTS,'k_per_bar':[per[s] for s in SLOTS]}).to_csv('per_bar_v4.csv', index=False)
json.dump({'version':'v4b', 'market_model':'beta (shared/market-data/13_build_beta.py)', 'g':'direct MAD of cumulative eps, 120d',
           'close_basis':'KRX 정규장 15:30 종가', 'budget_close_k_on':FLOW5_KON, 'budget_per_direction':budget(V['v4b'][V['v4b'].day<SPLIT],FLOW5_KON),
           'buckets':{n:[c[0],c[-1]] for n,c in bk.items()},
           'k_by_size_group':{g:{n:round(v,3) for n,v in kg[g].items()} for g in GROUPS},
           'k_all':{n:round(v,3) for n,v in kg['미분류'].items()}, 'fallback':'미분류 종목은 k_all'},
          open('thresholds_v4.json','w'), ensure_ascii=False, indent=1)
