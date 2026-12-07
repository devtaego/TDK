import pytest

from app.config import settings


@pytest.fixture(autouse=True)
def no_supabase(monkeypatch):
    """모든 테스트는 SQLite로 돌린다. .env에 Supabase 키가 있어도 실제 DB에 쓰지 않도록 키를 비운다."""
    monkeypatch.setattr(settings, "supabase_key", "")
