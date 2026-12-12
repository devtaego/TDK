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


def test_mood_calm_for_drops():
    assert tts.mood("SK하이닉스가 5% 내렸어요.") == "down"
    assert tts.mood("오늘 0.4% 올랐고, 삼성전자는 내렸어요.") == "down"  # 내림이 섞이면 가라앉은 말투
    assert tts.mood("코스피가 올랐어요.") == "up"
    assert tts.mood_settings("손실이 났어요")["stability"] > tts.mood_settings("안녕하세요")["stability"]
    assert all(tts.mood_settings(t)["style"] == 0.0 for t in ("올랐어요", "내렸어요", "안녕"))


def test_voices_endpoint_and_speaker(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    from app.main import app
    calls = []
    monkeypatch.setattr(settings, "elevenlabs_api_key", "k")
    monkeypatch.setattr(settings, "daily_tts_chars", 0)
    monkeypatch.setattr(tts, "_DISK", str(tmp_path))
    monkeypatch.setattr(tts, "_eleven_off_day", "")
    monkeypatch.setattr(tts.httpx, "AsyncClient", _fake_client(200, calls))

    async def fake_voices():
        return [{"id": "AbCdEfGhIjKlMnOpQrSt", "name": "Mina", "desc": "female", "ko": True}]
    monkeypatch.setattr(tts, "eleven_voices", fake_voices)
    tts._cache.clear()
    c = TestClient(app)
    h = {"Authorization": f"Bearer {settings.api_token}"} if settings.api_token else {}
    j = c.get("/v1/tts/voices", headers=h).json()
    assert j["engine"] == "eleven" and j["voices"][0]["name"] == "Mina"
    r = c.post("/v1/tts", json={"text": "목소리 비교 문장", "speaker": "AbCdEfGhIjKlMnOpQrSt"}, headers=h)
    assert r.status_code == 200 and "AbCdEfGhIjKlMnOpQrSt" in calls[-1][0]


def test_voice_list_korean_labels(monkeypatch):
    import asyncio
    raw = {"voices": [
        {"voice_id": "a1", "name": "Mirae - Korean Explainer", "labels": {"language": "ko", "gender": "female", "age": "young", "descriptive": "professional"}},
        {"voice_id": "a2", "name": "Mina - Clear, Calm & Warm", "labels": {"language": "ko", "gender": "female", "age": "young", "descriptive": "calm"}},
        {"voice_id": "a3", "name": "Seolyeon - Character Acting", "labels": {"language": "ko", "gender": "female", "use_case": "characters_animation"}},
    ]}

    class R:
        status_code = 200
        def raise_for_status(self): pass
        def json(self): return raw

    class C:
        def __init__(self, *a, **k): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): pass
        async def get(self, *a, **k): return R()
    monkeypatch.setattr(tts.httpx, "AsyncClient", C)
    monkeypatch.setattr(tts, "_voices_cache", (0, None))
    v = asyncio.run(tts.eleven_voices())
    assert [x["name"] for x in v] == ["미나", "미래"]  # 차분한 목소리 먼저, 연기용은 뺌
    assert v[0]["desc"] == "차분한 젊은 여성" and not any(c.isascii() and c.isalpha() for c in v[0]["desc"])
