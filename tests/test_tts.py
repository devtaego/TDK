import io
import wave
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app import tts
from app.main import app

client = TestClient(app)
RATE = 44100


class FakeEngine:
    """실제 모델 대신 200Hz 소리를 1초 / speed 길이로 만든다."""
    sample_rate = RATE
    model = SimpleNamespace(text_processor=SimpleNamespace(
        validate_text=lambda text: ("▲" not in text, ["▲"] if "▲" in text else [])))

    def get_voice_style(self, name):
        return name

    def synthesize(self, text, voice_style, lang, speed):
        self.text, self.voice, self.speed = text, voice_style, speed
        return np.sin(2 * np.pi * 200 * np.arange(int(RATE / speed)) / RATE)[None], None


@pytest.fixture
def engine(monkeypatch):
    fake = FakeEngine()
    monkeypatch.setattr(tts, "_engine", lambda: fake)
    return fake


def listen(**body):
    """(길이 초, 가장 센 주파수)"""
    r = client.post("/v1/tts", json={"text": "안녕하세요", **body})
    assert r.status_code == 200 and r.headers["content-type"] == "audio/wav"
    with wave.open(io.BytesIO(r.content)) as w:
        assert (w.getframerate(), w.getnchannels(), w.getsampwidth()) == (RATE, 1, 2)
        s = np.frombuffer(w.readframes(w.getnframes()), "<i2")
    return len(s) / RATE, np.fft.rfft(s, RATE * 4).__abs__().argmax() / 4


@pytest.mark.parametrize("tone", ["calm", "bright", "urgent"])
@pytest.mark.parametrize("pitch", ["low", "normal", "high"])
def test_pitch_changes_without_changing_length(engine, tone, pitch):
    length, hz = listen(tone=tone, pitch=pitch)
    speed, semitones = tts.TONES[tone]
    assert length == pytest.approx(1 / speed, abs=0.01)
    assert hz == pytest.approx(200 * 2 ** ((semitones + tts.PITCHES[pitch]) / 12), abs=1)


def test_saved_settings_used_and_request_overrides(engine):
    listen()
    assert engine.voice == "F1"  # 예전에 저장된 voice="default"는 여성
    client.put("/v1/users/demo/settings", json={"voice": "male", "tone": "urgent", "speech_rate": 1.2})
    length, _ = listen()
    assert engine.voice == "M1" and length == pytest.approx(1 / (1.25 * 1.2), abs=0.01)
    listen(voice="female")
    assert engine.voice == "F1"


def test_extreme_rate_stays_in_model_range(engine):
    for rate, limit in [(100, 2.0), (0, 0.7)]:
        client.put("/v1/users/demo/settings", json={"speech_rate": rate})
        listen()
        assert engine.speed == limit


def test_bad_text(engine):
    listen(text="삼성전자 ▲2%")
    assert engine.text == "삼성전자  2%"
    assert client.post("/v1/tts", json={"text": " ▲ "}).status_code == 400
    assert client.post("/v1/tts", json={"text": "가" * 2001}).status_code == 422
    assert client.post("/v1/tts", json={"text": "가", "tone": "angry"}).status_code == 422


def test_model_unavailable(monkeypatch):
    def fail():
        raise tts.TTSUnavailable
    monkeypatch.setattr(tts, "_engine", fail)
    assert client.post("/v1/tts", json={"text": "안녕"}).status_code == 503
