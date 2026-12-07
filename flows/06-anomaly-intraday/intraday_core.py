# -*- coding: utf-8 -*-
"""장중 이상치 공통 계산 (흐름 6 운영판, v4b).

새벽 기준 계산(nightly_baseline.py)과 장중 판정(realtime_judge.py)이 이 모듈 하나를 쓴다.
산식은 검증에 쓴 prototype/build_z.py 와 같다 (check_equivalence.py 가 실데이터로 대조한다).

  ε_t(τ)  = [log P_t(τ) − log 시가_t] − β_t·[대용 ETF 동일]          시가 = 09:00 봉 시가
  σ_t     = 1.4826·MAD(t 이전 60일 종가 초과수익률, 지수 일봉, β 적용)
  g_t(τ)  = [MAD(t 이전 120일 ε(τ))]² / [MAD(t 이전 120일 종가대종가 ε, 대용 ETF)]²
  center  = 중앙값_120(ε(τ))
  scale   = σ_t·√g_t(τ)
  z_t(τ)  = (ε_t(τ) − center(τ)) / scale(τ)
  알림    = |z| ≥ k[규모군][시간대], 하루 종목당 방향별 1회

나누는 방식
  - 기준(center, scale, σ)은 t 이전 데이터만 쓴다 → 전날 밤(새벽)에 미리 계산해 둔다
  - 장중에는 오늘 시가·현재가·대용 ETF 와 β_t 로 ε_t(τ) 만 계산해 기준과 비교한다
"""
from __future__ import annotations

import hashlib
import json
import warnings
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

SLOTS = [f"{h:02d}:{m:02d}" for h in range(9, 16) for m in range(0, 60, 5)
         if f"{h:02d}:{m:02d}" <= "15:15"] + ["15:30"]     # 봉 시작 시각 라벨. 15:20·15:25 는 마감 동시호가라 없다
SLOT_INDEX = {s: i for i, s in enumerate(SLOTS)}
N_DAILY, MINV, W_PROF = 60, 48, 120
MIN_W_VALID = 0.8 * W_PROF
JUMP = np.log(1.305)
JUMP_AFTER = 5
VOL_MIN = 10
PROXY_OF_INDEX = {"001": "069500", "101": "229200"}   # 지수 5분봉이 없어 ETF 대용
GROUPS = ["대형주", "중형주", "소형주"]
UNGROUPED = "미분류"


# ---------------------------------------------------------------------------
# 5분봉 → 날짜×슬롯
# ---------------------------------------------------------------------------
def day_matrix(m: pd.DataFrame):
    """5분봉(ts, open, close, volume) → (c 날짜×슬롯 종가, o 09:00 봉 시가, v 하루 거래량)."""
    m = m[["ts", "open", "close", "volume"]].copy()
    m["ts"] = pd.to_datetime(m["ts"])
    m["day"] = m.ts.dt.normalize()
    m["hm"] = m.ts.dt.strftime("%H:%M")
    m = m[m.hm.isin(SLOTS)]
    c = m.pivot_table(index="day", columns="hm", values="close", aggfunc="last").reindex(columns=SLOTS)
    o = m[m.hm == "09:00"].set_index("day").open
    return c, o, m.groupby("day").volume.sum()


def legs(c: pd.DataFrame, o: pd.Series):
    """(시가 대비 누적 log 수익률 날짜×슬롯, 종가대종가 log 수익률)."""
    pc = c["15:30"].shift(1)
    cf = c.ffill(axis=1)
    return np.log(cf).sub(np.log(o), axis=0), np.log(c["15:30"]) - np.log(pc)


def late_open_days(proxy_c: pd.DataFrame) -> pd.DatetimeIndex:
    """대용 ETF 에 09:00 봉이 없는 날 (수능일 등 개장 지연). 슬롯 라벨이 밀리므로 판정·기준에서 뺀다."""
    return proxy_c.index[proxy_c["09:00"].isna()]


# ---------------------------------------------------------------------------
# 기준 (t 이전 데이터만)
# ---------------------------------------------------------------------------
@dataclass
class History:
    days: pd.DatetimeIndex
    eps: np.ndarray        # 날짜×슬롯 ε (그날 β)
    eps_b: np.ndarray      # 제외일 NaN
    ecc: np.ndarray        # 종가 초과수익률 (지수 일봉)
    base: np.ndarray       # ecc, 제외일 NaN  → σ
    base_p: np.ndarray     # 대용 ETF 기준 종가 초과수익률, 제외일 NaN → g 분모
    vol: np.ndarray
    beta: np.ndarray
    open_: np.ndarray


