"""국내 증시 거래일 판단. app/data/krx_holidays.json 을 읽는다.

파일은 로컬 수집기 air-local/krx_holidays/build_krx_holidays.py 가 만든다 (briefing 브랜치에서 가져옴, 2026-12-09) (지수 일봉 실측 + 법정 공휴일·거래소 규정).
형식은 data_analysis 의 shared/universe/holidays.json 과 같다 (holidays·covered_through) — 두 쪽이 같은 파일을 쓸 수 있다.

  holidays_from ~ covered_through : 확정 (과거는 실측, 올해 남은 날은 법정 공휴일·연말 휴장)
  covered_through ~ provisional_through : 추정 (거래소가 다음 해 휴장일을 공고하기 전)
  그 밖 : 모른다 → 평일 = 거래일로 근사하고 경고를 한 번 남긴다 (예전 동작)

pandas 없이 표준 라이브러리만 쓴다 (앱 서버 의존성을 늘리지 않는다).
"""
from __future__ import annotations

import json
import logging
from datetime import date, timedelta
from pathlib import Path

log = logging.getLogger(__name__)

PATH = Path(__file__).with_name("data") / "krx_holidays.json"


class _Calendar:
    def __init__(self, payload: dict | None):
        p = payload or {}
        self.holidays = {date.fromisoformat(d) for d in p.get("holidays", [])}
        self.provisional = {date.fromisoformat(d) for d in p.get("provisional", [])}
        self.names = {date.fromisoformat(d): n for d, n in p.get("names", {}).items()}
        self.start = date.fromisoformat(p["holidays_from"]) if p.get("holidays_from") else None
        self.covered = date.fromisoformat(p["covered_through"]) if p.get("covered_through") else None
        self.until = date.fromisoformat(p["provisional_through"]) if p.get("provisional_through") else self.covered
        self._warned: set[int] = set()

    def coverage(self, d: date) -> str:
        """'confirmed' / 'provisional' / 'unknown'"""
        if self.start is None or self.covered is None or d < self.start:
            return "unknown"
        if d <= self.covered:
            return "confirmed"
        if self.until and d <= self.until:
            return "provisional"
        return "unknown"

    def is_holiday(self, d: date) -> bool:
        """평일 휴장일인가 (주말은 False — 주말은 is_trading_day 가 따로 거른다)."""
        cov = self.coverage(d)
        if cov == "unknown":
            if d.year not in self._warned:
                self._warned.add(d.year)
                log.warning("휴장일 달력이 %s 를 덮지 못합니다. 평일=거래일로 근사합니다 (air-local/krx_holidays 다시 실행)", d)
            return False
        return d in (self.holidays if cov == "confirmed" else self.provisional)


def _load(path: Path = PATH) -> _Calendar:
    try:
        return _Calendar(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError, KeyError) as e:
        log.warning("휴장일 달력을 읽지 못했습니다 (%s): 평일=거래일로 근사합니다", e)
        return _Calendar(None)


_cal = _load()


def reload(path: Path = PATH) -> None:
    global _cal
    _cal = _load(path)


def is_trading_day(d: date) -> bool:
    return d.weekday() < 5 and not _cal.is_holiday(d)


def prev_trading_day(d: date) -> date:
    """d 직전 거래일 (d 자신은 포함하지 않는다)."""
    d -= timedelta(days=1)
    while not is_trading_day(d):
        d -= timedelta(days=1)
    return d


def last_trading_day(d: date) -> date:
    """d 가 거래일이면 d, 아니면 직전 거래일."""
    return d if is_trading_day(d) else prev_trading_day(d)


def holiday_name(d: date) -> str | None:
    """휴장 평일이면 이유 ('추석', '연말 휴장'). 주말·거래일·모르는 날은 None."""
    return _cal.names.get(d) if d.weekday() < 5 and _cal.is_holiday(d) else None


def coverage(d: date) -> str:
    return _cal.coverage(d)
