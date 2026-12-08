"""음성 합성. 모의투자에서는 모두 ElevenLabs로, 실서버에서는 공개 문장만 ElevenLabs로 읽고 나머지는 서버 안의 Supertonic으로 읽는다."""
import io
import logging
import threading
import wave
from functools import lru_cache

import httpx
import numpy as np

from .clients import elevenlabs
from .config import settings
from .schemas import Pitch, Tone
from .speech import is_public

log = logging.getLogger("air.tts")

# 말투: (속도 배율, 음정 반음). 실제 감정 연기가 아니라 빠르기와 높낮이 차이다
TONES: dict[Tone, tuple[float, float]] = {"calm": (1.0, -0.5), "bright": (1.1, 1.0), "urgent": (1.25, 0.5)}
PITCHES: dict[Pitch, float] = {"low": -2.0, "normal": 0.0, "high": 2.0}
_lock = threading.Lock()  # 한 번에 하나씩 합성한다. 겹치면 CPU를 나눠 써서 모두 느려진다


# 음성 모델을 쓸 수 없을 때
class TTSUnavailable(Exception):
    pass


# 모델은 첫 요청 때 한 번만 읽는다 (처음에는 약 385MB를 내려받는다)
@lru_cache(maxsize=1)
def _engine():
    try:
        from supertonic import TTS
        return TTS(model="supertonic-3", intra_op_num_threads=2)  # i7-1355U(고성능 코어 2개)에서 가장 안정적이었다
    except (ImportError, OSError, RuntimeError) as e:
        raise TTSUnavailable from e


# 문장을 WAV(16비트 모노)로
def synthesize(text: str, voice: str, tone: Tone, pitch: Pitch, rate: float) -> bytes:
    """voice가 male이면 남성, 그 밖에는 여성. 읽을 글자가 없으면 ValueError."""
    with _lock:
        engine = _engine()
        for ch in engine.model.text_processor.validate_text(text)[1]:  # ▲ 같은 글자가 하나라도 있으면 합성이 실패한다
            text = text.replace(ch, " ")
        if not any(ch.isalnum() for ch in text):
            raise ValueError("읽을 글자가 없어요")
        speed, semitones = TONES[tone]
        factor = 2 ** ((semitones + PITCHES[pitch]) / 12)
        # 음정을 바꾸면 길이도 factor만큼 바뀌므로, 그만큼 반대 속도로 합성해 말 빠르기를 지킨다
        samples, _ = engine.synthesize(text, voice_style=engine.get_voice_style("M1" if voice == "male" else "F1"),
                                       lang="ko", speed=min(2.0, max(0.7, speed * rate / factor)))
    mono = samples[0]
    mono = np.interp(np.arange(0, len(mono), factor), np.arange(len(mono)), mono)
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(engine.sample_rate)
        w.writeframes((np.clip(mono, -1, 1) * 32767).astype("<i2").tobytes())
    return out.getvalue()


# 어디서 읽을지 정하고 WAV로
def speak(text: str, voice: str, tone: Tone, pitch: Pitch, rate: float) -> bytes:
    """모의투자는 실제 고객 잔고가 아니므로 모두 ElevenLabs로 보낸다. 실서버에서는 공개 문장만 보낸다. 나머지 문장과 ElevenLabs가 실패한 문장은 서버 안에서 읽는다."""
    if settings.elevenlabs_api_key and (settings.kiwoom_use_mock_server or is_public(text)):
        voice_id = settings.elevenlabs_voice_male if voice == "male" else settings.elevenlabs_voice_female
        speed = min(1.2, max(0.7, TONES[tone][0] * rate))  # ElevenLabs가 받는 범위. 음정 조절은 없다
        try:
            return elevenlabs.synthesize(text, voice_id, speed, settings.elevenlabs_api_key)
        except httpx.HTTPError as e:
            log.warning("ElevenLabs 실패: %s %s", type(e).__name__, e.response.status_code if isinstance(e, httpx.HTTPStatusError) else "")
    return synthesize(text, voice, tone, pitch, rate)
