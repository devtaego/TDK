from datetime import date

from app.clients.calendar import latest_scheduled


def test_latest_revision_wins_and_announced_is_dropped():
    rows = [
        {"event_id": "a", "revision_no": 1, "title": "국제수지", "scheduled_date": "2026-12-08", "stage": "scheduled"},
        {"event_id": "a", "revision_no": 2, "title": "국제수지", "scheduled_date": "2026-12-08", "stage": "announced"},
        {"event_id": "b", "revision_no": 1, "title": "금통위", "scheduled_date": "2027-01-14", "stage": "scheduled"},
    ]
    assert latest_scheduled(rows) == [(date(2027, 1, 14), "금통위")]  # a는 발표돼서 빠진다
