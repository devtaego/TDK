import re

import pytest
from fastapi.testclient import TestClient

from app.main import app
from tests.fixtures import install

client = TestClient(app)
# Swift ISO8601DateFormatter가 읽는 형식: 초 단위, 타임존 포함 (예: 2026-12-06T17:18:49+09:00)
ISO_SECONDS = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2}$")


@pytest.fixture(autouse=True)
def fake_market(monkeypatch):
    install(monkeypatch)


def test_health_time_is_seconds_precision():
    assert ISO_SECONDS.match(client.get("/health").json()["time"])


def test_briefing_generated_at_is_seconds_precision():
    r = client.get("/v1/briefing", params={"slot": "morning", "mark": False}).json()
    assert ISO_SECONDS.match(r["generated_at"])


def test_alerts_generated_at_is_seconds_precision():
    r = client.get("/v1/alerts").json()
    assert ISO_SECONDS.match(r["generated_at"])
