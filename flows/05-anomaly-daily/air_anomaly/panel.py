"""격자 탐색을 종목 전체에 한꺼번에 돌린다 (날짜 × 종목 행렬).

run_validation.run_grid 가 종목마다 detect_alerts(파이썬 루프)를 부르면 791종목 × 224조합에서 수십 분이 걸린다.
여기서는 날짜 축만 돌고 종목 축은 numpy 로 한 번에 계산한다. 결과는 종목별 루프와 같다 (test_detect.py 가 대조).

쿨다운은 종목 자기 시계열의 행 번호(pos)로 센다 (detect_alerts 와 같다). 종목이 없는 날은 z 가 NaN 이라 상태가 바뀌지 않는다.
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def hysteresis_matrix(Z: np.ndarray, pos: np.ndarray, k_on: float, k_off: float, cooldown: int = 0):
    """detect_alerts 의 행렬판. Z, pos: 날짜 × 종목. 반환 (up, dn) bool 행렬."""
    if not k_off < k_on:
        raise ValueError("k_off는 k_on보다 작아야 합니다.")
    T, S = Z.shape
    out = {}
    for sign in (1, -1):
        fired = np.zeros((T, S), dtype=bool)
        armed = np.ones(S, dtype=bool)
        last = np.full(S, -(10 ** 9), dtype=np.int64)
        for t in range(T):
            v = sign * Z[t]
            valid = ~np.isnan(v)
            fire = valid & armed & (v >= k_on) & (pos[t] - last > cooldown)
            rearm = valid & ~armed & (v < k_off)
            fired[t] = fire
            armed = (armed & ~fire) | rearm
            last = np.where(fire, pos[t], last)
        out[sign] = fired
    return out[1], out[-1]


class Panel:
    """prep(종목별 배열) → 날짜 × 종목 행렬. 선택 구간 통계에 필요한 것만 담는다."""

    def __init__(self, prep: dict, period_key: str = "sel"):
        self.codes = list(prep)
        self.dates = pd.DatetimeIndex(sorted({d for p in prep.values() for d in p["dates"]}))
        T, S = len(self.dates), len(self.codes)
        self.rows = {}
        self.pos = np.full((T, S), -1, dtype=np.int64)
        self.mask = np.zeros((T, S), dtype=bool)   # 구간 안
        self.ok = np.zeros((T, S), dtype=bool)     # 구간 안 & 다음 행도 구간 안 & 다음날 값 있음 (period_stats 와 같다)
        self.nxt = np.zeros((T, S))
        for s, (code, p) in enumerate(prep.items()):
            r = self.dates.get_indexer(p["dates"])
            self.rows[code] = r
            m = p[period_key]
            next_in = np.zeros_like(m)
            next_in[:-1] = m[1:]
            ok = m & next_in & ~np.isnan(p["nxt"])
            self.pos[r, s] = np.arange(len(r))
            self.mask[r, s] = m
            self.ok[r, s] = ok
            self.nxt[r, s] = np.where(ok, p["nxt"], 0.0)
        self.base_sum = float(self.nxt[self.ok].sum())
        self.base_n = int(self.ok.sum())

    def place(self, per_stock: dict) -> np.ndarray:
        """종목별 배열(예: z) → 날짜 × 종목 행렬 (없는 날 NaN)."""
        M = np.full(self.pos.shape, np.nan)
        for s, code in enumerate(self.codes):
            M[self.rows[code], s] = per_stock[code]
        return M

    def stats(self, up: np.ndarray, dn: np.ndarray, months: np.ndarray) -> dict:
        """months: 종목별 판정 가능 개월 (run_validation.active_months). 0 인 종목은 월 알림 수 계산에서 빠진다."""
        alerts = (up & self.mask).sum(axis=0) + (dn & self.mask).sum(axis=0)
        months = np.asarray(months, dtype=float)
        with np.errstate(divide="ignore", invalid="ignore"):
            per_month = np.where(months > 0, alerts / months, np.nan)
        days = (up | dn) & self.ok
        ln = int(days.sum())
        lift = ((float(self.nxt[days].sum()) / ln) / (self.base_sum / self.base_n)
                if ln and self.base_n else float("nan"))
        return {"median_monthly": float(np.nanmedian(per_month)), "max_monthly": float(np.nanmax(per_month)),
                "pooled_lift": lift, "total_alerts": int(alerts.sum())}
