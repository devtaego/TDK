import pytest

from app.config import settings


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    """모든 테스트는 임시 SQLite로 돌린다. .env에 Supabase 키가 있어도 실제 DB에 쓰지 않도록 키를 비운다."""
    monkeypatch.setattr(settings, "db_path", str(tmp_path / "test.db"))
    monkeypatch.setattr(settings, "api_token", "")
    monkeypatch.setattr(settings, "supabase_key", "")
    monkeypatch.setattr(settings, "elevenlabs_api_key", "")
    monkeypatch.setattr(settings, "anthropic_api_key", "")  # 테스트 문장이 실제 Claude로 나가지 않도록
