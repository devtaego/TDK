import asyncio

import httpx

from app import stt_eleven
from app.config import settings


class _R:
    def __init__(self, code, j=None):
        self.status_code, self._j = code, j or {}

    def json(self):
        return self._j

    def raise_for_status(self):
        if self.status_code >= 400:
            raise httpx.HTTPStatusError("x", request=None, response=None)


def _client(codes, calls):
    class C:
        def __init__(self, *a, **k): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def post(self, url, **k):
            calls.append(k)
            code = codes.pop(0)
            return _R(code, {"text": "삼전 얼마야? (웃음)"} if code == 200 else {})
    return C


def _setup(monkeypatch, codes, calls):
    monkeypatch.setattr(settings, "elevenlabs_api_key", "k")
    monkeypatch.setattr(settings, "daily_stt_calls", 0)
    monkeypatch.setattr(stt_eleven, "_off_day", "")
    monkeypatch.setattr(stt_eleven.httpx, "AsyncClient", _client(codes, calls))


def test_keyterms_dedup_and_limits():
    t = stt_eleven.keyterms(["삼전", "삼전", "x" * 60, "a b c d e f"], ["삼성전자"])
    assert t.count("삼전") == 1 and "삼성전자" in t and "키바야" in t
    assert all(len(w) <= 50 and len(w.split()) <= 5 for w in t) and len(t) <= 100


def test_transcribe_sends_terms_and_strips_tags(monkeypatch):
    calls = []
    _setup(monkeypatch, [200], calls)
    out = asyncio.run(stt_eleven.transcribe(b"RIFF....", ["삼전"]))
    assert out == "삼전 얼마야"
    d = calls[0]["data"]
    assert isinstance(d, dict) and d["keyterms"] == ["삼전"] and d["language_code"] == "ko"


def test_retry_without_terms_on_422(monkeypatch):
    calls = []
    _setup(monkeypatch, [422, 200], calls)
    assert asyncio.run(stt_eleven.transcribe(b"RIFF....", ["삼전"])) == "삼전 얼마야"
    assert "keyterms" not in calls[1]["data"]


def test_rejected_key_turns_off_for_the_day(monkeypatch):
    calls = []
    _setup(monkeypatch, [401], calls)
    try:
        asyncio.run(stt_eleven.transcribe(b"RIFF....", []))
    except httpx.HTTPStatusError:
        pass
    assert not stt_eleven.ready()


def test_acronym_names_in_keyterms():
    t = stt_eleven.keyterms([], [])
    assert "삼성SDS" in t and "LG화학" in t
