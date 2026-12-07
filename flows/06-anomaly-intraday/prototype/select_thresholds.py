"""장중 기준값 선택 (현재판, 2026-12-07)

입력: build_z.py 산출물 폴더 (z/), AIR_DATA_ROOT, 흐름 5 config의 k_on (알림 예산 기준)
1. 호가 단위 하한 배수 m 후보마다 z = num / max(scale, m·tick_rel)
2. 선택 구간에서 봉별 k 곡선 → 연속 6구간 최적 분할 → 규모군별 k (어느 봉이든 첫 알림 확률이 같게, 총 예산 = 종가 |z|≥k_on 알림률)
3. m은 선택 구간 성과(종가까지 유지율 × 다음날 상승비)가 최고점의 1% 안인 가장 작은 값. 평가 구간은 보고만 한다
   2026-12-07: 장중 척도가 호가 11~24칸이라 하한이 거의 걸리지 않아 m=0 (하한 없음)
출력: thresholds.json (채택), floor_comparison.csv, per_bar.csv

사용: AIR_DATA_ROOT 설정 후  python select_thresholds.py <z 폴더>
"""
import glob, json, os, sys
import numpy as np, pandas as pd
R = os.environ['AIR_DATA_ROOT']; ZDIR = sys.argv[1] if len(sys.argv) > 1 else 'z'
HERE = os.path.dirname(os.path.abspath(__file__))
SLOTS = [f'{h:02d}:{m:02d}' for h in range(9,16) for m in range(0,60,5) if f'{h:02d}:{m:02d}' <= '15:15'] + ['15:30']
SPLIT = pd.Timestamp('2026-09-14'); GROUPS = ['대형주','중형주','소형주']; K_OFF = 1.5; FLOORS = [0, 0.5, 1, 2, 3]
K_ON = json.load(open(os.path.join(HERE, '../../05-anomaly-daily/config.json'), encoding='utf-8'))['params']['k_on']

D = pd.concat([pd.read_parquet(f) for f in glob.glob(f'{ZDIR}/*.parquet')], ignore_index=True).sort_values(['code','day'])
D['z_next'] = D.groupby('code').z_close_cc.shift(-1)
L = pd.read_csv(f'{R}/stock_list_full_kiwoom.csv', dtype=str, encoding='utf-8-sig')[['code','upSizeName']]
D = D.merge(L, on='code', how='left'); D['grp'] = D.upSizeName.where(D.upSizeName.isin(GROUPS), '미분류')
big = {}
for k in ('001','101'):
    i = pd.read_parquet(f'{R}/index_daily/{k}.parquet'); i['date'] = pd.to_datetime(i['date'])
    r = np.log(i.drop_duplicates('date').set_index('date').close.astype(float)).diff()
    big[k] = r.abs() > r[r.index >= SPLIT].abs().quantile(.95)
kq = {'247540','196170','028300','263750'}
D['big'] = [bool(big['101' if c in kq else '001'].get(d, False)) for c, d in zip(D.code, D.day)]
N = D[['n_'+s for s in SLOTS]].to_numpy(); S = D[['s_'+s for s in SLOTS]].to_numpy(); T = D.tick_rel.to_numpy()[:, None]

def zframe(m):
    sc = S if m == 0 else np.fmax(S, m*T)
    Z = pd.DataFrame(N/sc, columns=SLOTS, index=D.index)
    Z['ticks'] = 0.0
    keep = ~Z[SLOTS].isna().any(axis=1)
    return pd.concat([D[['code','day','z_close_cc','z_next','grp','big']], Z[SLOTS]], axis=1)[keep]

def budget(df): return float(((df.z_close_cc >= K_ON).mean() + (df.z_close_cc <= -K_ON).mean())/2)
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
            hit = (s*df[c]) >= ks[n]
            new = hit.any(axis=1).values & ~fired
            j = np.where(new)[0]
            first = np.array([c[np.argmax(hit.values[k])] for k in j], dtype=object) if len(j) else np.array([], dtype=object)
            out.append(pd.DataFrame({'idx': df.index[j], 'bucket': n, 'slot': first, 'dir': s,
                                     'keep': s*df['15:30'].values[j], 'nxt': df.z_next.values[j], 'big': df.big.values[j], 'grp': df.grp.values[j]}))
            fired |= new
    return pd.concat(out)
