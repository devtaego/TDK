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
ELEVEN_DEFAULT = "21m00Tcm4TlvDq8ikWAM"
_voices_cache: tuple[float, list] = (0.0, [])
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


def _disk_put(key: str, audio: bytes, text: str = "") -> None:
    try:
        os.makedirs(_DISK, exist_ok=True)
        with open(os.path.join(_DISK, key + ".mp3"), "wb") as f:
            f.write(audio)
        # 호출어 학습용 표시: 키바가 "키바야"라고 직접 읽은 소리는 '아니다' 자료에서 빼야 함 (문장 내용은 남기지 않고 표시만)
        with open(os.path.join(_DISK, key + ".txt"), "w", encoding="utf-8") as f:
            f.write("wake" if re.search(r"[키기]\s?바\s?야", text) else "")
    except OSError:
        pass


_DOWN = re.compile(r"내렸|떨어|하락|급락|손실|손해|잃|줄었|빠졌|마이너스|약세")
_UP = re.compile(r"올랐|상승|급등|늘었|벌었|이익|강세")


def mood(text: str) -> str:
    """문장 분위기: down(내림·손실) / up(오름) / flat. 내림이 하나라도 있으면 down (들뜬 말투로 손실을 읽지 않게)."""
    if _DOWN.search(text):
        return "down"
    return "up" if _UP.search(text) else "flat"


def mood_settings(text: str) -> dict:
    """ElevenLabs 말투: 기본은 차분하게(안정성 높게, 과장 없음). 내림·손실은 더 가라앉고 고르게, 오름도 들뜨지 않게."""
    return {"down": {"stability": 0.85, "style": 0.0}, "up": {"stability": 0.65, "style": 0.0}}.get(mood(text), {"stability": 0.7, "style": 0.0})


# 목소리 목록은 한글로 짧게: 이름 + 특징 (영어 설명은 보여 주지 않음)
_KO_NAME = {"Anna Kim": "안나", "Baek San": "백산", "Chris": "크리스", "Eden": "에덴", "Grandfather Namchun": "남춘",
            "Gyeol": "결", "Haemi": "해미", "Hyunbin": "현빈", "Jennie": "제니", "Jini": "지니", "Jiyoung": "지영",
            "Joy": "조이", "Mina": "미나", "Mirae": "미래", "Rei": "레이", "Rosa Oh": "로사", "Rowan": "로완",
            "Salang": "사랑", "Sara Kim": "사라", "Seolyeon": "설연", "Seulki": "슬기", "Seunghyeon": "승현",
            "Sola": "솔라", "Sung-ho": "성호", "Yohan Koo": "요한"}
_CALM = {"calm", "soft", "gentle", "formal"}
_KO_LAB = {"female": "여성", "male": "남성", "young": "젊은", "middle_aged": "중년", "old": "어르신",
           "calm": "차분한", "soft": "부드러운", "gentle": "다정한", "formal": "단정한", "professional": "또렷한",
           "confident": "자신 있는", "casual": "편안한", "wise": "지긋한", "classy": "품위 있는", "mature": "성숙한",
           "deep": "낮은", "warm": "따뜻한"}


def _ko_desc(lab: dict) -> str:
    """예: '차분한 젊은 여성'"""
    parts = [_KO_LAB.get(lab.get(k) or "", "") for k in ("descriptive", "age", "gender")]
    return " ".join(x for x in parts if x)


async def eleven_voices() -> list[dict]:
    """계정에서 쓸 수 있는 목소리 (한국어 먼저, 1시간 캐시). [{id, name, desc, ko}]"""
    global _voices_cache
    import time
    if _voices_cache[1] and time.time() - _voices_cache[0] < 3600:
        return _voices_cache[1]
    async with httpx.AsyncClient(timeout=8) as c:
        r = await c.get("https://api.elevenlabs.io/v1/voices", headers={"xi-api-key": settings.elevenlabs_api_key})
        r.raise_for_status()
    out = []
    for v in r.json().get("voices", []):
        lab = v.get("labels") or {}
        blob = " ".join([v.get("name", ""), v.get("description") or ""] + [str(x) for x in lab.values()]).lower()
        ko = lab.get("language") in ("ko", "korean") or "korean" in blob or "한국" in blob
        desc = " · ".join(x for x in (lab.get("gender"), lab.get("age"), lab.get("descriptive") or lab.get("description"), lab.get("use_case") or lab.get("use case")) if x)
        if re.search(r"acting|character|drama", blob) or (lab.get("use_case") or lab.get("use case")) == "characters_animation":
            continue  # 연기·캐릭터용 목소리는 시세 안내에 맞지 않아 뺌
        base = v.get("name", "").split(" - ")[0].strip()
        calm = (lab.get("descriptive") or "") in _CALM
        out.append({"id": v.get("voice_id"), "name": _KO_NAME.get(base, base), "desc": _ko_desc(lab), "ko": ko,
                    "calm": calm, "female": lab.get("gender") == "female"})
    out.sort(key=lambda x: (not x["ko"], not x["calm"], not x["female"], x["name"]))
    out = [x for x in out if x["ko"]] or out[:12]
    _voices_cache = (time.time(), out[:30])
    return _voices_cache[1]


async def _eleven(text: str, rate: float, voice: str | None = None) -> bytes:
    global _eleven_off_day
    import datetime
    voice = voice if voice and re.fullmatch(r"[A-Za-z0-9]{10,40}", voice) else (settings.eleven_voice_id or ELEVEN_DEFAULT)
    spd = max(0.7, min(1.2, rate))
    key = hashlib.sha1(f"eleven|{voice}|{settings.eleven_model}|{spd:.2f}|{mood(text)}|v2|{text}".encode()).hexdigest()
    if key in _cache:
        _cache.move_to_end(key)
        return _cache[key]
    audio = _disk_get(key)  # 같은 문장(고정 안내·브리핑 문구)은 디스크에 남겨 다시 쓰기: 비용·지연 없음
    if audio is None:
        if not budget.take_tts(len(text)):
            raise BudgetOut("하루 음성 글자 상한을 넘었어요")
        async with httpx.AsyncClient(timeout=httpx.Timeout(8, connect=3)) as c:
            r = await c.post(ELEVEN_URL.format(voice=voice), params={"output_format": settings.eleven_format},
                             headers={"xi-api-key": settings.elevenlabs_api_key},
                             json={"text": text, "model_id": settings.eleven_model,
                                   "voice_settings": {**mood_settings(text), "similarity_boost": 0.75, "speed": round(max(0.7, spd * (0.95 if mood(text) == "down" else 1.0)), 2)}})
        if r.status_code in (401, 403):
            _eleven_off_day = datetime.date.today().isoformat()
        r.raise_for_status()
        audio = r.content
        _disk_put(key, audio, text)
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


class BudgetOut(RuntimeError):
    """하루 음성 글자 상한 초과: /v1/tts가 503 → 앱은 오늘 남은 시간 기기 음성으로."""


async def synthesize(text: str, rate: float = 1.0, speaker: str | None = None) -> bytes:
    if settings.tts_kind == "eleven":
        return await _eleven(_spoken(text), rate, speaker)
    if settings.tts_kind == "clova" and not budget.take_tts(len(_spoken(text))):
        raise BudgetOut("하루 클로바 음성 글자 상한을 넘었어요")  # /v1/tts가 503 → 앱은 기기 음성으로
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
