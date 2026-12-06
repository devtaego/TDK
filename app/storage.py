"""SQLite 저장소: 사용자 설정, 이미 전달한 정보 기록(중복 제거용)."""
import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta

from .config import settings
from .schemas import UserSettings

_lock = threading.Lock()


def _conn() -> sqlite3.Connection:
    conn = sqlite3.connect(settings.db_path, check_same_thread=False)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS user_settings (user_id TEXT PRIMARY KEY, data TEXT NOT NULL)"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS delivered ("
        " user_id TEXT NOT NULL, item_key TEXT NOT NULL, delivered_at TEXT NOT NULL,"
        " PRIMARY KEY (user_id, item_key))"
    )
    return conn


@contextmanager
def _db():
    """커밋 후 반드시 닫는다 (sqlite3의 'with conn'은 닫지 않음 → ResourceWarning 원인)."""
    conn = _conn()
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def get_settings(user_id: str) -> UserSettings:
    with _lock, _db() as conn:
        row = conn.execute("SELECT data FROM user_settings WHERE user_id = ?", (user_id,)).fetchone()
    return UserSettings.model_validate_json(row[0]) if row else UserSettings()


def save_settings(user_id: str, s: UserSettings) -> UserSettings:
    with _lock, _db() as conn:
        conn.execute(
            "INSERT INTO user_settings (user_id, data) VALUES (?, ?)"
            " ON CONFLICT(user_id) DO UPDATE SET data = excluded.data",
            (user_id, s.model_dump_json()),
        )
    return s


def already_delivered(user_id: str, keys: list[str], within_hours: int = 24) -> set[str]:
    """최근 within_hours 안에 전달한 키 집합."""
    if not keys:
        return set()
    since = (datetime.now() - timedelta(hours=within_hours)).isoformat()
    marks = ",".join("?" * len(keys))
    with _lock, _db() as conn:
        rows = conn.execute(
            f"SELECT item_key FROM delivered WHERE user_id = ? AND delivered_at >= ? AND item_key IN ({marks})",
            (user_id, since, *keys),
        ).fetchall()
    return {r[0] for r in rows}


def mark_delivered(user_id: str, keys: list[str]) -> None:
    now = datetime.now().isoformat()
    with _lock, _db() as conn:
        conn.executemany(
            "INSERT INTO delivered (user_id, item_key, delivered_at) VALUES (?, ?, ?)"
            " ON CONFLICT(user_id, item_key) DO UPDATE SET delivered_at = excluded.delivered_at",
            [(user_id, k, now) for k in keys],
        )


def reset_delivered(user_id: str) -> None:
    with _lock, _db() as conn:
        conn.execute("DELETE FROM delivered WHERE user_id = ?", (user_id,))


def dump(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)
