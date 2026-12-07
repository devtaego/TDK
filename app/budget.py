"""유료 API 하루 사용 상한 (비용 관리). 서버 메모리에만 세고 날짜가 바뀌면 0으로.

DAILY_LLM_LIMIT: 하루 LLM 대화 호출 수. 넘으면 규칙 기반으로 답한다.
DAILY_TTS_CHARS: 하루 클로바 음성 합성 글자 수. 넘으면 맥 목소리나 기기 음성으로 대신한다.
0이면 상한 없음.
"""
from datetime import date

from .config import settings

_used = {"day": "", "llm": 0, "tts": 0}


def _today() -> dict:
    d = date.today().isoformat()
    if _used["day"] != d:
        _used.update(day=d, llm=0, tts=0)
    return _used


def take_llm() -> bool:
    u, lim = _today(), settings.daily_llm_limit
    if lim and u["llm"] >= lim:
        return False
    u["llm"] += 1
    return True


def take_tts(chars: int) -> bool:
    u, lim = _today(), settings.daily_tts_chars
    if lim and u["tts"] + chars > lim:
        return False
    u["tts"] += chars
    return True


def usage() -> dict:
    u = _today()
    return {"llm": u["llm"], "llm_limit": settings.daily_llm_limit, "tts_chars": u["tts"], "tts_limit": settings.daily_tts_chars}
