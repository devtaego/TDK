"""유료 API 하루 사용 상한 (비용 관리). 숫자만 파일에 남기고 날짜가 바뀌면 0으로.

DAILY_LLM_LIMIT: 하루 LLM 대화 호출 수. 넘으면 규칙 기반으로 답한다.
DAILY_TTS_CHARS: 하루 클로바 음성 합성 글자 수. 넘으면 맥 목소리나 기기 음성으로 대신한다.
0이면 상한 없음.
"""
import json
import os
import time
from collections import defaultdict, deque
from datetime import date

from .config import settings

_FILE = os.environ.get("BUDGET_FILE", "budget_usage.json")  # 서버가 자동 업데이트로 재시작돼도 하루 사용량이 0으로 돌아가지 않게 파일에 둠 (숫자만, 대화 내용 없음)


def _load() -> dict:
    try:
        with open(_FILE, encoding="utf-8") as f:
            d = json.load(f)
        return {"day": str(d.get("day", "")), "llm": int(d.get("llm", 0)), "tts": int(d.get("tts", 0))}
    except (OSError, ValueError):
        return {"day": "", "llm": 0, "tts": 0}


_used = _load()


def _save() -> None:
    try:
        tmp = _FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(_used, f)
        os.replace(tmp, _FILE)
    except OSError:
        pass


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
    _save()
    return True


def take_tts(chars: int) -> bool:
    u, lim = _today(), settings.daily_tts_chars
    if lim and u["tts"] + chars > lim:
        return False
    u["tts"] += chars
    _save()
    return True


def tts_left() -> int | None:
    """오늘 남은 서버 음성 글자 수 (상한 없으면 None)."""
    lim = settings.daily_tts_chars
    return max(0, lim - _today()["tts"]) if lim else None


def usage() -> dict:
    u = _today()
    return {"llm": u["llm"], "llm_limit": settings.daily_llm_limit, "tts_chars": u["tts"], "tts_limit": settings.daily_tts_chars}


# 사용자(접속 코드)별 대화 요청 제한: 1분 CHAT_PER_MIN회, 하루 CHAT_PER_DAY회. 폭주·오인식 연속 전송과 키움 호출 한도를 막음
_recent: dict[str, deque] = defaultdict(deque)
_daily: dict[str, list] = {}


def take_chat(who: str) -> bool:
    now, day = time.time(), date.today().isoformat()
    q = _recent[who]
    while q and now - q[0] > 60:
        q.popleft()
    d = _daily.get(who)
    if not d or d[0] != day:
        d = _daily[who] = [day, 0]
    if (settings.chat_per_min and len(q) >= settings.chat_per_min) or (settings.chat_per_day and d[1] >= settings.chat_per_day):
        return False
    q.append(now)
    d[1] += 1
    return True
