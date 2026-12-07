"""임계치 점검: 섹터 공시 노출도 구간별 시장 대비 초과수익률의 분산.

노출도 0 인 날을 기준으로 각 구간의 분산 배율을 본다. 결과는 $AIR_REACTION_ROOT/threshold-check/ 에 저장.
2022-01 이후, 노출도와 수익률이 모두 있는 날만 쓴다.
"""
import json, os
from pathlib import Path

import duckdb
import pandas as pd

from analyze_sectors import sector_members, SECTOR_MAP, load_disclosure_times
from sector_disclosure import build_weights, daily_share, disclosing_matrix, is_price_impact_report
from air_paths import duckdb_path
from reaction_paths import reaction_root

HERE = Path(__file__).resolve().parent
PRICE = Path(os.environ['AIR_PRICE_ROOT'])
OUT = reaction_root() / 'threshold-check'
START = pd.Timestamp('2022-01-01')
EDGES = [-0.001, 0.0001, 0.05, 0.10, 0.15, 0.20, 0.30, 0.50, 1.01]

stock_list = pd.read_csv(PRICE / 'stock_list_full_kiwoom.csv', dtype=str, encoding='utf-8-sig')
mapping = json.loads(SECTOR_MAP.read_text(encoding='utf-8'))['by_market']
codes = [c for names in mapping.values() for c in names.values()]
members = sector_members(stock_list, codes)
universe = sorted({c for v in members.values() for c in v})

first = pd.read_parquet(PRICE / 'hist_daily' / '005930.parquet', columns=['date'])
calendar = pd.DatetimeIndex(sorted(pd.to_datetime(first['date']).unique()))
calendar = calendar[calendar >= pd.Timestamp('2021-12-06')].rename('date')

prices = {}
for c in universe:
    p = PRICE / 'hist_daily' / f'{c}.parquet'
    if p.exists():
        prices[c] = pd.read_parquet(p, columns=['date', 'amount_mil'])
weights = build_weights(prices, calendar)

with duckdb.connect(str(duckdb_path('dart_all.duckdb', must_exist=True)), read_only=True) as con:
    raw = con.execute("select rcept_no, stock_code, rcept_dt, report_nm from dart_list where rcept_dt between ? and ? and stock_code<>''",
                      ['20211206', '20261231']).df()
raw = raw[raw.report_nm.map(is_price_impact_report) & raw.stock_code.isin(universe)].copy()
disclosing, raw = disclosing_matrix(raw, load_disclosure_times(), calendar, universe)


def close(code):
    f = pd.read_parquet(PRICE / 'index_daily' / f'{code}.parquet')
    dcol = 'date' if 'date' in f.columns else f.columns[0]
    ccol = next(c for c in f.columns if 'close' in c.lower())
    s = f.set_index(pd.to_datetime(f[dcol]))[ccol].astype(float)
    return s.reindex(calendar)


mkt = close('001').pct_change()
rows = []
for code in codes:
    ab = close(code).pct_change() - mkt
    sh = daily_share(members[code], weights, disclosing)
    df = pd.DataFrame({'share': sh, 'ab0': ab, 'ab1': ab.shift(-1)})
    df['code'] = code
    rows.append(df.reset_index())
long = pd.concat(rows, ignore_index=True)
long = long[(long.date >= START) & long.share.notna()]
long['bin'] = pd.cut(long.share, EDGES)

OUT.mkdir(parents=True, exist_ok=True)
for col in ('ab0', 'ab1'):
    d = long.dropna(subset=[col]).copy()
    d['abs'] = d[col].abs()
    g = d.groupby('bin', observed=False)[col]
    out = pd.DataFrame({'days': g.size(), 'mean': g.mean(), 'std': g.std(),
                        'mean_abs': d.groupby('bin', observed=False)['abs'].mean()})
    base = out.iloc[0]['std'] ** 2
    out['var_ratio'] = out['std'] ** 2 / base
    out.to_csv(OUT / f'bins_{col}.csv')
    print(f'== {col} (기준: 노출 0 구간 std={out.iloc[0]["std"]:.5f})')
    print(out.round(5).to_string())
    print()
long.to_csv(OUT / 'sector_daily.csv', index=False)
print('20% 이상 날 섹터별 개수 상위 10:')
print(long[long.share >= 0.20].groupby('code').size().sort_values(ascending=False).head(10).to_string())