def build_history(c, o, v, beta_by_day: pd.Series, proxy_c, proxy_o, idx_ret: pd.Series, late) -> History:
    """build_z.run 의 앞부분과 같다. 날짜는 종목·대용 ETF 가 모두 있는 날에서 개장 지연일을 뺀다."""
    days = c.index.intersection(proxy_c.index).difference(late)
    c, o, v = c.loc[days], o.reindex(days), v.reindex(days)
    beta = beta_by_day.reindex(days).to_numpy(dtype=float)
    lo_s, cc_s = legs(c, o)
    lo_p, cc_p = legs(proxy_c.loc[days], proxy_o.reindex(days))
    eps = lo_s.values - beta[:, None] * lo_p.values
    ecc_p = cc_s.values - beta * cc_p.values
    ecc = cc_s.values - beta * idx_ret.reindex(days).to_numpy()
    jump = np.abs(cc_s.values) > JUMP
    excl = jump.copy()
    for k in range(1, JUMP_AFTER + 1):
        excl[k:] |= jump[:-k]
    bad = excl | (v.values <= VOL_MIN)
    return History(days=days, eps=eps, eps_b=np.where(bad[:, None], np.nan, eps), ecc=ecc,
                   base=np.where(bad, np.nan, ecc), base_p=np.where(bad, np.nan, ecc_p),
                   vol=v.values, beta=beta, open_=o.values)


@dataclass
class Baseline:
    center: np.ndarray     # 슬롯별 중앙값_120(ε)
    scale: np.ndarray      # 슬롯별 σ·√g (MAD 가 0 인 슬롯은 NaN)
    sigma: float           # 종가 기준선 1.4826·MAD
    daily_median: float
    n_daily: int           # σ 창 유효 일수
    n_window: int          # 120일 창 유효 일수 (15:30 슬롯 기준)


def baseline_at(h: History, i: int):
    """h.days[i] 를 판정하는 기준. i = len(h.days) 이면 데이터 다음 거래일 기준. 반환 (Baseline|None, 사유)."""
    if i < max(W_PROF, N_DAILY):
        return None, "short_history"
    bb = h.base[i - N_DAILY:i]
    bb = bb[~np.isnan(bb)]
    if len(bb) < MINV:
        return None, "few_daily"
    med = float(np.median(bb))
    sig = float(1.4826 * np.median(np.abs(bb - med)))
    if not sig > 0:
        return None, "zero_sigma"
    W = h.eps_b[i - W_PROF:i]
    nw = int(np.sum(~np.isnan(W[:, -1])))
    if nw < MIN_W_VALID:
        return None, "few_window"
    with np.errstate(all="ignore"), warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)      # 전부 NaN 인 슬롯
        mt = np.nanmedian(W, axis=0)
        madt = np.nanmedian(np.abs(W - mt), axis=0)
        bp = h.base_p[i - W_PROF:i]
        bp = bp[~np.isnan(bp)]
        madc = np.median(np.abs(bp - np.median(bp))) if len(bp) else np.nan
        if not madc > 0:
            return None, "zero_proxy_mad"
        scale = sig * np.sqrt((madt / madc) ** 2)
    scale = np.where(madt > 0, scale, np.nan)
    return Baseline(center=mt, scale=scale, sigma=sig, daily_median=med, n_daily=len(bb), n_window=nw), "ok"


# ---------------------------------------------------------------------------
# 장중 ε, z
# ---------------------------------------------------------------------------
def slot_closes(bars: pd.DataFrame, day) -> tuple[np.ndarray, float]:
    """그날 5분봉 → (슬롯별 종가 77개, 09:00 봉 시가). 봉이 없는 슬롯은 NaN."""
    if bars is None or len(bars) == 0:
        return np.full(len(SLOTS), np.nan), np.nan
    b = bars[["ts", "open", "close"]].copy()
    b["ts"] = pd.to_datetime(b["ts"])
    b = b[b.ts.dt.normalize() == pd.Timestamp(day).normalize()]
    b["hm"] = b.ts.dt.strftime("%H:%M")
    b = b[b.hm.isin(SLOTS)].sort_values("ts")
    last = b.groupby("hm").close.last()
    closes = last.reindex(SLOTS).to_numpy(dtype=float)
    o = b.loc[b.hm == "09:00", "open"]
    return closes, (float(o.iloc[-1]) if len(o) else np.nan)


def cum_log(closes: np.ndarray, open_: float) -> np.ndarray:
    """시가 대비 누적 log 수익률. 체결 없는 슬롯은 직전 종가로 채운다 (build_z 의 ffill 과 같다)."""
    cf = pd.Series(closes, dtype=float).ffill().to_numpy()
    with np.errstate(all="ignore"):
        return np.log(cf) - np.log(open_)


def intraday_z(closes, open_, proxy_closes, proxy_open, beta, center, scale):
    """(z, ε, 종목 누적수익률, 대용 누적수익률) 슬롯별 배열."""
    lo_s = cum_log(closes, open_)
    lo_p = cum_log(proxy_closes, proxy_open)
    eps = lo_s - beta * lo_p
    with np.errstate(all="ignore"):
        z = (eps - center) / scale
    return z, eps, lo_s, lo_p


