"""브리핑 슬롯과 시간 창.

한 번의 브리핑은 세 개의 시각으로 정해진다.

* ``cutoff_at``   — 이 시각까지 **알 수 있었던** 것만 쓴다. 보통 실행 시각이다.
* ``events_from`` — 사건·공시를 어디서부터 볼지. 슬롯마다 다르다 (아침은 전 거래일 장마감부터).
* ``schedule_to`` — 예정 일정을 어디까지 안내할지.

세션 이름(정규장·프리마켓 등)은 LLM 이 쓰지 않는다. 시세 행의 ``as_of`` 와 ``session``
에서 코드가 정한다. 예: 22:30 KST 는 미국 서머타임 중이면 정규장 개장 직후지만,
겨울(11월 첫 일요일 ~ 3월 둘째 일요일)에는 **아직 프리마켓**이다.
그래서 "취침 전 = 정규장 초반" 이라고 프롬프트에 박아 두면 겨울 내내 틀린다.

국내 휴장일은 `krx_calendar` (데이터팀 `shared/universe/holidays.json`) 로 본다 (2026-12-08).
전 거래일 장마감 = "직전 거래일 15:30". 연휴 다음 날 아침에도 연휴 전 마지막 장마감부터 사건을 본다.
연말 휴장일(12/31 등)은 증시만 쉬고 DART 는 열어서, 그날 공시가 다음 거래일 아침 창에 들어온다.
미국 공휴일은 아직 보지 않는다 (README 남은 일).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from . import krx_calendar

KST = ZoneInfo("Asia/Seoul")
NY = ZoneInfo("America/New_York")

SLOTS = ("morning", "midday", "close", "night")

SESSION_KO = {
    "pre": "프리마켓",
    "regular": "정규장",
    "after": "시간외",
    "close": "종가",
    "overnight": "주간거래",   # 한국 낮에 키움에서 거래되는 미국 주식 (미국 기준 야간). 선물은 이제 안 받는다

    "closed": "휴장",
}


@dataclass(frozen=True)
class BriefingWindow:
    slot: str
    cutoff_at: datetime          # KST aware
    events_from: datetime        # KST aware
    schedule_to: datetime        # KST aware
    us_session: str              # 마감시각의 미국 세션
    kr_session: str              # 마감시각의 국내 세션

    @property
    def briefing_date(self) -> date:
        return self.cutoff_at.astimezone(KST).date()


def to_kst(ts: datetime) -> datetime:
    if ts.tzinfo is None:
        raise ValueError("시각에 시간대가 없습니다. KST 로 해석할지 명시하세요.")
    return ts.astimezone(KST)


def us_session_at(ts: datetime) -> str:
    """미국 주식 세션 (공휴일 무시). pre 04:00–09:30, regular 09:30–16:00, after 16:00–20:00 ET."""
    ny = ts.astimezone(NY)
    if ny.weekday() >= 5:
        return "closed"
    t = ny.time()
    if time(4, 0) <= t < time(9, 30):
        return "pre"
    if time(9, 30) <= t < time(16, 0):
        return "regular"
    if time(16, 0) <= t < time(20, 0):
        return "after"
    return "closed"


def kr_session_at(ts: datetime) -> str:
    """국내 주식 세션. 정규장 09:00–15:30, 시간외 15:40–18:00, 장전 08:30–09:00. 휴장일은 closed."""
    k = ts.astimezone(KST)
    if not krx_calendar.is_trading_day(k.date()):
        return "closed"
    t = k.time()
    if time(8, 30) <= t < time(9, 0):
        return "pre"
    if time(9, 0) <= t < time(15, 30):
        return "regular"
    if time(15, 30) <= t < time(18, 0):
        return "after"
    return "closed"


def previous_kr_close(ts: datetime) -> datetime:
    """ts 이전의 가장 최근 거래일 15:30 KST (휴장일 건너뜀)."""
    k = to_kst(ts)
    day = k.date()
    if krx_calendar.is_trading_day(day) and datetime.combine(day, time(15, 30), KST) < k:
        return datetime.combine(day, time(15, 30), KST)
    return datetime.combine(krx_calendar.previous_trading_day(day), time(15, 30), KST)


def _at(day: date, hh: int, mm: int) -> datetime:
    return datetime.combine(day, time(hh, mm), KST)


def events_from_rule(rule: str, cutoff: datetime) -> datetime:
    day = to_kst(cutoff).date()
    if rule == "prev_kr_close":
        return previous_kr_close(cutoff)
    if rule == "today_0800":
        return _at(day, 8, 0)
    if rule == "today_1530":
        return _at(day, 15, 30)
    raise ValueError(f"알 수 없는 events_since 규칙: {rule}")


def schedule_to_rule(rule: str, cutoff: datetime) -> datetime:
    day = to_kst(cutoff).date()
    if rule == "today_end":
        return _at(day, 23, 59)
    if rule == "tomorrow_0900":
        return _at(day + timedelta(days=1), 9, 0)
    if rule == "tomorrow_1800":
        return _at(day + timedelta(days=1), 18, 0)
    raise ValueError(f"알 수 없는 schedule_until 규칙: {rule}")


def build_window(slot: str, cutoff_at: datetime, slot_cfg: dict) -> BriefingWindow:
    if slot not in SLOTS:
        raise ValueError(f"slot 은 {SLOTS} 중 하나여야 합니다: {slot}")
    cutoff = to_kst(cutoff_at)
    return BriefingWindow(
        slot=slot,
        cutoff_at=cutoff,
        events_from=events_from_rule(slot_cfg["events_since"], cutoff),
        schedule_to=schedule_to_rule(slot_cfg["schedule_until"], cutoff),
        us_session=us_session_at(cutoff),
        kr_session=kr_session_at(cutoff),
    )


def slot_for_local_time(t: time) -> str:
    """앱 알람 시각(user_settings.data.weekday_alarms)을 슬롯 종류로 바꾼다.

    알람 시각은 사용자가 고르지만, 무엇을 담을지는 시장 구조가 정한다.
    05:00–10:00 아침 / 10:00–15:30 점심(장중) / 15:30–20:00 장마감 / 그 외 취침 전.
    """
    if time(5, 0) <= t < time(10, 0):
        return "morning"
    if time(10, 0) <= t < time(15, 30):
        return "midday"
    if time(15, 30) <= t < time(20, 0):
        return "close"
    return "night"
