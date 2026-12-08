"""서버 음성 합성 (네이버 클로바 보이스 Premium).

브라우저·기기마다 기본 TTS 목소리가 달라서, 같은 목소리로 들리게 하려면 서버에서 합성해야 한다.
키(NCP_CLOVA_ID / NCP_CLOVA_SECRET)가 없고 서버가 맥이면 맥 내장 목소리(say, 기본 Yuna)로 m4a를 만든다.
아이폰 홈 화면 앱은 기기 음성 합성(speechSynthesis)이 소리 없이 넘어가는 경우가 많아서, 오디오 파일로 보내는 편이 확실하다.
둘 다 없으면 off: 앱은 기기 TTS로 읽는다.
같은 문장은 메모리에 캐시해서 다시 부르지 않는다 (브리핑 문장은 반복이 많음).
"""
import asyncio
import hashlib
import os
import re
import subprocess
import tempfile
from collections import OrderedDict

import httpx

from .config import settings
from . import budget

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


ELEVEN_URL = "https://api.elevenlabs.io/v1/text-to-speech/{voice}"
_eleven_off_day = ""  # 키가 거절(401·403)된 날: 그날은 다시 부르지 않음 (키 만료 뒤 자동으로 기기 음성)
_DISK = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "tts_cache")


def eleven_down() -> bool:
    import datetime
    return _eleven_off_day == datetime.date.today().isoformat()


def _disk_get(key: str) -> bytes | None:
    try:
        with open(os.path.join(_DISK, key + ".mp3"), "rb") as f:
            return f.read()
    except OSError:
        return None


def _disk_put(key: str, audio: bytes) -> None:
    try:
        os.makedirs(_DISK, exist_ok=True)
        with open(os.path.join(_DISK, key + ".mp3"), "wb") as f:
            f.write(audio)
    except OSError:
        pass


async def _eleven(text: str, rate: float) -> bytes:
    global _eleven_off_day
    import datetime
    spd = max(0.7, min(1.2, rate))
    key = hashlib.sha1(f"eleven|{(settings.eleven_voice_id or '21m00Tcm4TlvDq8ikWAM')}|{settings.eleven_model}|{spd:.2f}|{text}".encode()).hexdigest()
    if key in _cache:
        _cache.move_to_end(key)
        return _cache[key]
    audio = _disk_get(key)  # 같은 문장(고정 안내·브리핑 문구)은 디스크에 남겨 다시 쓰기: 비용·지연 없음
    if audio is None:
        if not budget.take_tts(len(text)):
            raise RuntimeError("하루 음성 글자 상한을 넘었어요")
        async with httpx.AsyncClient(timeout=httpx.Timeout(8, connect=3)) as c:
            r = await c.post(ELEVEN_URL.format(voice=settings.eleven_voice_id or "21m00Tcm4TlvDq8ikWAM"), params={"output_format": settings.eleven_format},
                             headers={"xi-api-key": settings.elevenlabs_api_key},
                             json={"text": text, "model_id": settings.eleven_model,
                                   "voice_settings": {"stability": 0.5, "similarity_boost": 0.75, "speed": spd}})
        if r.status_code in (401, 403):
            _eleven_off_day = datetime.date.today().isoformat()
        r.raise_for_status()
        audio = r.content
        _disk_put(key, audio)
    _cache[key] = audio
    if len(_cache) > _CACHE_MAX:
        _cache.popitem(last=False)
    return audio


def media_type() -> str:
    return "audio/mp4" if settings.tts_kind == "macos" else "audio/mpeg"


def _macos(text: str, rate: float) -> bytes:
    """맥 say → aiff → afconvert → m4a(AAC). 문장은 파일로 넘겨 명령 인자로 해석되지 않게 한다."""
    with tempfile.TemporaryDirectory() as d:
        src, aiff, m4a = (os.path.join(d, n) for n in ("t.txt", "t.aiff", "t.m4a"))
        with open(src, "w", encoding="utf-8") as f:
            f.write(text)
        wpm = str(max(120, min(320, round(190 * rate))))
        subprocess.run(["say", "-v", settings.macos_voice, "-r", wpm, "-f", src, "-o", aiff], check=True, timeout=30, capture_output=True)
        subprocess.run(["afconvert", "-f", "m4af", "-d", "aac", aiff, m4a], check=True, timeout=30, capture_output=True)
        with open(m4a, "rb") as f:
            return f.read()


async def synthesize(text: str, rate: float = 1.0, speaker: str | None = None) -> bytes:
    if settings.tts_kind == "eleven":
        return await _eleven(_spoken(text), rate)
    if settings.tts_kind == "clova" and not budget.take_tts(len(_spoken(text))):
        raise RuntimeError("하루 클로바 음성 글자 상한을 넘었어요")  # /v1/tts가 503 → 앱은 기기 음성으로
    if settings.tts_kind == "macos":
        key = hashlib.sha1(f"macos|{settings.macos_voice}|{rate:.2f}|{_spoken(text)}".encode()).hexdigest()
        if key in _cache:
            _cache.move_to_end(key)
            return _cache[key]
        audio = await asyncio.to_thread(_macos, _spoken(text), rate)
        _cache[key] = audio
        if len(_cache) > _CACHE_MAX:
            _cache.popitem(last=False)
        return audio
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
