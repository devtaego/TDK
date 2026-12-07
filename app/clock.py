"""시각 기준. 테스트가 시각을 고정할 수 있게 한곳에 둔다 (tests/fixtures.py 가 now_kst 를 바꿔 끼운다)."""
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")
MARKET_OPEN = time(9, 0)
MARKET_CLOSE = time(15, 30)


def now_kst() -> datetime:
    return datetime.now(KST)


def prev_weekday(d: date) -> date:
    d -= timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def move_day(now: datetime) -> date:
    """키움 '당일 등락률' 이 가리키는 거래일. 장 시작(09:00) 전·주말이면 직전 평일. 공휴일은 보지 않는다."""
    k = now.astimezone(KST)
    if k.weekday() < 5 and k.time() >= MARKET_OPEN:
        return k.date()
    return prev_weekday(k.date()) if k.weekday() < 5 else prev_weekday(k.date() + timedelta(days=1))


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


def move_word(now: datetime | None = None) -> str:
    """키움 등락률이 가리키는 거래일을 말로: 장중·장 마감 뒤 '오늘', 아침·주말 '어제'·'지난 금요일'."""
    now = (now or now_kst()).astimezone(KST)
    return spoken_day(move_day(now), now.date())
