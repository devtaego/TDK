"""저장소: 사용자 설정, 이미 전달한 정보 기록(중복 제거용).

.env에 Supabase URL·키·데모 사용자 UUID가 모두 있으면 Supabase(air 스키마)에 저장하고,
없으면 로컬 SQLite(air.db)에 저장한다.
"""
import logging
import sqlite3
import threading
from contextlib import contextmanager
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx

from .config import settings
from .market_calendar import prev_trading_day
from .schemas import UserSettings

DEMO_ID = "demo"  # 앱·테스트가 쓰는 사용자 이름. Supabase에서는 데모 사용자 UUID로 바꿔 쓴다
_lock = threading.Lock()
log = logging.getLogger("air.storage")
_KST = ZoneInfo("Asia/Seoul")  # 하루 알림 상한의 '오늘' 은 서버가 어디 있든 한국 날짜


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
    return conn


# SQLite 연결을 열고 자동으로 닫음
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


# Supabase 요청 한 번
def _sb(method: str, table: str, **kwargs) -> httpx.Response:
    with httpx.Client(**settings.supabase_http) as c:
        r = c.request(method, "/" + table, **kwargs)
    r.raise_for_status()
    return r


# 있으면 고치고 없으면 추가
def _sb_upsert(table: str, conflict: str, rows) -> None:
    _sb("POST", table, params={"on_conflict": conflict}, headers={"Prefer": "resolution=merge-duplicates"}, json=rows)


# ---------- 다른 파일이 쓰는 함수 ----------
def get_settings(user_id: str) -> UserSettings:
    if settings.supabase_enabled:
        rows = _sb("GET", "user_settings", params={"user_id": f"eq.{_uid(user_id)}", "select": "data"}).json()
        return UserSettings.model_validate(rows[0]["data"]) if rows else UserSettings()
    with _lock, _db() as conn:
        row = conn.execute("SELECT data FROM user_settings WHERE user_id = ?", (user_id,)).fetchone()
    return UserSettings.model_validate_json(row[0]) if row else UserSettings()


# 설정 저장
def save_settings(user_id: str, s: UserSettings) -> UserSettings:
    if settings.supabase_enabled:
        _sb_upsert("user_settings", "user_id", {"user_id": _uid(user_id), "data": s.model_dump(mode="json")})
        return s
    with _lock, _db() as conn:
        conn.execute(
            "INSERT INTO user_settings (user_id, data) VALUES (?, ?)"
            " ON CONFLICT(user_id) DO UPDATE SET data = excluded.data",
            (user_id, s.model_dump_json()),
        )
    return s


def memory_since(now: datetime | None = None) -> datetime:
    """이미 전달한 항목을 기억하기 시작하는 때.
    공시는 '직전 거래일부터' 찾으므로(dart.py) 기억도 적어도 직전 거래일 0시(한국 시간)부터여야 한다.
    고정 4일이면 설·추석처럼 거래일 사이가 5일 넘게 벌어질 때 연휴 직전 공시를 연휴 뒤 첫날 다시 알린다.
    평소에는 예전처럼 4일 (둘 중 이른 때)."""
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    today = min(now.astimezone(_KST).date(), date.today())  # dart.py 는 서버 날짜(date.today())를 쓴다
    trading = datetime.combine(prev_trading_day(today), time(0), tzinfo=_KST).astimezone(timezone.utc)
    return min(now - timedelta(days=4), trading)


# 최근에 이미 전달한 항목 키
def delivered_keys(user_id: str) -> set[str]:
    since = memory_since().isoformat()
    if settings.supabase_enabled:
        rows = _sb("GET", "delivered_items", params={
            "user_id": f"eq.{_uid(user_id)}", "delivered_at": f"gte.{since}", "select": "item_key"}).json()
        return {r["item_key"] for r in rows}
    with _lock, _db() as conn:
        rows = conn.execute("SELECT item_key FROM delivered WHERE user_id = ? AND delivered_at >= ?",
                            (user_id, since)).fetchall()
    return {r[0] for r in rows}


# 전달한 항목 기록
def mark_delivered(user_id: str, keys: list[str]) -> None:
    if not keys:
        return
    now = datetime.now(timezone.utc).isoformat()
    if settings.supabase_enabled:
        _sb_upsert("delivered_items", "user_id,item_key",
                   [{"user_id": _uid(user_id), "item_key": k, "delivered_at": now} for k in dict.fromkeys(keys)])
        return
    with _lock, _db() as conn:
        conn.executemany(
            "INSERT INTO delivered (user_id, item_key, delivered_at) VALUES (?, ?, ?)"
            " ON CONFLICT(user_id, item_key) DO UPDATE SET delivered_at = excluded.delivered_at",
            [(user_id, k, now) for k in keys],
        )


# ---------- 하루 알림 상한 (briefing 브랜치에서 가져옴, 2026-12-09) ----------
# 새 표 없이 전달 기록(delivered)에 'push:{한국 날짜}:{알림 키}' 로 남겨 센다 (SQLite·Supabase 둘 다 그대로 쓴다)
def _push_prefix() -> str:
    return f"push:{datetime.now(_KST).date().isoformat()}:"


def pushes_today(user_id: str) -> int:
    p = _push_prefix()
    return sum(1 for k in delivered_keys(user_id) if k.startswith(p))


def claim_push(user_id: str, key: str, cap: int) -> bool:
    """하루 알림 상한에서 한 칸을 쓴다. 오늘 이미 보낸 키면 True(다시 보여줘도 됨), 다 썼으면 False."""
    p = _push_prefix()
    keys = delivered_keys(user_id)
    if p + key in keys:
        return True
    if cap and sum(1 for k in keys if k.startswith(p)) >= cap:
        return False
    mark_delivered(user_id, [p + key])
    return True


# 전달 기록 초기화
def reset_delivered(user_id: str) -> None:
    if settings.supabase_enabled:
        _sb("DELETE", "delivered_items", params={"user_id": f"eq.{_uid(user_id)}"})
        return
    with _lock, _db() as conn:
        conn.execute("DELETE FROM delivered WHERE user_id = ?", (user_id,))


# 저장소가 안 될 때 기본값으로 계속
def or_default(default, fn, *args):
    """대화·브리핑처럼 저장소 없이도 답할 수 있는 곳에서만 쓴다. 설정 화면에 쓰면 기본값이 저장값을 덮을 수 있다."""
    try:
        return fn(*args)
    except httpx.HTTPError as e:  # 문구에 사용자 ID가 든 주소가 있어서 종류만 남긴다
        log.warning("저장소 %s 실패: %s", fn.__name__, type(e).__name__)
        return default
