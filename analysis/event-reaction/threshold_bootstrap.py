"""분산 배율의 날짜 묶음 부트스트랩.

threshold_variance_check.py 가 저장한 $AIR_REACTION_ROOT/threshold-check/sector_daily.csv 를 쓴다.
날짜 단위로 복원추출해 (같은 날의 섹터들은 함께 뽑힌다, 날짜 상관을 보존) 구간별 분산 배율의 95% 구간을 구한다.
기준은 노출도 0 구간. 구간이 1을 포함하지 않으면 그 구간의 분산이 기준과 다르다고 본다.
"""
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
from reaction_paths import reaction_root
OUT = reaction_root() / 'threshold-check'
EDGES = [-0.001, 0.0001, 0.05, 0.10, 0.15, 0.20, 0.30, 0.50, 1.01]
REPS = 4000
SEED = 20261207

df = pd.read_csv(OUT / 'sector_daily.csv', parse_dates=['date'])
df = df[df.share.notna()].copy()
df['bin_id'] = pd.cut(df.share, EDGES, labels=False)
labels = [str(i) for i in pd.IntervalIndex.from_breaks(EDGES)]
B = len(EDGES) - 1
rng = np.random.default_rng(SEED)

for col in ('ab0', 'ab1'):
    d = df.dropna(subset=[col, 'bin_id'])
    dcode, duniq = pd.factorize(d['date'])
    D = len(duniq)
    bins = d['bin_id'].astype(int).to_numpy()
    x = d[col].to_numpy(dtype=float)
    N = np.zeros((D, B)); S = np.zeros((D, B)); Q = np.zeros((D, B))
    np.add.at(N, (dcode, bins), 1)
    np.add.at(S, (dcode, bins), x)
    np.add.at(Q, (dcode, bins), x * x)

    # 날짜 복원추출: 날짜 r 이 몇 번 뽑혔는지 셈
    idx = rng.integers(0, D, size=(REPS, D))
    M = np.zeros((REPS, D))
    for r in range(REPS):
        M[r] = np.bincount(idx[r], minlength=D)
    n = M @ N; s = M @ S; q = M @ Q
    with np.errstate(divide='ignore', invalid='ignore'):
        var = (q - s ** 2 / n) / (n - 1)
        var[n < 2] = np.nan
        ratio = var / var[:, [0]]

    n0 = N.sum(0)
    s0 = S.sum(0); q0 = Q.sum(0)
    with np.errstate(divide='ignore', invalid='ignore'):
        var0 = (q0 - s0 ** 2 / n0) / (n0 - 1)
    point = var0 / var0[0]
    lo = np.nanpercentile(ratio, 2.5, axis=0)
    hi = np.nanpercentile(ratio, 97.5, axis=0)
    out = pd.DataFrame({'days': n0.astype(int), 'var_ratio': point, 'ci95_low': lo, 'ci95_high': hi}, index=labels)
    out['ci_excludes_1'] = (lo > 1) | (hi < 1)
    out.loc[labels[0], ['ci_excludes_1']] = False
    out.to_csv(OUT / f'bootstrap_{col}.csv')
    print(f'== {col}  (날짜 {D}개, 복원추출 {REPS}회, 기준 구간 {labels[0]})')
    print(out.round(3).to_string())
    print()
