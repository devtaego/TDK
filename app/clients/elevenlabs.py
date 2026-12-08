"""ElevenLabs로 문장을 음성(WAV)으로 바꾼다. 보낸 문장은 ElevenLabs에 저장되므로 실서버에서는 공개 문장만 보낸다.

무엇을 보내도 되는지는 tts.speak가 정한다. 다른 곳에서 이 파일을 부르지 않는다 (tests/test_elevenlabs_privacy.py에서 검사)
"""
from functools import lru_cache

import httpx

URL = "https://api.elevenlabs.io/v1/text-to-speech/"
MODEL = "eleven_v4_turbo"  # 한국어가 되는 모델 중 지연이 짧은 것


# 같은 문장은 다시 만들지 않는다 (글자 수만큼 사용량이 줄어든다)
@lru_cache(maxsize=32)
def synthesize(text: str, voice_id: str, speed: float, api_key: str) -> bytes:
    r = httpx.post(URL + voice_id, params={"output_format": "wav_24000"}, headers={"xi-api-key": api_key}, timeout=15,
                   json={"text": text, "model_id": MODEL, "language_code": "ko", "voice_settings": {"speed": speed}})
    r.raise_for_status()
    return r.content
