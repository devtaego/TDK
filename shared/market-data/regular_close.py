# -*- coding: utf-8 -*-
"""정규장 종가·거래량 (KRX 15:30 마감 동시호가 기준).

2026-09-14 KRX 애프터마켓(16:00~20:00) 시행 이후 키움 일봉(ka10081) 종가는 20:00 애프터마켓
가격이다. 코스피 지수 일봉은 정규장 15:30 종가 기준이다 (대형주 100종목 시총가중 재현:
15:30 수익률 상관 0.9987, 애프터마켓 구간 계수 0.016). 종목 종가와 지수 종가의 시각을 맞추려고
정규장 종가를 따로 만든다.

- 시행 전: 일봉 종가 = 정규장 종가 (5분봉 15:30 봉과 100% 일치 확인)
- 시행 후: 5분봉에서 09:00~15:30 라벨 봉의 마지막 종가. 보통 15:30 봉(마감 동시호가 체결)
           마감 동시호가 체결이 없으면 그 전 마지막 정규장 체결가
- 시행 후 5분봉이 없거나 그날 정규장 체결이 없으면 NaN. 20:00 가격으로 채우지 않는다
  → 흐름 5에서 그날(과 다음날 수익률)은 판정 보류가 된다
"""
from __future__ import annotations

import numpy as np
import pandas as pd

AFTER_MARKET_START = pd.Timestamp("2026-09-14")
REGULAR_FIRST, REGULAR_LAST = "09:00", "15:30"   # 봉 시작 라벨 기준

SRC_DAILY = "daily"          # 시행 전: 일봉 종가 그대로
SRC_MIN5 = "min5_regular"    # 시행 후: 5분봉 정규장 마지막 봉
SRC_MISSING = "missing"      # 시행 후: 5분봉 없음 또는 정규장 체결 없음


def regular_from_min5(m5: pd.DataFrame) -> pd.DataFrame:
    """5분봉(ts, close, volume) → 날짜별 정규장 종가·거래량·마지막 봉 라벨."""
    if m5 is None or m5.empty:
        return pd.DataFrame(columns=["date", "close_regular", "volume_regular", "last_bar"])
    ts = pd.to_datetime(m5["ts"])
    hm = ts.dt.strftime("%H:%M")
    keep = (hm >= REGULAR_FIRST) & (hm <= REGULAR_LAST)
    d = pd.DataFrame({"date": ts[keep].dt.normalize(), "ts": ts[keep], "hm": hm[keep],
                      "close": m5.loc[keep, "close"].astype(float),
                      "volume": m5.loc[keep, "volume"].astype(float)})
    d = d.sort_values("ts").drop_duplicates("ts", keep="last")
    g = d.groupby("date")
    return pd.DataFrame({"close_regular": g["close"].last(), "volume_regular": g["volume"].sum(),
                         "last_bar": g["hm"].last()}).reset_index()


def attach_regular(daily: pd.DataFrame, m5_regular: pd.DataFrame | None,
                   cutoff: pd.Timestamp = AFTER_MARKET_START) -> pd.DataFrame:
    """일봉(date, close, volume)에 close_regular, volume_regular, close_regular_src를 붙인다.

    원래 close, volume은 지우지 않는다 (애프터마켓 포함 값, 추후 발전 방향용).
    """
    out = daily.copy()
    out["date"] = pd.to_datetime(out["date"])
    pre = out["date"] < cutoff
    out["close_regular"] = np.where(pre, out["close"].astype(float), np.nan)
    out["volume_regular"] = np.where(pre, out["volume"].astype(float), np.nan)
    out["close_regular_src"] = np.where(pre, SRC_DAILY, SRC_MISSING)
    if m5_regular is not None and len(m5_regular):
        r = m5_regular.set_index(pd.to_datetime(m5_regular["date"]))
        post = ~pre
        cr = out.loc[post, "date"].map(r["close_regular"])
        vr = out.loc[post, "date"].map(r["volume_regular"])
        ok = cr.notna() & (cr > 0)
        out.loc[cr[ok].index, "close_regular"] = cr[ok].astype(float)
        out.loc[vr[ok].index, "volume_regular"] = vr[ok].astype(float)
        out.loc[cr[ok].index, "close_regular_src"] = SRC_MIN5
    return out
