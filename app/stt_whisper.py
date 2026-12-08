"""맥 Whisper(whisper.cpp server) 받아쓰기 연결. 키바가 말하는 동안 '키바야'를 확인하는 데만 쓴다.

whisper.cpp server: POST {WHISPER_URL} multipart file=WAV, language, prompt, response_format=json → {"text": ...}
"""
from __future__ import annotations

import re

import httpx

from .config import settings

_HALLU = re.compile(r"^\s*[\[(].*[\])]\s*$|시청해\s*주셔서|구독|자막")  # 조용할 때 Whisper가 지어내는 말


async def transcribe(wav: bytes, prompt: str = "") -> str:
    async with httpx.AsyncClient(timeout=8) as c:
        r = await c.post(
            settings.whisper_url,
            files={"file": ("a.wav", wav, "audio/wav")},
            data={"language": "ko", "prompt": prompt, "response_format": "json", "temperature": "0"},
        )
        r.raise_for_status()
        text = str((r.json() or {}).get("text", "")).strip()
    return "" if _HALLU.search(text) else text