def segments(df, b, K=6):
    per = calibrate(df, {s:[s] for s in SLOTS}, b); y = np.log([per[s] for s in SLOTS]); n = len(y)
    C = np.array([[((y[i:j]-y[i:j].mean())**2).sum() if j>i else 0 for j in range(n+1)] for i in range(n+1)])
    Dp = np.full((K+1,n+1), np.inf); B = np.zeros((K+1,n+1), int); Dp[0,0] = 0
    for k in range(1,K+1):
        for j in range(1,n+1):
            for i in range(k-1,j):
                if Dp[k-1,i]+C[i,j] < Dp[k,j]: Dp[k,j] = Dp[k-1,i]+C[i,j]; B[k,j] = i
    cuts=[]; j=n
    for k in range(K,0,-1): i=B[k,j]; cuts.append((i,j)); j=i
    return {f'{SLOTS[i]}-{SLOTS[j-1]}': SLOTS[i:j] for i,j in cuts[::-1]}, per
def run_all(df, bk, kg):
    return pd.concat([simulate(df[df.grp==g], bk, kg.get(g, kg['미분류'])) for g in df.grp.unique()])
def metrics(A, df):
    return dict(알림=len(A), 종목월=round(len(A)/len(df)*20.5,2), 종가유지=round((A.keep>=K_OFF).mean(),3),
                다음날상승비=round(A.nxt.abs().mean()/df.z_next.abs().mean(),3), 급변일비중=round(A.big.mean(),3))

rows, keep = [], {}
for m in FLOORS:
    Z = zframe(m); sel, ev = Z[Z.day < SPLIT], Z[Z.day >= SPLIT]; b = budget(sel)
    bk, per = segments(sel, b)
    kg = {g: calibrate(sel[sel.grp==g], bk, b) for g in GROUPS}; kg['미분류'] = calibrate(sel, bk, b)
    As, Ae = run_all(sel, bk, kg), run_all(ev, bk, kg)
    # 소형주 장 초반 알림이 호가 몇 칸 움직임이었나 (평가 구간, 첫 구간)
    first = list(bk)[0]; e0 = Ae[(Ae.grp=='소형주') & (Ae.bucket==first)]
    ticks = np.abs(D.loc[e0.idx, ['n_'+s for s in e0.slot]].to_numpy().diagonal()) / D.loc[e0.idx,'tick_rel'].to_numpy() if len(e0) else np.array([])
    ms, me = metrics(As, sel), metrics(Ae, ev)
    rows.append(dict(m=m, 표본=len(Z), 선택_유지=ms['종가유지'], 선택_상승비=ms['다음날상승비'], 선택_점수=round(ms['종가유지']*ms['다음날상승비'],3),
                     **{f'평가_{k}': v for k, v in me.items()}, 소형주_첫구간_k=round(kg['소형주'][first],2), 대형주_첫구간_k=round(kg['대형주'][first],2),
                     첫구간=first, 소형주_첫구간_알림=len(e0), 그중_3틱이하=round(float((ticks<=3).mean()) if len(ticks) else np.nan,2)))
    keep[m] = (bk, kg, per, b)
F = pd.DataFrame(rows); pd.set_option('display.width', 250)
print('예산 기준 종가 k_on =', K_ON); print(F.to_string(index=False))
# 점수가 최고점의 1% 안이면 가장 작은 m (하한 없음 쪽). 차이가 잡음 수준이면 장치를 더하지 않는다
m = float(F[F['선택_점수'] >= F['선택_점수'].max()*0.99].m.min())
bk, kg, per, b = keep[m]
print(f'\n채택 m = {m:g} (선택 구간 유지율×상승비가 최고점 1% 안인 가장 작은 m)')
print(pd.DataFrame({g: kg[g] for g in GROUPS+['미분류']}).T[list(bk)].round(2).to_string())
F.to_csv('floor_comparison.csv', index=False, encoding='utf-8-sig')
pd.DataFrame({'slot': SLOTS, 'k_per_bar': [per[s] for s in SLOTS]}).to_csv('per_bar.csv', index=False)
json.dump({'market_model': 'beta (shared/market-data/13_build_beta.py)', 'close_basis': 'KRX 정규장 15:30 종가',
           'scale': 'max(sigma*sqrt(g), m*tick/open)', 'tick_floor_m': m, 'budget_close_k_on': K_ON, 'budget_per_direction': b,
           'buckets': {n: [c[0], c[-1]] for n, c in bk.items()},
           'k_by_size_group': {g: {n: round(v, 3) for n, v in kg[g].items()} for g in GROUPS},
           'k_all': {n: round(v, 3) for n, v in kg['미분류'].items()}, 'fallback': '미분류 종목은 k_all'},
          open('thresholds.json', 'w'), ensure_ascii=False, indent=1)
