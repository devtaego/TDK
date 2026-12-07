"""거시 지표 최신값. Supabase air.economic_observations_latest에서 읽는다. 실패하면 받은 만큼만 돌려준다."""
import logging

import httpx

from ..config import settings

log = logging.getLogger("air.macro")
# (음성에 읽을 이름, ECOS 계열 ID)
SERIES = [("기준금리", "BOK_BASE_RATE"), ("실업률", "KR_UNEMPLOYMENT_RATE_SA"), ("경제성장률", "KR_GDP_YOY")]


async def latest_macro() -> list[tuple[str, float]]:
    headers = {"apikey": settings.supabase_key, "Authorization": "Bearer " + settings.supabase_key,
               "Accept-Profile": "air"}
    out: list[tuple[str, float]] = []
    try:
        async with httpx.AsyncClient(base_url=settings.supabase_url.rstrip("/") + "/rest/v1",
                                     headers=headers, timeout=10) as c:
            for label, series_id in SERIES:
                r = await c.get("/economic_observations_latest", params={
                    "select": "value", "series_id": f"eq.{series_id}", "order": "period_end.desc", "limit": "1"})
                r.raise_for_status()
                rows = r.json()
                if rows and rows[0]["value"] is not None:
                    out.append((label, float(rows[0]["value"])))
    except Exception as e:  # 지표를 못 가져와도 브리핑은 나가야 한다
        log.warning("거시 지표 조회 실패: %s", e)
    return out
