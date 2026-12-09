"""결과 기준 k (2): 그 구간 첫 돌파 알림의 다음날 |z| 평균이 전체 평균의 목표 배 이상인 가장 낮은 k (+ 종가 유지 조건 선택)."""
import os, sys, numpy as np, pandas as pd
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); from keepk import *
def choose2(df, nx_target, keep_target=0.0, nmin=30):
    base = df.z_next.abs().mean(); ks = {}; fb = {}
    for g in GROUPS:
        d = df[df.grp == g]; ks[g] = {}
        fired = {1: np.zeros(len(d), bool), -1: np.zeros(len(d), bool)}
        for n, sl in BK.items():
            M = {s: np.where(fired[s], -np.inf, (s * d[sl]).max(axis=1).to_numpy()) for s in (1, -1)}
            C = np.concatenate([(s * d['15:30']).to_numpy() for s in (1, -1)]); X = np.concatenate([d.z_next.abs().to_numpy()] * 2)
            best = np.nan
            for k in GRID:
                hit = np.concatenate([M[s] >= k for s in (1, -1)])
                if hit.sum() < nmin: break
                if np.nanmean(X[hit]) / base >= nx_target and (C[hit] >= 1.5).mean() >= keep_target: best = k; break
            if np.isnan(best): best = TH['k_by_size_group'][g][n]; fb[(g, n)] = True
            ks[g][n] = best
            for s in (1, -1): fired[s] |= M[s] >= best
    return ks, fb
rows = []; tabs = {}
for name, args in [('다음날2.0', (2.0,)), ('다음날2.3', (2.3,)), ('다음날2.0+유지90', (2.0, 0.9)), ('다음날1.8+유지90', (1.8, 0.9))]:
    ks, fb = choose2(sel, *args); tabs[name] = (ks, fb)
    for per, df in (('선택', sel), ('평가', ev)):
        rows.append(dict(기준=name, 기간=per, **metrics(simulate(df, ks), df), 대체칸=len(fb)))
print(pd.DataFrame(rows).to_string(index=False))
for name in tabs:
    ks, fb = tabs[name]; t = pd.DataFrame(ks).T.round(1).astype(str)
    for (g, n) in fb: t.loc[g, n] += '*'
    print(f'\n== {name} k (* = 목표 미달, 지금 값 유지)'); print(t.to_string())
