"""저장소: 사용자 설정, 이미 전달한 정보 기록(중복 제거용).

.env에 Supabase URL·키·데모 사용자 UUID가 모두 있으면 Supabase(air 스키마)에 저장하고,
없으면 기존처럼 로컬 SQLite(air.db)에 저장한다.
"""
import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import httpx

from .config import settings
from .schemas import UserSettings

DEMO_ID = "demo"  # 앱·테스트가 쓰는 사용자 이름. Supabase에서는 데모 사용자 UUID로 바꿔 쓴다
_lock = threading.Lock()


# ---------- SQLite (기본) ----------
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
    try:  # 예전 DB에는 점수 칸이 없다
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


# ---------- Supabase (.env에 키가 있을 때) ----------
def _uid(user_id: str) -> str:
    return settings.supabase_demo_user_id if user_id == DEMO_ID else user_id


def _rest() -> httpx.Client:
    """PostgREST 호출용. air 스키마를 읽고 쓰도록 헤더를 붙인다."""
    return httpx.Client(
        base_url=settings.supabase_url.rstrip("/") + "/rest/v1",
        timeout=10,
        headers={
            "apikey": settings.supabase_key,
            "Authorization": "Bearer " + settings.supabase_key,
            "Accept-Profile": "air",
            "Content-Profile": "air",
        },
    )


def _quote(value: str) -> str:
    """in.(...) 안에 넣을 값 하나를 큰따옴표로 감싼다 (제목에 쉼표·따옴표가 있어도 안전하게)."""
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _sb_get_settings(uid: str) -> UserSettings:
    with _rest() as c:
        r = c.get("/user_settings", params={"user_id": f"eq.{uid}", "select": "data"})
    r.raise_for_status()
    rows = r.json()
    return UserSettings.model_validate(rows[0]["data"]) if rows else UserSettings()


def _sb_save_settings(uid: str, s: UserSettings) -> UserSettings:
    with _rest() as c:
        r = c.post(
            "/user_settings",
            params={"on_conflict": "user_id"},
            headers={"Prefer": "resolution=merge-duplicates"},
            json={"user_id": uid, "data": s.model_dump(mode="json")},
        )
    r.raise_for_status()
    return s


def _sb_already_delivered(uid: str, keys: list[str], within_hours: int) -> set[str]:
    since = (datetime.now(timezone.utc) - timedelta(hours=within_hours)).isoformat()
    with _rest() as c:
        r = c.get(
            "/delivered_items",
            params={
                "user_id": f"eq.{uid}",
                "delivered_at": f"gte.{since}",
                "item_key": "in.(" + ",".join(_quote(k) for k in keys) + ")",
                "select": "item_key",
            },
        )
    r.raise_for_status()
    return {row["item_key"] for row in r.json()}


def _sb_mark_delivered(uid: str, keys: list[str]) -> None:
    now = datetime.now(timezone.utc).isoformat()
    rows = [{"user_id": uid, "item_key": k, "delivered_at": now} for k in dict.fromkeys(keys)]  # 중복 키는 한 번만
    with _rest() as c:
        r = c.post(
            "/delivered_items",
            params={"on_conflict": "user_id,item_key"},
            headers={"Prefer": "resolution=merge-duplicates"},
            json=rows,
        )
    r.raise_for_status()


def _sb_reset_delivered(uid: str) -> None:
    with _rest() as c:
        r = c.delete("/delivered_items", params={"user_id": f"eq.{uid}"})
    r.raise_for_status()


# ---------- 공개 함수 (앱 코드가 쓰는 이름은 그대로) ----------
def get_settings(user_id: str) -> UserSettings:
    if settings.supabase_enabled:
        return _sb_get_settings(_uid(user_id))
    with _lock, _db() as conn:
        row = conn.execute("SELECT data FROM user_settings WHERE user_id = ?", (user_id,)).fetchone()
    return UserSettings.model_validate_json(row[0]) if row else UserSettings()


def save_settings(user_id: str, s: UserSettings) -> UserSettings:
    if settings.supabase_enabled:
        return _sb_save_settings(_uid(user_id), s)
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
    if settings.supabase_enabled:
        return _sb_already_delivered(_uid(user_id), keys, within_hours)
    since = (datetime.now() - timedelta(hours=within_hours)).isoformat()
    marks = ",".join("?" * len(keys))
    with _lock, _db() as conn:
        rows = conn.execute(
            f"SELECT item_key FROM delivered WHERE user_id = ? AND delivered_at >= ? AND item_key IN ({marks})",
            (user_id, since, *keys),
        ).fetchall()
    return {r[0] for r in rows}


def mark_delivered(user_id: str, keys: list[str]) -> None:
    if not keys:
        return
    if settings.supabase_enabled:
        return _sb_mark_delivered(_uid(user_id), keys)
    now = datetime.now().isoformat()
    with _lock, _db() as conn:
        conn.executemany(
            "INSERT INTO delivered (user_id, item_key, delivered_at) VALUES (?, ?, ?)"
            " ON CONFLICT(user_id, item_key) DO UPDATE SET delivered_at = excluded.delivered_at",
            [(user_id, k, now) for k in keys],
        )


def reset_delivered(user_id: str) -> None:
    if settings.supabase_enabled:
        return _sb_reset_delivered(_uid(user_id))
    with _lock, _db() as conn:
        conn.execute("DELETE FROM delivered WHERE user_id = ?", (user_id,))
        conn.execute("DELETE FROM push_log WHERE user_id = ?", (user_id,))


def pushes_today(user_id: str) -> int:
    day = datetime.now().date().isoformat()
    with _lock, _db() as conn:
        return conn.execute("SELECT COUNT(*) FROM push_log WHERE user_id = ? AND day = ?", (user_id, day)).fetchone()[0]


def claim_push(user_id: str, key: str, cap: int, score: float = 0.0, now=None) -> bool:
    """하루 알림 예산에서 한 칸을 쓴다 (규칙은 analysis/alert_budget.py).
    이미 오늘 보낸 키면 True(다시 보여줘도 됨), 보낼 수 없으면 False."""
    from .analysis import alert_budget

    now = now or datetime.now()
    day = now.date().isoformat()
    with _lock, _db() as conn:
        if conn.execute("SELECT 1 FROM push_log WHERE user_id = ? AND day = ? AND item_key = ?", (user_id, day, key)).fetchone():
            return True
        sent = [r[0] for r in conn.execute("SELECT score FROM push_log WHERE user_id = ? AND day = ?", (user_id, day))]
        if not alert_budget.allow(sent, cap, score, now.time()):
            return False
        conn.execute("INSERT INTO push_log (user_id, day, item_key, sent_at, score) VALUES (?, ?, ?, ?, ?)",
                     (user_id, day, key, now.isoformat(), score))
        return True
