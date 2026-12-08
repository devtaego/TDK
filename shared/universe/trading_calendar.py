"""거래일 캘린더.

두 가지를 구분한다.

* **거래일(trading day)** — 시장이 실제로 열린 날. 수익률, 이상치 판정, 반응 분석 등
  **계산**에는 거래일만 쓴다. 주말과 공휴일은 계산에서 빠진다.
* **발송일(delivery day)** — 알림을 보낼 수 있는 날. 주말과 공휴일을 포함한 모든 날이다.
  주말에도 뉴스는 나오고 일정 안내는 가야 하므로 여기는 달력 전체를 쓴다.

과거 거래일은 지수 일봉에 행이 있는 날로 판정한다 (코스피 001 / 코스닥 101).
**현재 쓰이는 것은 과거와 당일뿐이다.** 미래 거래일을 쓰는 곳이 없다.
미래 날짜를 묻는 경로는 남겨 두었지만(평일 - 공휴일), `holidays.json` 의 covered_through 까지만 답하고
그 뒤는 FutureDateUnknown 으로 거절한다. 틀린 답을 내놓지 않기 위해서다.
holidays.json 은 2026-12-08 채웠다 (흐름 7 이 씀). 매년 12월 거래소 휴장일 공고 후 갱신한다.

사용:
    cal = TradingCalendar.from_index_parquet(Path(os.environ["AIR_DATA_ROOT"]) / "index_daily")
    cal.previous_trading_day("2026-12-08")      -> Timestamp('2026-12-05')
    cal.first_tradable_after("2026-12-05 18:00") -> Timestamp('2026-12-08')
"""
from __future__ import annotations

import json
from datetime import time
from pathlib import Path

import pandas as pd

#: 정규장 마감. 이 시각 이후 공개된 자료는 당일 시장이 반응할 수 없다.
MARKET_CLOSE = time(15, 30)


class FutureDateUnknown(LookupError):
    """공휴일 목록이 덮지 못하는 미래 날짜를 물었을 때."""


