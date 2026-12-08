"""Supabase(air 스키마)에서 시장 정보를 읽는다: 한국 발표 일정, 거시 지표, 업종, 사건 영향. 쓰기는 하지 않는다.

사용자 설정과 전달 기록은 storage.py가 맡는다.
"""
import logging
import re
from datetime import date

import httpx

from ..config import settings

log = logging.getLogger("air.supabase")
# (음성에 읽을 이름, ECOS 계열 ID)
MACRO_SERIES = [("기준금리", "BOK_BASE_RATE"), ("실업률", "KR_UNEMPLOYMENT_RATE_SA"), ("경제성장률", "KR_GDP_YOY")]


# 같은 일정의 최신 버전만 고름
def latest_scheduled(rows: list[dict]) -> list[tuple[date, str]]:
    """사건마다 가장 최근 버전만 보고, 아직 '예정'인 것만 남긴다. 발표된 건 제외."""
    latest: dict[str, dict] = {}
    for r in rows:
        cur = latest.get(r["event_id"])
        if cur is None or r["revision_no"] > cur["revision_no"]:
            latest[r["event_id"]] = r
    # 제목 끝의 날짜("기준금리 결정 (2027-01-14)")는 앞에서 이미 읽으므로 뺀다
    return [(date.fromisoformat(r["scheduled_date"]), re.sub(r"\s*\(\d{4}-\d{2}-\d{2}\)$", "", r["title"]))
            for r in latest.values() if r["stage"] == "scheduled"]


# Supabase에서 기간 내 예정 발표 일정을 읽음
async def scheduled_events(start: date, end: date) -> list[tuple[date, str]]:
    """data_analysis 흐름 2가 Supabase air에 넣은 한국 발표 일정 (금통위·CPI·PPI·국제수지 등)."""
    params = [
        ("select", "event_id,revision_no,title,scheduled_date,stage"),
        ("scheduled_date", f"gte.{start}"), ("scheduled_date", f"lte.{end}"),
    ]
    async with httpx.AsyncClient(**settings.supabase_http) as http:
        r = await http.get("/event_versions", params=params)
        r.raise_for_status()
    # shortcut: 기간 안에서만 최신 버전을 고른다 (날짜가 기간 밖으로 바뀐 사건은 놓친다), 흐름 2 등록 방식이 바뀌면 upgrade
    return latest_scheduled(r.json())


# 기준금리·실업률·성장률 최신값
async def latest_macro() -> list[tuple[str, float]]:
    out: list[tuple[str, float]] = []
    async with httpx.AsyncClient(**settings.supabase_http) as c:
        for label, series_id in MACRO_SERIES:
            r = await c.get("/economic_observations_latest", params={
                "select": "value", "series_id": f"eq.{series_id}", "order": "period_end.desc", "limit": "1"})
            r.raise_for_status()
            rows = r.json()
            if rows and rows[0]["value"] is not None:
                out.append((label, float(rows[0]["value"])))
    return out


# 테이블 한 번 읽기
async def _rows(c: httpx.AsyncClient, table: str, **params) -> list[dict]:
    r = await c.get("/" + table, params=params)
    r.raise_for_status()
    return r.json()


# 종목의 업종 이름 (없으면 None)
async def sector_name(code: str) -> str | None:
    if not settings.supabase_enabled:
        return None
    try:
        async with httpx.AsyncClient(**settings.supabase_http) as c:
            ins = await _rows(c, "instruments", select="instrument_id", symbol=f"eq.{code}")
            cls = ins and await _rows(c, "instrument_classifications", select="entity_id", entity_kind="eq.sector",
                                      valid_to="is.null", instrument_id=f"eq.{ins[0]['instrument_id']}")
            ent = cls and await _rows(c, "entities", select="name", entity_id=f"eq.{cls[0]['entity_id']}")
            return ent[0]["name"] if ent else None
    except Exception as e:  # 업종을 못 가져와도 이상 변동 알림은 나가야 한다
        log.warning("%s 업종 조회 실패: %s", code, e)
        return None


# 종목별 사건 영향 별점 최근 10건
async def impacts_for(code: str) -> list[dict]:
    """별점은 업종·유형 단위 사전 분포에서 나온 값이라 종목 고유의 변동성 예측이 아니다."""
    if not settings.supabase_enabled:
        return []
    try:
        async with httpx.AsyncClient(**settings.supabase_http) as c:
            ins = await _rows(c, "instruments", select="instrument_id", symbol=f"eq.{code}")
            return ins and await _rows(  # 미국 티커 등 Supabase 종목표에 없는 종목은 빈 목록
                c, "event_instrument_impacts", select="type_code,horizon,impact_score,rationale,computed_at",
                instrument_id=f"eq.{ins[0]['instrument_id']}", order="computed_at.desc", limit="10")
    except Exception as e:  # 영향 별점을 못 가져와도 화면은 떠야 한다
        log.warning("%s 영향 별점 조회 실패: %s", code, e)
        return []
