"""k 기준 검토 공통: build_z.py 산출물을 읽어 종목·날짜 × 77봉 z 와 규모군·다음날 z 를 붙인다."""
import glob, json, os, numpy as np, pandas as pd
R = os.environ["AIR_DATA_ROOT"]   # analysis-data/parquet/prices
P = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # prototype/
Z_DIR = os.environ.get("AIR_INTRADAY_Z", os.path.join(P, "z"))   # build_z.py 산출물
SLOTS = [f'{h:02d}:{m:02d}' for h in range(9,16) for m in range(0,60,5) if f'{h:02d}:{m:02d}' <= '15:15'] + ['15:30']
SPLIT = pd.Timestamp('2026-09-14'); GROUPS = ['대형주','중형주','소형주']
TH = json.load(open(P + '/thresholds.json', encoding='utf-8'))
BK = {n: SLOTS[SLOTS.index(a):SLOTS.index(b)+1] for n, (a, b) in TH['buckets'].items()}
KQ = {'247540','196170','028300','263750'}
def load():
    D = pd.concat([pd.read_parquet(f) for f in glob.glob(Z_DIR + '/*.parquet')], ignore_index=True).sort_values(['code','day'])
    D = D[~D.code.isin(KQ)]
    D['z_next'] = D.groupby('code').z_close_cc.shift(-1)
    L = pd.read_csv(R + '/stock_list_full_kiwoom.csv', dtype=str, encoding='utf-8-sig')[['code','upSizeName']]
    D = D.merge(L, on='code', how='left'); D['grp'] = D.upSizeName.where(D.upSizeName.isin(GROUPS), '미분류')
    Z = pd.DataFrame(D[['n_'+s for s in SLOTS]].to_numpy() / D[['s_'+s for s in SLOTS]].to_numpy(), columns=SLOTS, index=D.index)
    keep = ~Z.isna().any(axis=1)
    return pd.concat([D[['code','day','z_close_cc','z_next','grp']], Z], axis=1)[keep].reset_index(drop=True)
