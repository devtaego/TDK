"""결과 기준 k: 그 구간에서 (앞 구간에서 안 울린) 첫 돌파 알림 중 종가까지 같은 방향 z ≥ 1.5 로 남는 비율이 목표 이상인 가장 낮은 k.
구간 순서대로 정한다 (앞 구간 k 가 정해져야 '아직 안 울린' 집합이 정해진다)."""
import os, sys, numpy as np, pandas as pd
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); from load import *
D = load(); sel, ev = D[D.day < SPLIT], D[D.day >= SPLIT]
i = pd.read_parquet(R + '/index_daily/001.parquet'); i['date'] = pd.to_datetime(i['date'])
r = np.log(i.drop_duplicates('date').set_index('date').close.astype(float)).diff(); big = r.abs() > r[r.index >= SPLIT].abs().quantile(.95)
GRID = np.round(np.arange(2.0, 20.01, 0.1), 2)
def choose(df, target, nmin=30):
    ks = {}
    for g in GROUPS:
        d = df[df.grp == g]; ks[g] = {}
        fired = {1: np.zeros(len(d), bool), -1: np.zeros(len(d), bool)}
        for n, sl in BK.items():
            M = {s: np.where(fired[s], -np.inf, (s * d[sl]).max(axis=1).to_numpy()) for s in (1, -1)}
            C = {s: (s * d['15:30']).to_numpy() for s in (1, -1)}
            best = np.nan
            for k in GRID:
                hit = np.concatenate([M[s] >= k for s in (1, -1)]); keep = np.concatenate([C[s] >= 1.5 for s in (1, -1)])
                if hit.sum() < nmin: break
                if keep[hit].mean() >= target: best = k; break
            if np.isnan(best): best = TH['k_by_size_group'][g][n]   # 목표를 못 채우면 지금 값 유지 (표시)
            ks[g][n] = best
            for s in (1, -1): fired[s] |= M[s] >= best
    return ks
def simulate(df, ks):
    res = []
    for g in GROUPS:
        d = df[df.grp == g]
        for s in (1, -1):
            fired = np.zeros(len(d), bool)
            for n, sl in BK.items():
                hit = ((s * d[sl]) >= ks[g][n]).any(axis=1).to_numpy() & ~fired
                res.append(pd.DataFrame({'day': d.day.to_numpy()[hit], 'bucket': n, 'keep': (s * d['15:30']).to_numpy()[hit], 'nxt': d.z_next.to_numpy()[hit]}))
                fired |= hit
    return pd.concat(res)
def metrics(A, df):
    return dict(종목월=round(len(A) / len(df) * 21, 2), 종가유지=round((A.keep >= 1.5).mean(), 3),
                다음날상승비=round(A.nxt.abs().mean() / df.z_next.abs().mean(), 3), 급변일=round(A.day.map(big).fillna(False).mean(), 3),
                초반2구간=round(A.bucket.isin(list(BK)[:2]).mean(), 3))
pd.set_option('display.width', 250)
rows = []; tabs = {}
for name, ks in [('예산(지금)', TH['k_by_size_group'])] + [(f'유지{int(t*100)}', choose(sel, t)) for t in (0.8, 0.85, 0.9, 0.95)]:
    tabs[name] = ks
    for per, df in (('선택', sel), ('평가', ev)):
        rows.append(dict(기준=name, 기간=per, **metrics(simulate(df, ks), df)))
print(pd.DataFrame(rows).to_string(index=False))
for name in ('유지90',):
    print(f'\n== {name} k (선택 구간으로 정함)'); print(pd.DataFrame(tabs[name]).T.round(1).to_string())
print('\n== 지금 k'); print(pd.DataFrame(TH['k_by_size_group']).T.round(2).to_string())
