"""슬롯별 시간 창과 지금 열린 세션.

한 번의 브리핑은 세 시각으로 정해진다.
  cutoff_at   — 이 시각까지 알 수 있었던 것만 쓴다 (보통 지금)
  events_from — 공시·뉴스를 어디서부터 볼지. 아침은 전 거래일 장마감(15:30)부터
  schedule_to — 일정을 어디까지 안내할지

세션 이름은 LLM 이 정하지 않는다. 22:30 KST 는 미국 서머타임 중엔 정규장 개장 직후지만
겨울(11월 첫 일요일 ~ 3월 둘째 일요일)엔 아직 프리마켓이다. 그래서 코드가 계산해 알려 준다.
국내 휴장일은 app/data/krx_holidays.json 으로 본다 (market_calendar). 미국 공휴일은 아직 보지 않는다.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from ..market_calendar import is_trading_day, prev_trading_day

KST = ZoneInfo("Asia/Seoul")
NY = ZoneInfo("America/New_York")

SESSION_KO = {"pre": "프리마켓", "regular": "정규장", "after": "시간외", "closed": "휴장"}

# slot → (공시·뉴스 시작 규칙, 일정 끝 규칙)
WINDOWS = {
    "morning": ("prev_kr_close", "today_end"),
    "lunch": ("today_0800", "today_end"),
    "close": ("today_0800", "tomorrow_0900"),
    "night": ("today_1530", "tomorrow_1800"),
    "weekend": ("prev_kr_close", "plus_7d"),
}


@dataclass(frozen=True)
class Window:
    slot: str
    cutoff_at: datetime
    events_from: datetime
    schedule_to: datetime
    kr_session: str
    us_session: str

    @property
    def day(self) -> date:
        return self.cutoff_at.date()


def us_session_at(ts: datetime) -> str:
    """미국 주식 세션 (공휴일 무시). pre 04:00–09:30, regular 09:30–16:00, after 16:00–20:00 ET."""
    ny = ts.astimezone(NY)
    if ny.weekday() >= 5:
        return "closed"
    t = ny.time()
    if time(4) <= t < time(9, 30):
        return "pre"
    if time(9, 30) <= t < time(16):
        return "regular"
    if time(16) <= t < time(20):
        return "after"
    return "closed"


def kr_session_at(ts: datetime) -> str:
    """국내 주식 세션. 장전 08:30–09:00, 정규장 09:00–15:30, 시간외 15:30–18:00. 주말·휴장일은 closed."""
    k = ts.astimezone(KST)
    if not is_trading_day(k.date()):
        return "closed"
    t = k.time()
    if time(8, 30) <= t < time(9):
        return "pre"
    if time(9) <= t < time(15, 30):
        return "regular"
    if time(15, 30) <= t < time(18):
        return "after"
    return "closed"


def previous_kr_close(ts: datetime) -> datetime:
    """ts 이전의 가장 최근 거래일 15:30 KST (주말·휴장일을 건너뛴다)."""
    k = ts.astimezone(KST)
    cand = datetime.combine(k.date(), time(15, 30), KST)
    if is_trading_day(k.date()) and cand < k:
        return cand
    return datetime.combine(prev_trading_day(k.date()), time(15, 30), KST)


def previous_us_session_date(ts: datetime) -> date:
    """ts 시점에 '끝난' 가장 최근 미국 정규장 날짜 (뉴욕 날짜, 공휴일 무시)."""
    ny = ts.astimezone(NY)
    d = ny.date() if ny.time() >= time(16) else ny.date() - timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def _at(d: date, hh: int, mm: int) -> datetime:
    return datetime.combine(d, time(hh, mm), KST)


def build_window(slot: str, now: datetime) -> Window:
    if now.tzinfo is None:
        raise ValueError("now 에 시간대가 없습니다")
    now = now.astimezone(KST)
    since_rule, until_rule = WINDOWS[slot]
    d = now.date()
    since = {
        "prev_kr_close": lambda: previous_kr_close(now),
        "today_0800": lambda: _at(d, 8, 0),
        "today_1530": lambda: _at(d, 15, 30),
    }[since_rule]()
    until = {
        "today_end": lambda: _at(d, 23, 59),
        "tomorrow_0900": lambda: _at(d + timedelta(days=1), 9, 0),
        "tomorrow_1800": lambda: _at(d + timedelta(days=1), 18, 0),
        "plus_7d": lambda: _at(d + timedelta(days=7), 23, 59),
    }[until_rule]()
    return Window(slot, now, min(since, now), until, kr_session_at(now), us_session_at(now))
