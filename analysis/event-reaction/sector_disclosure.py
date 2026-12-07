"""섹터 반응 측정에서 **섹터 구성 종목의 공시**를 중복 사건으로 본다.

거시 발표만 겹침으로 보면, 같은 날 섹터 대형주가 실적을 내도 섹터 지수 반응이
그 공시 때문인지 발표 때문인지 구분되지 않는다. 그래서 섹터별 일자 노출도를 만든다.

    노출도[d] = Σ (구성 종목 i 가 d 에 주가영향 공시를 낸 경우의 가중치) ÷ Σ (구성 종목 i 의 가중치)

    가중치  = 사전 60거래일 평균 거래대금 (d 이전 자료만 씀, 최소 20일)
             시가총액은 과거 시점 값이 로컬에 없어 쓰지 않는다. 현재 시가총액은 민감도 분석용이다.
    구성    = 현재 업종 분류 (ka10099 upName). 과거 편입·편출 이력은 없다.
    공시    = DART 공시 목록 + DART 웹 시장 공개 시각 (접수번호로 연결, dart_web_time).
              15:30 전에 게시되면 그 거래일, 그 뒤이거나 시각이 없으면 다음 거래일에 반영한다.
              휴장일 게시는 다음 거래일로 옮긴다.

    어떤 날이라도 노출도가 임계값(잠정 10%) 이상이면 그 날은 겹침이다.
    사건 구간 [i, i+h-1] 안에 겹침일이 하나라도 있으면 그 사건은 단독이 아니다.
    대조군 비교일도 같은 날을 피한다.

유형 키워드(정정 제외, 기준일 제외)는 2026-12-06 KIND↔DART 공시 대조에서 정했다.
"""
from __future__ import annotations

import re

import numpy as np
import pandas as pd

RULE_VERSION = "sector-disclosure-overlap-v1"

#: 잠정 임계값 20%. 과거 사건 수익률 분산으로 정하는 검증을 아직 하지 않았다 (README 참조).
SHARE_THRESHOLD = 0.20
WEIGHT_WINDOW = 60      # 사전 거래일 수
WEIGHT_MIN = 20         # 이보다 적으면 가중치 없음 (상장 직후 종목)

#: 주가 영향 유형. 보고서명에서 공백을 뺀 뒤 부분 문자열로 본다.
INCLUDE_KEYWORDS = (
    "공급계약",
    "증자결정", "감자결정",
    "배당결정",
    "자기주식취득", "자기주식처분", "자기주식신탁",
    "영업(잠정)실적", "결산실적공시예고",
)
#: 영업실적 계열은 '전망'을 뺀다 (전망은 실적 자체가 아니다).
RESULT_KEYWORD = "영업실적"
RESULT_EXCLUDE = ("전망",)
#: 정정과 주주명부폐쇄(기준일)는 빼고 본다.
EXCLUDE_KEYWORDS = ("정정", "주주명부폐쇄", "기준일설정")


def _normalize(report_name: str) -> str:
    return re.sub(r"\s+", "", str(report_name or ""))


def is_price_impact_report(report_name: str) -> bool:
    """주가 영향 유형 공시인가. 정정·기준일은 False."""
    name = _normalize(report_name)
    if any(k in name for k in EXCLUDE_KEYWORDS):
        return False
    if any(k in name for k in INCLUDE_KEYWORDS):
        return True
    if RESULT_KEYWORD in name and not any(k in name for k in RESULT_EXCLUDE):
        return True
    return False


def map_to_trading_day(dates: pd.Series, calendar: pd.DatetimeIndex) -> pd.Series:
    """공시일을 거래일 캘린더에 옮긴다. 휴장일이면 다음 거래일. 캘린더 밖이면 버린다."""
    values = pd.to_datetime(dates).to_numpy()
    positions = calendar.searchsorted(values, side="left")
    valid = positions < len(calendar)
    out = pd.Series(pd.NaT, index=dates.index)
    out[valid] = calendar[positions[valid]]
    return out


#: 장 마감 시각. 이 전에 난 공시는 당일 주가에 반영되고, 그 뒤이거나 시각을 모르면 다음 거래일에 반영된다.
MARKET_CLOSE = "15:30"


def next_trading_day(dates: pd.Series, calendar: pd.DatetimeIndex) -> pd.Series:
    """공시일 '다음' 거래일. 공시일 자체가 거래일이어도 그 다음 날을 준다. 캘린더 밖이면 NaT."""
    values = pd.to_datetime(dates).to_numpy()
    positions = calendar.searchsorted(values, side="right")
    valid = positions < len(calendar)
    out = pd.Series(pd.NaT, index=dates.index)
    out[valid] = calendar[positions[valid]]
    return out


