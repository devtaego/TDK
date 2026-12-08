import asyncio

import httpx

from app import tts
from app.config import settings


class _Resp:
    def __init__(self, code, content=b"mp3"):
        self.status_code, self.content = code, content

    def raise_for_status(self):
        if self.status_code >= 400:
            raise httpx.HTTPStatusError("x", request=None, response=None)


def _fake_client(code, calls):
    class C:
        def __init__(self, *a, **k): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def post(self, url, **k):
            calls.append((url, k))
            return _Resp(code)
    return C


def test_eleven_first_and_cached(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(settings, "elevenlabs_api_key", "k")
    monkeypatch.setattr(settings, "daily_tts_chars", 0)
    monkeypatch.setattr(tts, "_DISK", str(tmp_path))
    monkeypatch.setattr(tts, "_eleven_off_day", "")
    monkeypatch.setattr(tts.httpx, "AsyncClient", _fake_client(200, calls))
    tts._cache.clear()
    assert settings.tts_kind == "eleven"
    assert asyncio.run(tts.synthesize("안녕하세요 고유문장1")) == b"mp3"
    tts._cache.clear()  # 메모리 캐시를 비워도 디스크 캐시로 다시 부르지 않음
    asyncio.run(tts.synthesize("안녕하세요 고유문장1"))
    assert len(calls) == 1 and calls[0][1]["headers"]["xi-api-key"] == "k"
    assert calls[0][1]["json"]["model_id"] == "eleven_flash_v2_5"


def test_eleven_rejected_key_turns_off_for_today(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(settings, "elevenlabs_api_key", "expired")
    monkeypatch.setattr(settings, "daily_tts_chars", 0)
    monkeypatch.setattr(tts, "_DISK", str(tmp_path))
    monkeypatch.setattr(tts, "_eleven_off_day", "")
    monkeypatch.setattr(tts.httpx, "AsyncClient", _fake_client(401, calls))
    tts._cache.clear()
    try:
        asyncio.run(tts.synthesize("만료된 키 문장"))
    except Exception:
        pass
    assert tts.eleven_down() and settings.tts_kind != "eleven"
