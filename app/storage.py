"""SQLite 저장소: 사용자 설정, 이미 전달한 정보 기록(중복 제거용)."""
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

_KST = ZoneInfo("Asia/Seoul")


def _now_kst() -> datetime:
    """하루 알림 예산의 '오늘'과 장 마감 시각은 서버가 어느 나라에 있든 한국 시간 기준."""
    return datetime.now(_KST).replace(tzinfo=None)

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
    conn.execute(
        "CREATE TABLE IF NOT EXISTS push_log ("
        " user_id TEXT NOT NULL, day TEXT NOT NULL, item_key TEXT NOT NULL, sent_at TEXT NOT NULL,"
        " PRIMARY KEY (user_id, day, item_key))"
    )
    try:  # 점수 칸이 생기기 전에 만든 DB 파일에도 칸을 더한다
        conn.execute("ALTER TABLE push_log ADD COLUMN score REAL NOT NULL DEFAULT 0")
    except sqlite3.OperationalError:
        pass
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


# 키 안에 날짜가 든 항목(이상 변동 'anomaly:{code}:{거래일}')은 같은 키가 다른 날 다시 나올 일이 없어 오래 기억한다.
# 24시간만 보면 금요일 장 마감 뒤 알린 움직임을 토·일·월요일 아침에 키움 '직전 등락률' 그대로 다시 알린다.
DATED_KEY_HOURS = 24 * 7


def already_delivered(user_id: str, keys: list[str], within_hours: int = 24) -> set[str]:
    """최근 within_hours 안에 전달한 키 집합 (날짜가 든 이상 변동 키는 7일)."""
    if not keys:
        return set()
    now = datetime.now()
    marks = ",".join("?" * len(keys))
    with _lock, _db() as conn:
        rows = conn.execute(
            f"SELECT item_key, delivered_at FROM delivered WHERE user_id = ? AND delivered_at >= ? AND item_key IN ({marks})",
            (user_id, (now - timedelta(hours=max(within_hours, DATED_KEY_HOURS))).isoformat(), *keys),
        ).fetchall()
    def since(k: str) -> str:
        hours = max(within_hours, DATED_KEY_HOURS) if k.startswith("anomaly:") else within_hours
        return (now - timedelta(hours=hours)).isoformat()
    return {k for k, at in rows if at >= since(k)}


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
        conn.execute("DELETE FROM push_log WHERE user_id = ?", (user_id,))


def pushes_today(user_id: str) -> int:
    day = _now_kst().date().isoformat()
    with _lock, _db() as conn:
        return conn.execute("SELECT COUNT(*) FROM push_log WHERE user_id = ? AND day = ?", (user_id, day)).fetchone()[0]


def claim_push(user_id: str, key: str, cap: int, score: float = 0.0, now=None) -> bool:
    """하루 알림 상한에서 한 칸을 쓴다. 이미 오늘 보낸 키면 True(다시 보여줘도 됨), 다 썼으면 False.

    2026-12-08 에 analysis/alert_budget.py 를 지우면서 단순 상한만 남겼다. 그 파일에 있던
    '마지막 칸은 더 큰 변동을 위해 아껴 둔다' · '14:30 이후엔 아끼지 않는다' 규칙은 빠졌다.
    score 는 호출부 호환을 위해 받아 두고 기록만 한다."""
    now = now or _now_kst()
    day = now.date().isoformat()
    with _lock, _db() as conn:
        if conn.execute("SELECT 1 FROM push_log WHERE user_id = ? AND day = ? AND item_key = ?", (user_id, day, key)).fetchone():
            return True
        sent = conn.execute("SELECT COUNT(*) FROM push_log WHERE user_id = ? AND day = ?",
                            (user_id, day)).fetchone()[0]
        if cap and sent >= cap:
            return False
        conn.execute("INSERT INTO push_log (user_id, day, item_key, sent_at, score) VALUES (?, ?, ?, ?, ?)",
                     (user_id, day, key, now.isoformat(), score))
        return True
