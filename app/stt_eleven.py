"""질문 받아쓰기: '키바야' 다음 질문의 소리(16kHz 모노 WAV)를 일레븐랩스 Scribe로 받아 적는다.

- 종목 이름·줄임말·명령어를 keyterms로 미리 알려 정확도를 높인다.
- 소리는 저장하지 않는다. 키가 없거나 거절·실패하면 빈 값 → 앱은 아이폰 인식 결과를 그대로 쓴다.
- 하루 호출 수 상한(DAILY_STT_CALLS)을 넘으면 부르지 않는다.
"""
from __future__ import annotations

import datetime
import re

import httpx

from .config import settings

URL = "https://api.elevenlabs.io/v1/speech-to-text"
_BASE = ["키바야", "키바", "얼마야", "왜 올랐어", "왜 떨어졌어", "브리핑", "그만", "매수", "매도", "지정가", "코스피", "코스닥", "나스닥", "환율", "수익률", "호가창", "호가", "주문 화면", "시장가", "종료", "꺼줘"]
# 영문 약자가 든 종목 이름: 받아쓰기가 가장 자주 틀리는 종류라 보유하지 않아도 힌트로 넣는다
_ACRONYM = ["삼성SDS", "삼성SDI", "LG화학", "LG전자", "LG에너지솔루션", "SK텔레콤", "SK이노베이션", "KB금융", "POSCO홀딩스", "HD현대", "CJ제일제당", "KT&G", "HMM", "LS일렉트릭"]
_off_day = ""  # 키가 거절된 날은 다시 부르지 않음
_count: tuple[str, int] = ("", 0)
_TAG = re.compile(r"\([^)]*\)|\[[^\]]*\]")  # (웃음) 같은 소리 표시


def ready() -> bool:
    return bool(settings.elevenlabs_api_key) and _off_day != datetime.date.today().isoformat()


def _take() -> bool:
    global _count
    d = datetime.date.today().isoformat()
    n = _count[1] if _count[0] == d else 0
    if settings.daily_stt_calls and n >= settings.daily_stt_calls:
        return False
    _count = (d, n + 1)
    return True


def keyterms(words: list[str], names: list[str]) -> list[str]:
    """중복 없이, 글자 50자·5단어 이하, 최대 100개."""
    out: list[str] = []
    for w in _BASE + names + _ACRONYM + words:
        w = " ".join(str(w).split())
        if w and len(w) <= 50 and len(w.split()) <= 5 and w not in out:
            out.append(w)
    return out[:100]


async def transcribe(wav: bytes, terms: list[str]) -> str:
    global _off_day
    if not ready() or not _take():
        return ""
    # dict로 넘김 (튜플 목록은 httpx가 동기 스트림으로 보내 AsyncClient에서 실패). 리스트 값은 같은 키로 반복 전송
    data: dict = {"model_id": settings.eleven_stt_model, "language_code": "ko",
                  "tag_audio_events": "false", "timestamps_granularity": "none"}
    async with httpx.AsyncClient(timeout=httpx.Timeout(4, connect=2)) as c:
        async def go(with_terms: bool):
            d = {**data, "keyterms": terms} if with_terms else dict(data)
            return await c.post(URL, headers={"xi-api-key": settings.elevenlabs_api_key},
                                files={"file": ("q.wav", wav, "audio/wav")}, data=d)
        r = await go(bool(terms))
        if r.status_code in (400, 422) and terms:  # 힌트 형식을 거절하면 힌트 없이 한 번 더
            r = await go(False)
    if r.status_code in (401, 403):
        _off_day = datetime.date.today().isoformat()
    r.raise_for_status()
    return _TAG.sub("", str((r.json() or {}).get("text", ""))).strip().rstrip("?？.!。 ")
