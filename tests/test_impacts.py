import asyncio

from app.clients.impacts import impacts_for


def test_impacts_empty_without_supabase():
    # conftest가 supabase_key를 비우므로 실제 DB를 부르지 않고 빈 목록을 돌려준다
    assert asyncio.run(impacts_for("005930")) == []
