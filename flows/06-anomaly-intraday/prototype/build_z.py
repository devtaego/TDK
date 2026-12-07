"""장중 z 재료 생성 (현재판, 2026-12-07)

종목·날짜·슬롯마다 분자 num과 척도 scale을 따로 저장한다. 판정 z = num / max(scale, m·tick_rel).
m(호가 단위 하한 배수)은 select_thresholds.py 가 고른다.

  ε_t(τ)    = [log P_t(τ) − log 시가_t] − β_t·[지수 대용 동일]        시가 = 09:00 봉 시가
  σ_t       = 1.4826·MAD(t 이전 60일 종가 초과수익률, 정규장 종가, 지수 일봉, β 적용)   ← 흐름 5 기준선
  g_t(τ)    = [MAD(t 이전 120일 ε(τ))]² / [MAD(t 이전 120일 종가대종가 ε, 대용 ETF)]²
  num       = ε_t(τ) − 중앙값_120(ε(τ))
  scale     = σ_t·√g_t(τ)
  tick_rel  = 호가 단위(시가) / 시가      (2023-01 개편 후 단위, tick_size)

사용: python build_z.py <AIR_DATA_ROOT> <출력폴더> <종목목록>     (이미 만든 종목은 건너뛴다, 종목당 약 1.5초)
"""
import os, sys, warnings
import numpy as np, pandas as pd
warnings.simplefilter("ignore")
N_DAILY, MINV, W_PROF, JUMP = 60, 48, 120, np.log(1.305)
SLOTS = [f'{h:02d}:{m:02d}' for h in range(9,16) for m in range(0,60,5) if f'{h:02d}:{m:02d}' <= '15:15'] + ['15:30']
TICKS = [(2_000, 1), (5_000, 5), (20_000, 10), (50_000, 50), (200_000, 100), (500_000, 500), (np.inf, 1_000)]


def tick_size(price):
    """KRX 주식 호가 단위 (2023-01-25 개편, 유가·코스닥 공통)."""
    p = np.asarray(price, dtype=float)
    out = np.full(p.shape, np.nan)
    lo = 0.0
    for hi, t in TICKS:
        out[(p >= lo) & (p < hi)] = t
        lo = hi
    return out


def load(root, code):
    m = pd.read_parquet(f'{root}/hist_min5/NONE/{code}.parquet', columns=['ts','open','close','volume'])
    m['day'] = m.ts.dt.normalize(); m['hm'] = m.ts.dt.strftime('%H:%M'); m = m[m.hm.isin(SLOTS)]
    c = m.pivot_table(index='day', columns='hm', values='close', aggfunc='last').reindex(columns=SLOTS)
    o = m[m.hm=='09:00'].set_index('day').open
    return c, o, m.groupby('day').volume.sum()


def legs(c, o):
    pc = c['15:30'].shift(1); cf = c.ffill(axis=1)
    return np.log(cf).sub(np.log(o), axis=0), np.log(c['15:30']) - np.log(pc)


def run(root, code, beta_tbl, idx, px, late, outdir):
    b = beta_tbl[beta_tbl.code == code]
    if b.empty: return 0
    idx_code = b.index_code.iloc[0]; proxy = '229200' if idx_code == '101' else '069500'
    c, o, v = load(root, code); pc_, po_ = px[proxy]
    days = c.index.intersection(pc_.index).difference(late)
    c, o, v = c.loc[days], o.reindex(days), v.reindex(days)
    beta = b.set_index('date').beta.reindex(days).to_numpy(dtype=float)
    lo_s, cc_s = legs(c, o); lo_p, cc_p = legs(pc_.loc[days], po_.reindex(days))
    eps = lo_s.values - beta[:, None] * lo_p.values
    ecc_p = cc_s.values - beta * cc_p.values
    ecc = cc_s.values - beta * idx[idx_code].reindex(days).to_numpy()
    jump = np.abs(cc_s.values) > JUMP; excl = jump.copy()
    for k in range(1, 6): excl[k:] |= jump[:-k]
    bad = excl | (v.values <= 10)
    base, base_p = np.where(bad, np.nan, ecc), np.where(bad, np.nan, ecc_p)
    eps_b = np.where(bad[:, None], np.nan, eps)
    tick_rel = tick_size(o.values) / o.values
    rows = []
    for i in range(max(W_PROF, N_DAILY), len(days)):
        if (v.values[i] <= 10) or np.isnan(eps[i, -1]) or np.isnan(beta[i]): continue
        bb = base[i-N_DAILY:i]; bb = bb[~np.isnan(bb)]
        if len(bb) < MINV: continue
        med = np.median(bb); sig = 1.4826*np.median(np.abs(bb-med))
        if not sig > 0: continue
        W = eps_b[i-W_PROF:i]
        if np.sum(~np.isnan(W[:, -1])) < 0.8*W_PROF: continue
        mt = np.nanmedian(W, axis=0); madt = np.nanmedian(np.abs(W - mt), axis=0)
        bp = base_p[i-W_PROF:i]; bp = bp[~np.isnan(bp)]; madc = np.median(np.abs(bp - np.median(bp)))
        if not madc > 0: continue
        scale = sig * np.sqrt((madt / madc)**2)
        scale = np.where(madt > 0, scale, np.nan)
        rows.append((days[i], (eps[i]-mt).astype('float32'), scale.astype('float32'),
                     np.float32((ecc[i]-med)/sig if not np.isnan(ecc[i]) else np.nan), np.float32(beta[i]), np.float32(tick_rel[i])))
    if not rows: return 0
    d = pd.DataFrame({'day':[r[0] for r in rows], 'z_close_cc':[r[3] for r in rows], 'beta':[r[4] for r in rows], 'tick_rel':[r[5] for r in rows]})
    d = pd.concat([d, pd.DataFrame(np.vstack([r[1] for r in rows]), columns=['n_'+s for s in SLOTS]),
                   pd.DataFrame(np.vstack([r[2] for r in rows]), columns=['s_'+s for s in SLOTS])], axis=1)
    d.insert(0, 'code', code); d.to_parquet(f'{outdir}/{code}.parquet'); return len(d)


def main(root, outdir, lst):
    os.makedirs(outdir, exist_ok=True)
    codes = [l.strip() for l in open(lst) if l.strip()]
    beta_tbl = pd.read_parquet(f'{root}/beta_daily.parquet', columns=['code','date','beta','index_code'], filters=[('code','in',codes)])
    beta_tbl['date'] = pd.to_datetime(beta_tbl['date'])
    idx = {}
    for k in ('001','101'):
        i = pd.read_parquet(f'{root}/index_daily/{k}.parquet', columns=['date','close']); i['date'] = pd.to_datetime(i['date'])
        idx[k] = np.log(i.drop_duplicates('date', keep='last').set_index('date')['close'].astype(float)).diff()
    px = {p: load(root, p)[:2] for p in ('069500','229200')}
    late = px['069500'][0].index[px['069500'][0]['09:00'].isna()]
    for j, cd in enumerate(codes):
        if os.path.exists(f'{outdir}/{cd}.parquet'): continue
        try: n = run(root, cd, beta_tbl, idx, px, late, outdir)
        except Exception as e: n = f'ERR {e}'
        if j % 100 == 0: print(j, cd, n, flush=True)
    print('DONE', flush=True)


if __name__ == '__main__':
    main(*sys.argv[1:4])
