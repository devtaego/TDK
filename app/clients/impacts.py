"""종목별 사건 영향 별점. Supabase air.event_instrument_impacts를 읽기만 한다 (쓰기·스키마 변경 없음).

주의: 별점은 업종·유형 단위 사전 분포에서 나온 값이라 종목 고유의 변동성 예측이 아니다.
실패하거나 키가 없으면 빈 목록을 돌려준다.
"""
import logging

import httpx

from ..config import settings

log = logging.getLogger("air.impacts")


async def impacts_for(code: str, limit: int = 10) -> list[dict]:
    if not settings.supabase_enabled:
        return []
    headers = {"apikey": settings.supabase_key, "Authorization": "Bearer " + settings.supabase_key,
               "Accept-Profile": "air"}
    try:
        async with httpx.AsyncClient(base_url=settings.supabase_url.rstrip("/") + "/rest/v1",
                                     headers=headers, timeout=10) as c:
            r = await c.get("/instruments", params={"select": "instrument_id", "symbol": f"eq.{code}"})
            r.raise_for_status()
            ins = r.json()
            if not ins:  # 미국 티커 등 Supabase 종목표에 없는 종목
                return []
            r = await c.get("/event_instrument_impacts", params={
                "select": "type_code,horizon,impact_score,rationale,computed_at",
                "instrument_id": f"eq.{ins[0]['instrument_id']}",
                "order": "computed_at.desc", "limit": str(limit)})
            r.raise_for_status()
            return r.json()
    except Exception as e:  # 영향 별점을 못 가져와도 다른 응답은 나가야 한다
        log.warning("%s 영향 별점 조회 실패: %s", code, e)
        return []
