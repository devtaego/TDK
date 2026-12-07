from app.clients.sector import sector_name


def test_sector_is_none_without_supabase():
    # conftest가 supabase_key를 비우므로 실제 DB를 부르지 않고 None을 돌려준다
    assert sector_name("005930") is None
