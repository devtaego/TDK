# -*- coding: utf-8 -*-
"""
일봉 분석용 플래그 생성 (원본은 건드리지 않음).
입력: data\\raw\\hist_daily\\*.parquet, data\\raw\\stock_universe_flags.csv
출력: data\\clean\\daily_clean.parquet

플래그
- vol_ok        : 거래량 > 10주
- jump          : |일간수익률| > 30.5% (국내 가격제한폭 ±30% 초과)
- excl_window   : 해당 종목의 점프일 전후 ±5거래일 (일주일 근사)
- after_only    : 종목의 마지막 점프일 +5거래일 이후 데이터만 (점프 이후 안정 구간)
- etf_etn, spac, low_vol_stock : 유니버스 플래그 (이름 기준, kind 필드로 확정 필요)
- use_default   : vol_ok & !excl_window & !etf_etn & !spac & !low_vol_stock
- use_after_only: vol_ok & after_only & !etf_etn & !spac & !low_vol_stock
"""
from pathlib import Path
import glob
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
def data_root(default_subpath="data/raw"):
    """시세 데이터 폴더. AIR_DATA_ROOT 가 있으면 그것을 쓰고, 없으면 옛 배치를 쓴다.

    저장소에는 절대경로를 두지 않는다. 드라이브에서 받은
    analysis-data/parquet/prices 를 AIR_DATA_ROOT 로 지정하면
    hist_daily/, index_daily/, hist_min5/, daily_clean.parquet,
    그리고 참조 CSV 가 모두 그 아래에 있다.
    """
    import os
    root = os.environ.get("AIR_DATA_ROOT")
    if root:
        return Path(os.path.expanduser(root)).resolve()
    return (Path(__file__).resolve().parent.parent / default_subpath).resolve()


RAW = data_root()
# AIR_DATA_ROOT 를 쓰면 클린 파일도 같은 폴더에 둔다 (flows/05 의 clean_path 와 맞춘다).
OUT = RAW
OUT.mkdir(parents=True, exist_ok=True)

WIN = 5
JUMP = 0.305
VOL_MIN = 10  # 이하이면 제외

uni = pd.read_csv(RAW / "stock_universe_flags.csv", dtype={"code": str})
uni = uni.set_index("code")[["etf_etn", "spac", "low_vol_1pct"]]
full = pd.read_csv(RAW / "stock_list_full_kiwoom.csv", dtype={"code": str}, encoding="utf-8-sig")
fund_codes = set(full.loc[full["marketName"].fillna("") == "뮤추얼펀드", "code"])

parts = []
for f in sorted(glob.glob(str(RAW / "hist_daily" / "*.parquet"))):
    d = pd.read_parquet(f, columns=["code", "date", "close", "volume"])
    if d.empty:
        continue
    d = d.sort_values("date").reset_index(drop=True)
    d["date"] = pd.to_datetime(d["date"])
    d["ret"] = d["close"] / d["close"].shift(1) - 1
    d["vol_ok"] = d["volume"] > VOL_MIN
    d["jump"] = d["ret"].abs() > JUMP
    idx = np.arange(len(d))
    jump_idx = idx[d["jump"].fillna(False).values]
    if len(jump_idx):
        # 가장 가까운 점프까지 거리 (행 기준 = 거래일 기준)
        dist = np.min(np.abs(idx[:, None] - jump_idx[None, :]), axis=1)
        d["excl_window"] = dist <= WIN
        last = jump_idx.max()
        d["after_only"] = idx > last + WIN
    else:
        d["excl_window"] = False
        d["after_only"] = True
    parts.append(d)

df = pd.concat(parts, ignore_index=True)
df["code"] = df["code"].astype(str)
df = df.join(uni, on="code")
for c in ["etf_etn", "spac", "low_vol_1pct"]:
    df[c] = df[c].fillna(False).astype(bool)
df["low_vol_stock"] = df["low_vol_1pct"]
df["use_default"] = df.vol_ok & ~df.excl_window & ~df.etf_etn & ~df.spac & ~df.low_vol_stock
df["fund"] = df.code.isin(fund_codes)
df["use_after_only"] = df.vol_ok & df.after_only & ~df.etf_etn & ~df.spac & ~df.low_vol_stock
df["use_final"] = df.use_after_only & ~df.fund
df = df.drop(columns=["low_vol_1pct"])
df.to_parquet(OUT / "daily_clean.parquet", index=False)

print("전체 행:", len(df), " 종목:", df.code.nunique())
print("거래량 10주 이하 행:", (~df.vol_ok).sum())
print("점프 행(|ret|>30.5%):", df.jump.sum())
print("기본 사용 행 (use_default):", df.use_default.sum(), " 종목:", df.loc[df.use_default, "code"].nunique())
print("점프 이후 사용 행 (use_after_only):", df.use_after_only.sum(), " 종목:", df.loc[df.use_after_only, "code"].nunique())
print("최종 사용 행 (use_final = 점프 이후 + 뮤추얼펀드 제외):", df.use_final.sum(), " 종목:", df.loc[df.use_final, "code"].nunique())
print("저장:", OUT / "daily_clean.parquet")
