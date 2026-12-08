"""국내 증시 휴장일 (표준 라이브러리만).

원천은 데이터팀 `shared/universe/holidays.json` 하나다 (TradingCalendar 와 같은 파일).
  holidays           휴장 평일 (지수 일봉 관측 + 법정 공휴일·연말 휴장), covered_through 까지 빠짐없이
  provisional        거래소가 다음 해 휴장일을 공고하기 전 추정. provisional_through 까지
  names              날짜 → 이름 (표시용)

덮지 못하는 날(파일 없음·범위 밖)은 '평일 = 거래일' 로 보고 ``coverage()`` 가 그 사실을 알려 준다.
브리핑은 이것을 missing 에 적어서 사람이 알 수 있게 한다.
"""
from __future__ import annotations

import json
import os
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path

DEFAULT_FILE = Path(__file__).resolve().parents[3] / "shared" / "universe" / "holidays.json"


@lru_cache(maxsize=4)
def _load(path: str) -> dict:
    p = Path(path)
    if not p.exists():
        return {}
    return json.loads(p.read_text(encoding="utf-8"))


def _file() -> str:
    return os.environ.get("AIR_KRX_HOLIDAYS", str(DEFAULT_FILE))


def _d(s: str | None) -> date | None:
    return date.fromisoformat(s) if s else None


def coverage(day: date) -> str:
    """'confirmed' (거래소 공고·관측) / 'provisional' (추정) / 'weekday_only' (휴장일 정보 없음)."""
    data = _load(_file())
    start = _d(data.get("holidays_from"))
    if start and day < start:
        return "weekday_only"
    through = _d(data.get("covered_through"))
    if through and day <= through:
        return "confirmed"
    p_through = _d(data.get("provisional_through"))
    if p_through and day <= p_through:
        return "provisional"
    return "weekday_only"


def _holidays() -> set[date]:
    data = _load(_file())
    return {date.fromisoformat(x) for x in [*(data.get("holidays") or []), *(data.get("provisional") or [])]}


def is_trading_day(day: date) -> bool:
    if day.weekday() >= 5:
        return False
    if coverage(day) == "weekday_only":
        return True
    return day not in _holidays()


def holiday_name(day: date) -> str | None:
    return (_load(_file()).get("names") or {}).get(day.isoformat())


def previous_trading_day(day: date) -> date:
    """day 직전 거래일 (day 는 포함하지 않는다)."""
    d = day - timedelta(days=1)
    for _ in range(30):
        if is_trading_day(d):
            return d
        d -= timedelta(days=1)
    raise LookupError(f"{day} 이전 30일 안에 거래일이 없습니다. 휴장일 파일을 확인하세요.")
