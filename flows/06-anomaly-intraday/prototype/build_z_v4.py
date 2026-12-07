"""v4 장중 z: 시장모형 β + 시간대 척도 직접 측정 (2026-12-07)

v3와 다른 점
1. ε = r_종목 − β_t·r_지수 (β: shared/market-data/13_build_beta.py, 판정일 이전 250일). v3는 β=1
2. g를 봉 분산의 합이 아니라 누적값의 퍼짐으로 직접 잰다
     g_t(τ) = [MAD(t 이전 120일 시가대비 누적 ε(τ))]² / [MAD(t 이전 120일 종가대종가 ε)]²
   장중 되돌림(분산비 0.65) 때문에 분산 가산성이 깨지고, σ(MAD)와 g(분산)의 척도가 달랐던 문제를 함께 없앤다
3. 일별 기준선 σ_t는 흐름 5와 같다: 1.4826·MAD(t 이전 60일, 정규장 종가, 지수 일봉, β 적용)

z_t(τ) = (ε_t(τ) − 중앙값_120(ε(τ))) / (σ_t · √g_t(τ))
비교용으로 β 적용 + 봉 분산 합 g (v4a) 도 같이 저장한다. 출력 열: z_<슬롯> (v4b), a_<슬롯> (v4a)

사용: python build_z_v4.py <AIR_DATA_ROOT> <출력폴더> <종목목록>
"""
import os, sys, warnings
import numpy as np, pandas as pd
warnings.simplefilter("ignore")
ROOT, OUTDIR, LIST = sys.argv[1], sys.argv[2], sys.argv[3]
os.makedirs(OUTDIR, exist_ok=True)
N_DAILY, MINV, W_PROF, JUMP = 60, 48, 120, np.log(1.305)
SLOTS = [f'{h:02d}:{m:02d}' for h in range(9,16) for m in range(0,60,5) if f'{h:02d}:{m:02d}' <= '15:15'] + ['15:30']

BETA = pd.read_parquet(f'{ROOT}/beta_daily.parquet', columns=['code','date','beta','index_code'],
                       filters=[('code','in',[l.strip() for l in open(LIST) if l.strip()])])
BETA['date'] = pd.to_datetime(BETA['date'])
IDX = {}
for k in ('001','101'):
    i = pd.read_parquet(f'{ROOT}/index_daily/{k}.parquet', columns=['date','close']); i['date'] = pd.to_datetime(i['date'])
    IDX[k] = np.log(i.drop_duplicates('date', keep='last').set_index('date')['close'].astype(float)).diff()

def load(code):
    m = pd.read_parquet(f'{ROOT}/hist_min5/NONE/{code}.parquet', columns=['ts','open','close','volume'])
    m['day'] = m.ts.dt.normalize(); m['hm'] = m.ts.dt.strftime('%H:%M'); m = m[m.hm.isin(SLOTS)]
    c = m.pivot_table(index='day', columns='hm', values='close', aggfunc='last').reindex(columns=SLOTS)
    o = m[m.hm=='09:00'].set_index('day').open
    return c, o, m.groupby('day').volume.sum()

PX = {p: load(p) for p in ('069500','229200')}
late = PX['069500'][0].index[PX['069500'][0]['09:00'].isna()]

def legs(c, o):
    pc = c['15:30'].shift(1); cf = c.ffill(axis=1)
    return np.log(cf).sub(np.log(o), axis=0), np.log(o) - np.log(pc), np.log(c['15:30']) - np.log(pc)

def madv(a, axis=0):
    med = np.nanmedian(a, axis=axis)
    return med, np.nanmedian(np.abs(a - (med if axis == 0 else med[:, None])), axis=axis)

