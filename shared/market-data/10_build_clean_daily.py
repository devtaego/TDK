# -*- coding: utf-8 -*-
"""
일봉 분석용 플래그 생성 (원본은 건드리지 않음).
입력: hist_daily/*.parquet, hist_min5/NONE/*.parquet, stock_universe_flags.csv
출력: daily_clean.parquet

종가 기준 = KRX 정규장 종가 (15:30). regular_close.py 참조.
- close_regular, volume_regular : 정규장 종가·거래량. 2026-09-14 전은 일봉 값, 이후는 5분봉 정규장 마지막 봉
- close_regular_src             : daily / min5_regular / missing (missing이면 NaN, 판정 보류)
- close, volume                 : 일봉 원값. 2026-09-14 이후는 20:00 애프터마켓 포함 (보존만 한다)
아래 수익률·점프·거래량 플래그는 모두 정규장 값으로 계산한다.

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
import sys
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
sys.path.insert(0, str(Path(__file__).resolve().parent))
from regular_close import AFTER_MARKET_START, SRC_MISSING, attach_regular, regular_from_min5  # noqa: E402


def load_min5(code):
    """정규장 종가용 5분봉. 애프터마켓 시행일 이후 행만 읽는다. 없으면 None."""
    for f in (RAW / "hist_min5" / "NONE" / f"{code}.parquet", RAW / "hist_min5" / f"{code}.parquet"):
        if f.exists():
            m = pd.read_parquet(f, columns=["ts", "close", "volume"],
                                filters=[("ts", ">=", AFTER_MARKET_START.to_pydatetime())])
            return m
    return None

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

def build_one(f):
    d = pd.read_parquet(f, columns=["code", "date", "close", "volume"])
    if d.empty:
        return None
    d = d.sort_values("date").reset_index(drop=True)
    d["date"] = pd.to_datetime(d["date"])
    code = str(d["code"].iloc[0])
    need_min5 = (d["date"] >= AFTER_MARKET_START).any()
    d = attach_regular(d, regular_from_min5(load_min5(code)) if need_min5 else None)
    d["ret"] = d["close_regular"] / d["close_regular"].shift(1) - 1
    d["vol_ok"] = (d["volume_regular"] > VOL_MIN).fillna(False)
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
    return d



# 파일 읽기가 대부분이라 스레드로 나눈다 (pyarrow가 GIL을 놓는다)
from concurrent.futures import ThreadPoolExecutor  # noqa: E402
with ThreadPoolExecutor(max_workers=8) as ex:
    parts = [d for d in ex.map(build_one, sorted(glob.glob(str(RAW / "hist_daily" / "*.parquet")))) if d is not None]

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
post = df.date >= AFTER_MARKET_START
print(f"정규장 종가 출처 ({AFTER_MARKET_START.date()} 이후):", df.loc[post, "close_regular_src"].value_counts().to_dict())
print("  정규장 종가 없음(판정 보류) 종목:", df.loc[post & (df.close_regular_src == SRC_MISSING), "code"].nunique())
print("거래량 10주 이하 행:", (~df.vol_ok).sum())
print("점프 행(|ret|>30.5%):", df.jump.sum())
print("기본 사용 행 (use_default):", df.use_default.sum(), " 종목:", df.loc[df.use_default, "code"].nunique())
print("점프 이후 사용 행 (use_after_only):", df.use_after_only.sum(), " 종목:", df.loc[df.use_after_only, "code"].nunique())
print("최종 사용 행 (use_final = 점프 이후 + 뮤추얼펀드 제외):", df.use_final.sum(), " 종목:", df.loc[df.use_final, "code"].nunique())
print("저장:", OUT / "daily_clean.parquet")
