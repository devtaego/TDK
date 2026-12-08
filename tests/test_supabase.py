import asyncio
from datetime import date

from app.clients.supabase import impacts_for, latest_scheduled, sector_name


def test_latest_revision_wins_and_announced_is_dropped():
    rows = [
        {"event_id": "a", "revision_no": 1, "title": "국제수지", "scheduled_date": "2026-12-08", "stage": "scheduled"},
        {"event_id": "a", "revision_no": 2, "title": "국제수지", "scheduled_date": "2026-12-08", "stage": "announced"},
        {"event_id": "b", "revision_no": 1, "title": "금통위 (2027-01-14)", "scheduled_date": "2027-01-14", "stage": "scheduled"},
    ]
    assert latest_scheduled(rows) == [(date(2027, 1, 14), "금통위")]  # a는 발표돼서 빠진다


def test_nothing_is_read_without_supabase_key():
    # conftest가 supabase_key를 비우므로 실제 DB를 부르지 않는다
    assert asyncio.run(impacts_for("005930")) == []
    assert asyncio.run(sector_name("005930")) is None