def run(code):
    b = BETA[BETA.code == code]
    if b.empty: return 0
    idx_code = b.index_code.iloc[0]; proxy = '229200' if idx_code == '101' else '069500'
    c, o, v = load(code); pc_, po_, _ = PX[proxy]
    days = c.index.intersection(pc_.index).difference(late)
    c, o, v = c.loc[days], o.reindex(days), v.reindex(days)
    beta = b.set_index('date').beta.reindex(days).to_numpy(dtype=float)
    lo_s, gap_s, cc_s = legs(c, o); lo_p, gap_p, cc_p = legs(pc_.loc[days], po_.reindex(days))
    eps = lo_s.values - beta[:, None] * lo_p.values              # 시가 대비 누적 ε(τ), 대용 ETF
    gap = gap_s.values - beta * gap_p.values
    ecc_p = cc_s.values - beta * cc_p.values                     # 종가대종가 ε (대용 ETF) → g 분모
    ecc = cc_s.values - beta * IDX[idx_code].reindex(days).to_numpy()   # 종가대종가 ε (지수 일봉) → σ, 흐름 5와 같음
    raw = cc_s.values
    inc = np.diff(eps, axis=1, prepend=0.0)
    jump = np.abs(raw) > JUMP; excl = jump.copy()
    for k in range(1, 6): excl[k:] |= jump[:-k]
    lowv = v.values <= 10
    base = np.where(excl | lowv, np.nan, ecc)
    base_p = np.where(excl | lowv, np.nan, ecc_p)
    eps_b = np.where((excl | lowv)[:, None], np.nan, eps)
    rows = []
    for i in range(max(W_PROF, N_DAILY), len(days)):
        if lowv[i] or np.isnan(eps[i, -1]) or np.isnan(beta[i]): continue
        bb = base[i-N_DAILY:i]; bb = bb[~np.isnan(bb)]
        if len(bb) < MINV: continue
        med = np.median(bb); sig = 1.4826*np.median(np.abs(bb-med))
        if not sig > 0: continue
        # v4b: 누적값 퍼짐 직접 측정
        W = eps_b[i-W_PROF:i]
        if np.sum(~np.isnan(W[:, -1])) < 0.8*W_PROF: continue
        mt, madt = madv(W, 0)
        _, madc = madv(base_p[i-W_PROF:i][:, None], 0)
        g_b = (madt / madc[0])**2 if madc[0] > 0 else np.full(len(SLOTS), np.nan)
        g_b = np.where(madt > 0, g_b, np.nan)
        zb = (eps[i] - mt) / (sig*np.sqrt(g_b))
        # v4a: 봉 분산 합 (v3 방식) + β
        h = inc[i-W_PROF:i]; lo_q, hi_q = np.nanpercentile(h,1,axis=0), np.nanpercentile(h,99,axis=0)
        vs = np.nanmean(np.clip(h, lo_q, hi_q)**2, axis=0)
        g0 = gap[i-W_PROF:i]; g0 = g0[~np.isnan(g0)]; g0 = np.clip(g0, *np.percentile(g0,[1,99])); vg = np.mean(g0**2)
        g_a = np.cumsum(vs)/(vg+vs.sum())
        za = eps[i] / (sig*np.sqrt(g_a))
        zcc = (ecc[i]-med)/sig if not np.isnan(ecc[i]) else np.nan
        rows.append((days[i], zb.astype('float32'), za.astype('float32'), np.float32(zcc), np.float32(beta[i]),
                     np.float32(g_b[-1]) if np.isfinite(g_b[-1]) else np.float32('nan')))
    if not rows: return 0
    d = pd.DataFrame({'day':[r[0] for r in rows], 'z_close_cc':[r[3] for r in rows], 'beta':[r[4] for r in rows],
                      'g_close':[r[5] for r in rows]})
    d = pd.concat([d, pd.DataFrame(np.vstack([r[1] for r in rows]), columns=['z_'+s for s in SLOTS]),
                   pd.DataFrame(np.vstack([r[2] for r in rows]), columns=['a_'+s for s in SLOTS])], axis=1)
    d.insert(0, 'code', code); d.to_parquet(f'{OUTDIR}/{code}.parquet'); return len(d)

codes = [l.strip() for l in open(LIST) if l.strip()]
for i, cd in enumerate(codes):
    if os.path.exists(f'{OUTDIR}/{cd}.parquet'): continue
    try: n = run(cd)
    except Exception as e: n = f'ERR {e}'
    if i % 100 == 0: print(i, cd, n, flush=True)
print('DONE', flush=True)