# ---------------------------------------------------------------------------
# 기준값 k
# ---------------------------------------------------------------------------
@dataclass
class Thresholds:
    buckets: dict          # 이름 → [첫 슬롯, 끝 슬롯]
    k_by_group: dict       # 규모군 → {구간: k}
    k_all: dict            # 미분류 종목
    budget_k_on: float
    tick_floor_m: float
    raw: dict = field(repr=False, default_factory=dict)

    @classmethod
    def from_dict(cls, d: dict) -> "Thresholds":
        t = cls(buckets={n: list(v) for n, v in d["buckets"].items()}, k_by_group=d["k_by_size_group"],
                k_all=d["k_all"], budget_k_on=float(d["budget_close_k_on"]),
                tick_floor_m=float(d.get("tick_floor_m", 0.0)), raw=d)
        t.validate()
        return t

    @classmethod
    def load(cls, path) -> "Thresholds":
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))

    def validate(self):
        if self.tick_floor_m != 0:
            raise ValueError("호가 하한(m>0)은 운영판에서 지원하지 않는다 (2026-12-07 채택 m=0)")
        covered = []
        for a, b in self.buckets.values():
            covered += SLOTS[SLOT_INDEX[a]:SLOT_INDEX[b] + 1]
        if covered != SLOTS:
            raise ValueError("시간대 구간이 77개 슬롯을 순서대로 빈틈없이 덮지 않는다")
        for g in GROUPS:
            if set(self.k_by_group[g]) != set(self.buckets):
                raise ValueError(f"{g} 의 구간 k 가 구간 목록과 다르다")
        if set(self.k_all) != set(self.buckets):
            raise ValueError("k_all 구간이 구간 목록과 다르다")

    def bucket_of(self, slot: str) -> str:
        j = SLOT_INDEX[slot]
        for n, (a, b) in self.buckets.items():
            if SLOT_INDEX[a] <= j <= SLOT_INDEX[b]:
                return n
        raise KeyError(slot)

    def k(self, group: str, slot: str) -> float:
        table = self.k_by_group.get(group, self.k_all)
        return float(table[self.bucket_of(slot)])

    def k_vector(self, group: str) -> np.ndarray:
        return np.array([self.k(group, s) for s in SLOTS])

    def rows(self):
        """(규모군, 구간, 첫 슬롯, 끝 슬롯, k) — Supabase 에 올리는 행."""
        out = []
        for g, table in list(self.k_by_group.items()) + [(UNGROUPED, self.k_all)]:
            for n, (a, b) in self.buckets.items():
                out.append((g, n, a, b, float(table[n])))
        return out

    @property
    def param_version(self) -> str:
        core = {"buckets": self.buckets, "k_by_size_group": self.k_by_group, "k_all": self.k_all}
        h = hashlib.sha256(json.dumps(core, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:8]
        return (f"intraday-v4b-beta250d-N{N_DAILY}-W{W_PROF}-budget{self.budget_k_on:g}"
                f"-m{self.tick_floor_m:g}-{h}")


# ---------------------------------------------------------------------------
# 하루 판정 상태 (방향별 하루 1회)
# ---------------------------------------------------------------------------
@dataclass
class StockBaseline:
    code: str
    size_group: str
    proxy: str
    beta: float
    center: np.ndarray
    scale: np.ndarray
    instrument_id: str | None = None
    n_window: int | None = None

    @classmethod
    def from_row(cls, r, instrument_id=None) -> "StockBaseline":
        """nightly_baseline 출력 행 (로컬 parquet) → StockBaseline."""
        return cls(code=r.code, size_group=r.size_group, proxy=r.proxy, beta=float(r.beta),
                   center=np.array([np.nan if x is None else x for x in r.center], dtype=float),
                   scale=np.array([np.nan if x is None else x for x in r.scale], dtype=float),
                   instrument_id=instrument_id, n_window=int(r.n_window))


class DayJudge:
    """한 거래일 판정. 슬롯마다 한 번씩만 본다. 늦게 돈 회차는 밀린 슬롯을 순서대로 본다."""

    def __init__(self, day, baselines: dict, th: Thresholds):
        self.day = pd.Timestamp(day).normalize()
        self.base = baselines
        self.th = th
        self.kvec = {g: th.k_vector(g) for g in GROUPS + [UNGROUPED]}
        self.done = {c: -1 for c in baselines}     # 마지막으로 본 슬롯 번호
        self.fired = {c: {} for c in baselines}    # 방향(+1/−1) → 알림 슬롯
        self.hold = {}                             # 종목 → 보류 사유 (그날 판정 안 함)

    def state(self) -> dict:
        return {"day": str(self.day.date()), "done": self.done,
                "fired": {c: {str(s): v for s, v in f.items()} for c, f in self.fired.items() if f},
                "hold": self.hold}

    def restore(self, st: dict):
        if st.get("day") != str(self.day.date()):
            return
        for c, j in st.get("done", {}).items():
            if c in self.done:
                self.done[c] = int(j)
        for c, f in st.get("fired", {}).items():
            if c in self.fired:
                self.fired[c] = {int(s): v for s, v in f.items()}
        self.hold.update(st.get("hold", {}))

    def evaluate(self, code, closes, open_, proxy_closes, proxy_open, cutoff: int):
        """슬롯 done+1 .. cutoff 를 본다. 반환 (알림 목록, z 기록 목록)."""
        alerts, log = [], []
        if code in self.hold or cutoff <= self.done[code]:
            return alerts, log
        b = self.base[code]
        if not (open_ > 0):
            if cutoff >= SLOT_INDEX["09:00"]:
                self.hold[code] = "no_open_bar"    # 09:00 봉이 없으면 시가가 없다 (기준 계산과 같은 규칙)
            return alerts, log
        z, eps, lo_s, lo_p = intraday_z(closes, open_, proxy_closes, proxy_open, b.beta, b.center, b.scale)
        k = self.kvec.get(b.size_group, self.kvec[UNGROUPED])
        for j in range(self.done[code] + 1, cutoff + 1):
            log.append((code, SLOTS[j], z[j], eps[j]))
            if not np.isfinite(z[j]):
                continue
            for s in (1, -1):
                if s in self.fired[code]:
                    continue
                if s * z[j] >= k[j]:
                    self.fired[code][s] = SLOTS[j]
                    alerts.append({
                        "code": code, "slot": SLOTS[j], "bucket": self.th.bucket_of(SLOTS[j]),
                        "direction": "up" if s > 0 else "down", "z": float(z[j]), "k": float(k[j]),
                        "excess_return": float(eps[j]), "stock_return": float(lo_s[j]),
                        "raw_return": float(np.expm1(lo_s[j])), "index_return": float(lo_p[j]),
                        "index_code": b.proxy, "beta": float(b.beta), "center": float(b.center[j]),
                        "scale": float(b.scale[j]), "size_group": b.size_group,
                        "instrument_id": b.instrument_id, "n_window": b.n_window})
        self.done[code] = cutoff
        return alerts, log


def completed_cutoff(now: pd.Timestamp, day, lag_sec: float) -> int:
    """now 기준으로 끝난 마지막 슬롯 번호 (−1 이면 아직 없음). 봉 끝 = 라벨 + 5분, 그 뒤 lag 초를 기다린다."""
    day = pd.Timestamp(day).normalize()
    if now.normalize() > day:
        return len(SLOTS) - 1
    j = -1
    for i, s in enumerate(SLOTS):
        end = day + pd.Timedelta(hours=int(s[:2]), minutes=int(s[3:]) + 5) + pd.Timedelta(seconds=lag_sec)
        if now >= end:
            j = i
    return j


def slot_due_time(day, j: int, lag_sec: float) -> pd.Timestamp:
    s = SLOTS[j]
    return pd.Timestamp(day).normalize() + pd.Timedelta(hours=int(s[:2]), minutes=int(s[3:]) + 5, seconds=lag_sec)


# ---------------------------------------------------------------------------
# 유니버스와 규모군
# ---------------------------------------------------------------------------
def size_groups(root) -> pd.Series:
    L = pd.read_csv(Path(root) / "stock_list_full_kiwoom.csv", dtype=str, encoding="utf-8-sig")
    g = L.set_index("code")["upSizeName"]
    return g.where(g.isin(GROUPS), UNGROUPED)


def default_universe(root, market_code: str = "0") -> list[str]:
    """검증 표본과 같은 규칙: 코스피 보통주 (ETF·ETN·스팩·리츠·인프라펀드·기본 제외 종목 빼고), 5분봉 파일 있는 종목.

    2026-12-07 기준 prototype/codes.txt 의 코스피 791종목과 같다. 코스닥은 규모 경계가 달라 따로 보정할 때까지 뺀다.
    """
    F = pd.read_csv(Path(root) / "stock_universe_flags.csv", dtype=str, encoding="utf-8-sig")
    t = lambda s: s.fillna("").str.strip().str.lower().isin(["true", "1", "y"])  # noqa: E731
    keep = (F.market_code == market_code) & ~t(F.etf_etn) & ~t(F.spac) & ~t(F.fund_other) & ~t(F.excluded_default)
    keep &= F.code.str[-1] == "0"                                        # 보통주 (우선주 5·7·9·K 등 제외)
    have = {p.stem for p in (Path(root) / "hist_min5" / "NONE").glob("*.parquet")}
    return sorted(c for c in F.code[keep] if c in have)
