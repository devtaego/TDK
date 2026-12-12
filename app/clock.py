"""시각 기준. 테스트가 시각을 고정할 수 있게 한곳에 둔다 (tests/fixtures.py 가 now_kst 를 바꿔 끼운다)."""
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

from .market_calendar import is_trading_day, prev_trading_day  # noqa: F401  (clock.prev_trading_day 로도 쓴다)

KST = ZoneInfo("Asia/Seoul")
MARKET_OPEN = time(9, 0)


def now_kst() -> datetime:
    return datetime.now(KST)


def move_day(now: datetime) -> date:
    """키움 '당일 등락률' 이 가리키는 거래일. 장 시작(09:00) 전·주말·휴장일이면 직전 거래일.
    휴장일은 app/data/krx_holidays.json (market_calendar). 예전에는 공휴일을 보지 않아 추석 다음 날 아침에
    추석 당일을 '어제' 라 했다."""
    k = now.astimezone(KST)
    if is_trading_day(k.date()) and k.time() >= MARKET_OPEN:
        return k.date()
    return prev_trading_day(k.date())


WEEKDAYS = "월화수목금토일"


def spoken_day(d: date, today: date) -> str:
    """'오늘' / '어제' / '화요일'(이번 주) / '지난 금요일'(지난주, 일주일 안) / '12월 4일'"""
    n = (today - d).days
    if n == 0:
        return "오늘"
    if n == 1:
        return "어제"
    if 2 <= n <= 6:
        w = WEEKDAYS[d.weekday()] + "요일"
        return w if d.isocalendar()[:2] == today.isocalendar()[:2] else f"지난 {w}"
    return f"{d.month}월 {d.day}일"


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