class TradingCalendar:
    def __init__(self, trading_days, holidays=(), holidays_through=None):
        self._days = pd.DatetimeIndex(sorted(set(pd.to_datetime(list(trading_days))))).normalize()
        self._holidays = set(pd.to_datetime(list(holidays)).normalize())
        self._last_observed = self._days.max() if len(self._days) else None
        self._holidays_through = pd.Timestamp(holidays_through).normalize() if holidays_through else None

    # ---------- 만들기 ----------
    @classmethod
    def from_index_parquet(cls, index_dir, codes=("001", "101"), holidays_file=None):
        """지수 일봉 parquet에서 과거 거래일을 읽는다. 두 시장 중 하나라도 열렸으면 거래일로 본다."""
        index_dir = Path(index_dir)
        days: set = set()
        for code in codes:
            path = index_dir / f"{code}.parquet"
            if not path.exists():
                continue
            days |= set(pd.to_datetime(pd.read_parquet(path, columns=["date"])["date"]).dt.normalize())
        if not days:
            raise FileNotFoundError(f"지수 일봉을 찾지 못했습니다: {index_dir}")
        holidays, through = cls._load_holidays(holidays_file or Path(__file__).with_name("holidays.json"))
        return cls(days, holidays, through)

    @staticmethod
    def _load_holidays(path):
        path = Path(path)
        if not path.exists():
            return (), None
        payload = json.loads(path.read_text(encoding="utf-8"))
        return payload.get("holidays", ()), payload.get("covered_through")

    # ---------- 판정 ----------
    def is_trading_day(self, d) -> bool:
        """거래일인가. 과거는 실제 데이터로, 미래는 '평일이고 공휴일이 아니면' 으로 답한다."""
        d = pd.Timestamp(d).normalize()
        if self._last_observed is not None and d <= self._last_observed:
            return d in self._days
        self._require_future_coverage(d)
        return d.weekday() < 5 and d not in self._holidays

    def _require_future_coverage(self, d):
        if self._holidays_through is None or d > self._holidays_through:
            raise FutureDateUnknown(
                f"{d.date()} 는 공휴일 목록이 덮지 못합니다. "
                f"holidays.json 을 거래소 휴장일 공고로 갱신하세요 "
                f"(현재 {self._holidays_through.date() if self._holidays_through is not None else '없음'} 까지).")

    # ---------- 이동 ----------
    def previous_trading_day(self, d):
        """d 직전 거래일. d 자신은 포함하지 않는다."""
        d = pd.Timestamp(d).normalize()
        prior = self._days[self._days < d]
        if len(prior):
            return prior[-1]
        raise LookupError(f"{d.date()} 이전 거래일이 데이터에 없습니다.")

    def next_trading_day(self, d):
        """d 다음 거래일. d 자신은 포함하지 않는다."""
        d = pd.Timestamp(d).normalize()
        later = self._days[self._days > d]
        if len(later):
            return later[0]
        step = d
        for _ in range(400):
            step = step + pd.Timedelta(days=1)
            if self.is_trading_day(step):
                return step
        raise LookupError(f"{d.date()} 다음 거래일을 찾지 못했습니다.")

    def shift(self, d, n: int):
        """거래일 기준으로 n칸 옮긴다. n<0 이면 과거로."""
        step = pd.Timestamp(d).normalize()
        for _ in range(abs(n)):
            step = self.next_trading_day(step) if n > 0 else self.previous_trading_day(step)
        return step

    def sessions_between(self, start, end):
        """start 다음 거래일부터 end 까지의 거래일 목록 (양끝 중 end 포함)."""
        start, end = pd.Timestamp(start).normalize(), pd.Timestamp(end).normalize()
        return self._days[(self._days > start) & (self._days <= end)]

    # ---------- 발표 → 반응 ----------
    def first_tradable_after(self, when, close=MARKET_CLOSE):
        """공개 시각 이후 시장이 처음 반응할 수 있는 거래일.

        장중(마감 전) 공개면 그날, 마감 후면 다음 거래일. 휴장일 공개면 다음 거래일.
        예) 금요일 18:00 공개 -> 월요일. 월요일이 휴장이면 화요일.
        """
        ts = pd.Timestamp(when)
        day = ts.normalize()
        has_clock = not (ts.hour == 0 and ts.minute == 0 and ts.second == 0)
        if self.is_trading_day(day) and (not has_clock or ts.time() < close):
            return day
        return self.next_trading_day(day)

    # ---------- 알림 ----------
    @staticmethod
    def is_delivery_day(d) -> bool:
        """알림은 주말·공휴일에도 보낸다. 항상 True.

        이 함수는 '발송은 달력 전체를 쓴다'를 코드에 남겨 두기 위한 것이다.
        조용한 시간대나 사용자별 수신 설정은 알림 쪽(notification_preferences)에서 따로 본다.
        """
        pd.Timestamp(d)  # 형식 검증만 한다
        return True

    @staticmethod
    def notify_day_before(scheduled_day):
        """예정일의 D-1 알림을 보낼 날. **달력상 하루 전**이다.

        예정일이 월요일이면 일요일에 보낸다. 알림 발송은 주말·공휴일에도 되므로
        '내일 있습니다'를 글자 그대로 하루 전에 보내는 쪽이 기억에 남는다.
        금요일에 보내면 3일 전이라 잊히기 쉽다.

        장 마감 전에 조치해야 하는 알림은 notify_day_before 가 아니라
        last_session_before 를 쓴다.
        """
        return pd.Timestamp(scheduled_day).normalize() - pd.Timedelta(days=1)

    def last_session_before(self, scheduled_day):
        """예정일 전에 **시장에서 조치할 수 있는 마지막 거래일**.

        "결정 전에 포지션을 정리하려면 이 날까지"처럼 거래가 필요한 안내에 쓴다.
        예정일이 월요일이면 금요일이다. 단순한 D-1 알림에는 쓰지 않는다.
        """
        return self.previous_trading_day(scheduled_day)

    def __len__(self):
        return len(self._days)

    @property
    def last_observed(self):
        return self._last_observed
