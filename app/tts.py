"""서버 음성 합성 (네이버 클로바 보이스 Premium).

브라우저·기기마다 기본 TTS 목소리가 달라서, 같은 목소리로 들리게 하려면 서버에서 합성해야 한다.
키(NCP_CLOVA_ID / NCP_CLOVA_SECRET)가 없으면 off: 앱은 기기 TTS로 읽는다.
같은 문장은 메모리에 캐시해서 다시 부르지 않는다 (브리핑 문장은 반복이 많음).
"""
import hashlib
import re
from collections import OrderedDict

import httpx

from .config import settings

URL = "https://naveropenapi.apigw.ntruss.com/tts-premium/v1/tts"
EMOTION_OK = {"nara", "vara", "vmikyung", "vdain", "vyuna", "vgoeun", "vdaeseong"}
_cache: "OrderedDict[str, bytes]" = OrderedDict()
_CACHE_MAX = 300


def _spoken(text: str) -> str:
    # 클로바는 괄호 안을 건너뛰어서, 쉼표로 바꿔 읽게 한다
    return re.sub(r"\s*[()]\s*", ", ", text).strip(" ,")[:2000]


def _speed(rate: float) -> int:
    # 앱 속도(0.5~2.0, 1.0 기본) -> 클로바 speed(-5 빠름 ~ 5 느림, 0 기본)
    return max(-5, min(5, round((1.0 - rate) * 10)))


async def synthesize(text: str, rate: float = 1.0, speaker: str | None = None) -> bytes:
    spk = speaker or settings.clova_speaker
    form = {"speaker": spk, "text": _spoken(text), "format": "mp3", "speed": str(_speed(rate)), "pitch": "0", "volume": "0"}
    if spk in EMOTION_OK:
        form.update({"emotion": "2", "emotion-strength": "0"})
    key = hashlib.sha1(repr(sorted(form.items())).encode()).hexdigest()
    if key in _cache:
        _cache.move_to_end(key)
        return _cache[key]
    async with httpx.AsyncClient(timeout=15) as c:
        r = await c.post(URL, data=form, headers={
            "X-NCP-APIGW-API-KEY-ID": settings.ncp_clova_id, "X-NCP-APIGW-API-KEY": settings.ncp_clova_secret})
        r.raise_for_status()
    _cache[key] = r.content
    if len(_cache) > _CACHE_MAX:
        _cache.popitem(last=False)
    return r.content
