"""지금 k(예산) vs local fdr k 를 같은 방식(구간 안 첫 돌파, 하루 종목·방향당 1회)으로 평가 구간에 적용."""
import os, sys, numpy as np, pandas as pd
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); from load import *
H = os.path.dirname(os.path.abspath(__file__))
D = load(); sel, ev = D[D.day < SPLIT], D[D.day >= SPLIT]
L = pd.read_csv(H + '/lfdr_result.csv', encoding='utf-8-sig'); L = L[L.기간 == '선택']
idx = {}
for k in ('001',):
    i = pd.read_parquet(R + f'/index_daily/{k}.parquet'); i['date'] = pd.to_datetime(i['date'])
    r = np.log(i.drop_duplicates('date').set_index('date').close.astype(float)).diff()
    big = r.abs() > r[r.index >= SPLIT].abs().quantile(.95)
def kset(kind):
    out = {}
    for g in GROUPS:
        if kind == 'budget': out[g] = TH['k_by_size_group'][g]
        else:
            col = {'fdr20': ('상_k20','하_k20'), 'fdr10': ('상_k10','하_k10')}[kind]
            x = L[L.규모 == g].set_index('구간')
            out[g] = {n: {1: float(x.loc[n, col[0]]), -1: float(x.loc[n, col[1]])} for n in BK}
    return out
def simulate(df, ks):
    res = []
    for g in GROUPS:
        d = df[df.grp == g]
        for s in (1, -1):
            fired = np.zeros(len(d), bool)
            for n, sl in BK.items():
                k = ks[g][n]; k = k[s] if isinstance(k, dict) else k
                hit = ((s * d[sl]) >= k).any(axis=1).to_numpy() & ~fired
                res.append(pd.DataFrame({'day': d.day.to_numpy()[hit], 'bucket': n, 'grp': g,
                                         'keep': (s * d['15:30']).to_numpy()[hit], 'nxt': d.z_next.to_numpy()[hit]}))
                fired |= hit
    return pd.concat(res)
rows = []
for kind in ('budget', 'fdr20', 'fdr10'):
    ks = kset(kind)
    for per, df in (('선택', sel), ('평가', ev)):
        A = simulate(df, ks)
        rows.append(dict(기준=kind, 기간=per, 알림=len(A), 종목월=round(len(A) / len(df) * 21, 2),
                         보유10종목_하루=round(len(A) / len(df) * 10, 2),
                         종가유지=round((A.keep >= 1.5).mean(), 3), 다음날상승비=round(A.nxt.abs().mean() / df.z_next.abs().mean(), 3),
                         급변일비중=round(A.day.map(big).fillna(False).mean(), 3),
                         초반2구간비중=round(A.bucket.isin(list(BK)[:2]).mean(), 3)))
pd.set_option('display.width', 250); print(pd.DataFrame(rows).to_string(index=False))
