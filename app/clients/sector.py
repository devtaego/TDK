"""종목 → 업종 이름. Supabase air.instrument_classifications에서 현재 유효한 업종을 찾는다. 실패하면 None."""
import logging

import httpx

from ..config import settings

log = logging.getLogger("air.sector")


def sector_name(code: str) -> str | None:
    if not settings.supabase_enabled:
        return None
    headers = {"apikey": settings.supabase_key, "Authorization": "Bearer " + settings.supabase_key,
               "Accept-Profile": "air"}
    try:
        with httpx.Client(base_url=settings.supabase_url.rstrip("/") + "/rest/v1", headers=headers, timeout=10) as c:
            def get(table, **params):
                r = c.get("/" + table, params=params)
                r.raise_for_status()
                return r.json()

            ins = get("instruments", select="instrument_id", symbol=f"eq.{code}")
            if not ins:
                return None
            cls = get("instrument_classifications", select="entity_id", entity_kind="eq.sector",
                      valid_to="is.null", instrument_id=f"eq.{ins[0]['instrument_id']}")
            if not cls:
                return None
            ent = get("entities", select="name", entity_id=f"eq.{cls[0]['entity_id']}")
            return ent[0]["name"] if ent else None
    except Exception as e:  # 업종을 못 가져와도 이상 변동 알림은 나가야 한다
        log.warning("%s 업종 조회 실패: %s", code, e)
        return None