def effective_trading_day(raw: pd.DataFrame, calendar: pd.DatetimeIndex) -> pd.Series:
    """DART 공시 한 건의 주가 반영 거래일.

    raw: disc_date (접수일, Timestamp), disclosed_at (DART 웹 시장 공개 시각, Timestamp 또는 NaT) 열.
    게시 시각이 15:30 전이면 게시일의 거래일(휴장일이면 다음 거래일), 15:30 이후면 게시일 다음 거래일.
    시각이 없으면 접수일 다음 거래일 (보수적). 전날 저녁 접수분은 다음 날 07:30 게시라 그날 반영된다.
    """
    raw = raw.reset_index(drop=True)
    at = pd.to_datetime(raw["disclosed_at"]) if "disclosed_at" in raw else pd.Series(pd.NaT, index=raw.index)
    has_time = at.notna()
    before_close = has_time & (at.dt.strftime("%H:%M") < MARKET_CLOSE)
    posted = at.dt.normalize().where(has_time, raw["disc_date"])
    same_day = map_to_trading_day(posted, calendar)
    next_day = next_trading_day(posted, calendar)
    return same_day.where(before_close, next_day)


def disclosing_matrix(raw: pd.DataFrame, times: pd.DataFrame, calendar: pd.DatetimeIndex, universe: list[str]):
    """(행=거래일, 열=종목) 공시 여부 행렬과, 반영 거래일을 붙인 raw 를 돌려준다.

    raw:   rcept_no, stock_code, rcept_dt (YYYYMMDD 문자열), report_nm. 주가 영향 유형으로 이미 거른 행.
    times: rcept_no, disclosed_at (DART 웹 시장 공개 시각). 접수번호로 붙인다.
    """
    raw = raw.copy().reset_index(drop=True)
    raw["disc_date"] = pd.to_datetime(raw["rcept_dt"], format="%Y%m%d")
    raw = raw.merge(times[["rcept_no", "disclosed_at"]].drop_duplicates("rcept_no"), on="rcept_no", how="left")
    raw["date"] = effective_trading_day(raw, calendar)
    raw = raw.dropna(subset=["date"])
    matrix = pd.DataFrame(False, index=calendar, columns=universe)
    for code, date in zip(raw["stock_code"], raw["date"]):
        if code in matrix.columns:
            matrix.at[date, code] = True
    return matrix, raw


def build_weights(prices: dict[str, pd.DataFrame], calendar: pd.DatetimeIndex) -> pd.DataFrame:
    """종목별 사전 평균 거래대금. 행=거래일, 열=종목코드.

    prices[code] 는 hist_daily 파일 하나 (date, amount_mil 컬럼).
    d 의 가중치는 d-1 까지 자료로만 계산한다 (미래 정보 없음).
    """
    columns = {}
    for code, frame in prices.items():
        series = frame.set_index(pd.DatetimeIndex(frame["date"]))["amount_mil"].astype(float)
        series = series.reindex(calendar)
        prior = series.shift(1).rolling(WEIGHT_WINDOW, min_periods=WEIGHT_MIN).mean()
        columns[code] = prior
    return pd.DataFrame(columns, index=calendar)


def daily_share(members: list[str], weights: pd.DataFrame,
                disclosing: pd.DataFrame) -> pd.Series:
    """한 섹터의 일자별 노출도.

    members:    구성 종목 코드 목록
    weights:    build_weights 결과 (열에 구성 종목이 있어야 한다)
    disclosing: 행=거래일, 열=종목코드, 값=True 는 그날 주가영향 공시가 있다
    """
    cols = [c for c in members if c in weights.columns]
    if not cols:
        return pd.Series(np.nan, index=weights.index)
    w = weights[cols]
    d = disclosing.reindex(index=weights.index, columns=cols, fill_value=False).astype(bool)
    total = w.sum(axis=1, min_count=1)
    hit = (w.where(d, 0.0)).sum(axis=1)
    share = hit / total.where(total > 0)
    return share


def disclosure_masks(share: pd.Series, threshold: float = SHARE_THRESHOLD):
    """(겹침 날, 모르는 날) 두 개의 bool 배열.

    겹침 날: 노출도가 임계값 이상.
    모르는 날: 노출도를 계산하지 못함 (가중치 없음, 구성 종목 0).
    사건 판정은 두 가지 모두를 겹침으로 본다. 대조군 제외는 겹침 날만 쓴다.
    """
    flagged = (share >= threshold).fillna(False).to_numpy(dtype=bool)
    unknown = share.isna().to_numpy(dtype=bool)
    return flagged, unknown


def window_overlaps(flags: np.ndarray, first: int, horizon: int) -> bool:
    """사건 구간 [first, first+horizon-1] 에 겹침일이 있는가."""
    return bool(flags[first:first + horizon].any())


def isolated_for_cohort(macro_isolated: bool, disclosure_overlap: bool) -> bool:
    """`without_macro_and_disclosure_in_window` 코호트의 단독 판정."""
    return bool(macro_isolated) and not disclosure_overlap
