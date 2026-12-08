# 앱 자체 이상 변동 규칙(analysis/anomaly.py, realtime.intraday_alert)이 과거에 얼마나 울렸을지 센다.
#   평소 변동폭 = 직전 20개 종가의 일간 수익률(19개) 모표준편차, z = 등락률 / 평소 변동폭
#   종가 판정: |등락률| >= 3% 이고 |z| >= 2.5
#   장중 판정: 전일 종가 대비 고가·저가가 같은 선을 넘으면 그날 그 방향으로 한 번 (실시간 틱 기준과 같다)
#   비교: 시장 조정판 = 등락률 - β × 시장 등락률 (β 는 데이터팀 beta_daily), 평소 변동폭도 조정 수익률로
import os, numpy as np, pandas as pd
root = os.path.expanduser("~/mnt/analysis-data/parquet/prices")
p = pd.read_parquet(os.path.expanduser("~/bt/panel.parquet")).sort_values(["code", "date"])
idx = {k: pd.read_parquet(f"{root}/index_daily/{k}.parquet", columns=["date", "close"]).drop_duplicates("date").set_index("date").close.sort_index()
       for k in ("001", "101")}
mret = pd.concat({k: (s / s.shift(1) - 1) * 100 for k, s in idx.items()}, names=["market", "date"]).rename("m").reset_index()
g = p.groupby("code", sort=False)
p["pc"] = g.close.shift(1)
p["pvol"] = g.volume.shift(1)
p["r"] = (p.close / p.pc - 1) * 100
p["up"] = (p.high / p.pc - 1) * 100
p["dn"] = (p.low / p.pc - 1) * 100
ok = (p.volume > 0) & (p.pvol > 0) & (p.r.abs() <= 30.5)
p.loc[~ok, ["r", "up", "dn"]] = np.nan
p["vol"] = g.r.transform(lambda s: s.shift(1).rolling(19, min_periods=5).std(ddof=0))
p = p.merge(mret, on=["market", "date"], how="left")
b = pd.read_parquet(f"{root}/beta_daily.parquet", columns=["date", "code", "beta"])
p = p.merge(b, on=["date", "code"], how="left")
p["e"] = p.r - p.beta.fillna(1.0) * p.m
p["evol"] = p.groupby("code", sort=False).e.transform(lambda s: s.shift(1).rolling(19, min_periods=5).std(ddof=0))
p = p[(p.date >= "2022-01-01") & p.r.notna() & (p.vol > 0)].copy()
Z, M = 2.5, 3.0
p["close_hit"] = (p.r.abs() >= M) & (p.r.abs() / p.vol >= Z)
p["intra_hit"] = ((p.up >= M) & (p.up / p.vol >= Z)).astype(int) + ((-p.dn >= M) & (-p.dn / p.vol >= Z)).astype(int)
p["adj_hit"] = (p.r.abs() >= M) & (p.e.abs() / p.evol >= Z)
p.to_parquet(os.path.expanduser("~/bt/scored.parquet"), index=False)
print("rows", len(p), "stocks", p.code.nunique(), p.date.min().date(), p.date.max().date(), "beta missing", round(p.beta.isna().mean(), 3))
