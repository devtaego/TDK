# -*- coding: utf-8 -*-
"""전 종목 일별 β 테이블 생성 → beta_daily.parquet (AIR_DATA_ROOT 아래)

입력: daily_clean.parquet (10이 만든 것. 정규장 종가 close_regular 사용), index_daily/001·101,
      stock_universe_flags.csv (시장), stock_list_full_kiwoom.csv (규모 upSizeName)
출력 1 beta_daily.parquet 컬럼: code, date, beta(판정에 쓰는 값), beta_hat(Dimson b0+b1), beta_b0, beta_se, beta_n,
          beta_prior, beta_weight, beta_group, index_code
출력 2 beta_next.parquet: code, asof_date(데이터 마지막 거래일), beta, beta_hat, beta_n, beta_group, index_code
      = asof_date 까지의 창으로 추정한 **다음 거래일** β. 흐름 6 새벽 기준 계산이 쓴다 (마지막 날 거래한 종목만)
날짜 t의 β는 t 이전 250거래일만 쓴다 (beta.py). 판정 대상 제외일(거래량 미달, 점프일과 그 후 5일)은 추정에서 뺀다.
ETF·ETN·스팩·펀드는 만들지 않는다 (흐름 5 유니버스 밖).

실행 순서: 11 → 10 → 13 → flows/05 daily_check
"""
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from beta import MIN_OBS, WINDOW, rolling_dimson, vasicek  # noqa: E402

root = os.environ.get("AIR_DATA_ROOT")
if not root:
    sys.exit("AIR_DATA_ROOT 를 설정하세요 (analysis-data/parquet/prices)")
RAW = Path(os.path.expanduser(root)).resolve()
JUMP_AFTER = 5
INDEX_OF_MARKET = {"0": "001", "10": "101"}

clean = pd.read_parquet(RAW / "daily_clean.parquet",
                        columns=["code", "date", "close_regular", "vol_ok", "jump", "etf_etn", "spac", "fund"])
clean = clean[~(clean.etf_etn | clean.spac | clean.fund)]
clean["date"] = pd.to_datetime(clean["date"])
flags = pd.read_csv(RAW / "stock_universe_flags.csv", dtype=str, encoding="utf-8-sig").set_index("code")
size = pd.read_csv(RAW / "stock_list_full_kiwoom.csv", dtype=str, encoding="utf-8-sig").set_index("code")["upSizeName"]

def index_ret(code):
    i = pd.read_parquet(RAW / "index_daily" / f"{code}.parquet", columns=["date", "close"])
    i["date"] = pd.to_datetime(i["date"])
    s = i.drop_duplicates("date", keep="last").set_index("date")["close"].astype(float)
    return np.log(s[s > 0]).diff()

parts, next_parts = [], []
for mkt, idx in INDEX_OF_MARKET.items():
    codes = flags.index[flags["market_code"] == mkt]
    c = clean[clean.code.isin(codes)]
    if c.empty:
        continue
    px = c.pivot(index="date", columns="code", values="close_regular").sort_index()
    r = np.log(px).diff()
    bad = ~c.pivot(index="date", columns="code", values="vol_ok").reindex_like(px).eq(True)   # 결측은 제외일
    jump = c.pivot(index="date", columns="code", values="jump").reindex_like(px).eq(True)
    jw = jump.copy()
    for k in range(1, JUMP_AFTER + 1):
        jw |= jump.shift(k, fill_value=False)
    r = r.where(~(bad | jw))
    # 데이터 다음 거래일 β (흐름 6 새벽 기준용). 빈 행 하나를 붙이면 rolling_dimson 이 그 행에
    # 마지막 날까지의 창으로 추정한 값을 준다 (t 행 = t−1 까지). 실제 거래 행의 값은 바뀌지 않는다
    last_day = r.index.max()
    next_row = last_day + pd.Timedelta(days=1)
    r.loc[next_row] = np.nan
    m = index_ret(idx)
    est = rolling_dimson(r, m, WINDOW, MIN_OBS)
    grp = pd.Series({cd: f"{'코스피' if mkt == '0' else '코스닥'}_{size.get(cd) if isinstance(size.get(cd), str) else '기타'}"
                     for cd in r.columns})
    b, prior, w = vasicek(est["beta"], est["se"], grp)
    long = pd.DataFrame({
        "beta": b.stack(future_stack=True), "beta_hat": est["beta"].stack(future_stack=True),
        "beta_b0": est["b0"].stack(future_stack=True), "beta_se": est["se"].stack(future_stack=True),
        "beta_n": est["n"].stack(future_stack=True), "beta_prior": prior.stack(future_stack=True),
        "beta_weight": w.stack(future_stack=True)}).reset_index()
    long = long.merge(c[["code", "date"]], on=["code", "date"], how="inner")   # 실제 거래 행만
    active = c.loc[c.date == last_day, "code"]                                  # 마지막 날 거래한 종목만
    nxt = pd.DataFrame({"code": b.columns, "asof_date": last_day, "beta": b.loc[next_row].to_numpy(),
                        "beta_hat": est["beta"].loc[next_row].to_numpy(),
                        "beta_n": est["n"].loc[next_row].to_numpy()})
    nxt = nxt[nxt.code.isin(active)]
    nxt["beta_group"] = nxt["code"].map(grp)
    nxt["index_code"] = idx
    next_parts.append(nxt)
    long["beta_group"] = long["code"].map(grp)
    long["index_code"] = idx
    parts.append(long)
    del px, r, est, b, prior, w
    print(f"{idx}: 종목 {long.code.nunique()}, 행 {len(long)}, β 있음 {long.beta.notna().mean():.1%}")

out = pd.concat(parts, ignore_index=True)
for col in ["beta", "beta_hat", "beta_b0", "beta_se", "beta_prior", "beta_weight"]:
    out[col] = out[col].astype("float32")
out["beta_n"] = out["beta_n"].fillna(0).astype("int16")
out.to_parquet(RAW / "beta_daily.parquet", index=False)
last = out[out.date == out.date.max()]
print("최근일", out.date.max().date(), "군별 β 중앙값:", last.groupby("beta_group").beta.median().round(2).to_dict())
print("저장:", RAW / "beta_daily.parquet", len(out), "행")

# 흐름 6 새벽 기준 (flows/06-anomaly-intraday/nightly_baseline.py) 이 읽는다
nxt = pd.concat(next_parts, ignore_index=True)
for col in ["beta", "beta_hat"]:
    nxt[col] = nxt[col].astype("float32")
nxt["beta_n"] = nxt["beta_n"].fillna(0).astype("int16")
nxt.to_parquet(RAW / "beta_next.parquet", index=False)
print("다음 거래일 β:", RAW / "beta_next.parquet", len(nxt), "종목, 기준일", nxt.asof_date.max().date())
