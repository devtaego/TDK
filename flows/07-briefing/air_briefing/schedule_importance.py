"""일정의 달력 중요도 (★1~3, family 단위, 마이그레이션 23 의 calendar_stars).

일정 키 → family 는 흐름 2 의 ``schedule_family.family_for`` 가 정본이다 (폴더 이름에 '-' 가 있어 경로로 불러온다).
모르는 지표·family 없는 지표(M2 등)는 None — 추측하지 않는다. 그 일정은 중요도 없이 시각 순으로 뒤에 선다.
정렬 점수는 앱과 같다: ★3 30 · ★2 20 · ★1 10 · 모름 5.
"""
from __future__ import annotations

import importlib.util
from functools import lru_cache
from pathlib import Path

FAMILY_FILE = Path(__file__).resolve().parents[2] / "02-calendar-sync" / "schedule_family.py"
STARS_KO = {3: "중요도 높음", 2: "중요도 보통", 1: "중요도 낮음"}


@lru_cache(maxsize=1)
def _family_module():
    if not FAMILY_FILE.exists():
        return None
    spec = importlib.util.spec_from_file_location("air_schedule_family", FAMILY_FILE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def family_of(case_key: str | None) -> str | None:
    mod = _family_module()
    if mod is None or not case_key:
        return None
    try:
        return mod.family_for(case_key)
    except mod.UnknownIndicator:
        return None


def sort_score(stars: int | None) -> int:
    return {3: 30, 2: 20, 1: 10}.get(stars or 0, 5)


def label(stars: int | None, proxy: bool | None) -> str | None:
    if not stars:
        return None
    return f"달력 {STARS_KO[stars]}(★{stars}{', 대용 지표' if proxy else ''})"
