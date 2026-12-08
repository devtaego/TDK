"""실시간 체결 시세와 장중 이상 변동 알림.

키움 웹소켓(주식체결 0B)에 보유·관심 종목을 등록하고, 체결이 올 때마다 앱(/v1/stream, SSE)으로 밀어준다.
같은 흐름에서 장중 이상 변동(평소 하루 변동폭 대비)을 판정해 알림 이벤트도 보낸다.

규격 (키움 REST API 실시간 시세. 필드는 openapi.kiwoom.com 공식 문서로 다시 확인할 것)
- 주소: wss://api.kiwoom.com:10000/api/dostk/websocket (모의: mockapi.kiwoom.com)
- 접속 직후 {"trnm":"LOGIN","token":<접근토큰>} → return_code 0 이면 성공
- 등록 {"trnm":"REG","grp_no":"1","refresh":"1","data":[{"item":[종목코드...],"type":["0B"]}]}
- 서버가 보내는 PING 은 받은 그대로 돌려보내야 연결이 유지된다
- 체결 {"trnm":"REAL","data":[{"type":"0B","item":"005930","values":{"10":현재가,"12":등락율,"20":체결시간 HHMMSS}}]}

앱이 하나도 안 보고 있으면 1분 뒤 연결을 끊어 키움 연결 수를 아낀다.

장중 이상 변동의 정본은 데이터팀 흐름 6(data_analysis flows/06-anomaly-intraday, v4b)이다.
  - 흐름 6 기준(air.intraday_baselines)이 있는 종목은 여기서 판정하지 않고, 팀이 air.anomaly_signals 에
    signal_scope='intraday' 로 넣은 알림을 1분마다 읽어 그대로 내보낸다
  - 기준이 없는 종목(코스닥·미분류·신규 상장 등)만 아래 intraday_alert(20일 변동폭 2.5배 & 3%)로 대신한다
"""
from __future__ import annotations

import asyncio
import json
import logging
import ssl
import time
from datetime import date

from ..analysis import anomaly, team_anomaly
from ..config import settings
from ..speech import move

log = logging.getLogger("air.realtime")


def _ssl_ctx() -> ssl.SSLContext:
    """certifi CA 묶음으로 검증한다. python.org 맥 파이썬은 시스템 인증서를 못 읽어 CERTIFICATE_VERIFY_FAILED가 난다."""
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()

WS_REAL = "wss://api.kiwoom.com:10000/api/dostk/websocket"
WS_MOCK = "wss://mockapi.kiwoom.com:10000/api/dostk/websocket"
IDLE_CLOSE = 60  # 구독자가 없으면 이 시간(초) 뒤 연결 종료


def _num(v) -> float:
    s = str(v or "").strip().replace(",", "")
    try:
        return float(s) if s not in ("", "+", "-") else 0.0
    except ValueError:
        return 0.0


def parse_real(msg: dict) -> list[dict]:
    """REAL 메시지 → [{code, price, change_rate, time}] (0B 주식체결만)."""
    if msg.get("trnm") != "REAL":
        return []
    out = []
    for d in msg.get("data") or []:
        if d.get("type") != "0B":
            continue
        v = d.get("values") or {}
        code = str(d.get("item", "")).split("_")[0].lstrip("A")
        price = abs(_num(v.get("10")))
        if not code or price <= 0:
            continue
        t = str(v.get("20", ""))
        out.append({"code": code, "price": price, "change_rate": _num(v.get("12")),
                    "time": f"{t[:2]}:{t[2:4]}:{t[4:6]}" if len(t) >= 6 else ""})
    return out


def josa_ga(name: str) -> str:
    ch = name[-1]
    has = "가" <= ch <= "힣" and (ord(ch) - 0xAC00) % 28 != 0
    return name + ("이" if has else "가")


def intraday_alert(name: str, rate: float, daily_vol: float) -> str | None:
    """장중 등락률이 평소 하루 변동폭의 2.5배 이상이고 3% 이상이면 알림 문장. 예측·추천 없이 사실만."""
    if daily_vol <= 0:
        return None
    z = rate / daily_vol
    if abs(z) < anomaly.Z_THRESHOLD or abs(rate) < anomaly.MIN_MOVE:
        return None
    return (f"{josa_ga(name)} 지금 {move(rate)}. 평소 하루 변동폭의 약 {abs(z):.1f}배로 크게 움직이고 있어요. "
            + anomaly.local_note("normal"))


class Realtime:
    def __init__(self):
        self.last: dict[str, dict] = {}
        self.names: dict[str, str] = {}
        self.vol: dict[str, float] = {}
        self.codes: set[str] = set()
        self.alerted: set[tuple] = set()  # (날짜, 종목, 방향) 하루 한 번
        self.alerts: list[dict] = []  # 오늘 보낸 알림. 나중에 연결한 화면에도 최근 것을 보여준다
        self.subs: set[asyncio.Queue] = set()
        self.status = "off"  # off / connecting / live / error
        self._task: asyncio.Task | None = None
        self._ws = None
        self._idle_since: float | None = None
        self.team_covered: set[str] = set()  # 흐름 6 이 판정하는 종목 (자체 판정 끔)
        self._team_seen: set[str] = set()  # 이미 내보낸 팀 알림 signal_id
        self._team_task: asyncio.Task | None = None

    # ----- 구독자 -----
    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=500)
        self.subs.add(q)
        self._idle_since = None
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self.subs.discard(q)
        if not self.subs:
            self._idle_since = time.time()

    def publish(self, event: str, data: dict) -> None:
        for q in list(self.subs):
            try:
                q.put_nowait((event, data))
            except asyncio.QueueFull:  # 느린 화면은 오래된 걸 버리고 최신만
                try:
                    q.get_nowait()
                    q.put_nowait((event, data))
                except Exception:
                    pass

    # ----- 체결 처리 -----
    def on_tick(self, tick: dict) -> None:
        code = tick["code"]
        self.last[code] = tick
        self.publish("quote", tick)
        name = self.names.get(code, code)
        if code in self.team_covered:  # 데이터팀 장중 판정이 도는 종목: 팀 알림만 쓴다 (_poll_team)
            return
        text = intraday_alert(name, tick["change_rate"], self.vol.get(code, 0.0))
        if text:
            key = (date.today().isoformat(), code, "up" if tick["change_rate"] > 0 else "down")
            if key not in self.alerted:
                self.alerted.add(key)
                a = {"code": code, "name": name, "change_rate": tick["change_rate"],
                     "z": round(tick["change_rate"] / self.vol[code], 1), "speech": text, "date": key[0],
                     "source": "local"}
                self.alerts = [x for x in self.alerts if x["date"] == key[0]][-9:] + [a]
                self.publish("alert", a)

    # ----- 연결 -----
    async def ensure(self, codes: dict[str, str]) -> None:
        """codes: {종목코드: 이름}. 필요하면 연결을 열고, 새 종목은 추가 등록한다."""
        if not settings.kiwoom_enabled:
            return
        from .market import market
        codes = {c: n for c, n in codes.items() if c.isdigit()}  # 0B 실시간은 국내 종목만 (미국 티커 제외)
        self.names.update(codes)
        new = set(codes) - self.codes
        for c in new:  # 장중 이상 변동 기준: 최근 20일 일간 변동폭
            if c not in self.vol:
                try:
                    a = anomaly.detect(await market.history(c), 0.0)
                    if a.daily_vol:
                        self.vol[c] = a.daily_vol
                except Exception as e:
                    log.warning("%s 변동폭 계산 실패: %s", c, e)
        self.codes |= new
        if new and settings.air_db_enabled:
            try:
                self.team_covered = await market.intraday_covered(sorted(self.codes))
            except Exception as e:
                log.warning("팀 장중 판정 대상 조회 실패: %s", e)
            if self._team_task is None or self._team_task.done():
                self._team_task = asyncio.create_task(self._poll_team())
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run())
        elif new and self._ws is not None:
            await self._register(sorted(new))

    def on_team_signal(self, row: dict) -> None:
        """흐름 6 알림 한 건을 화면으로. 같은 signal_id 는 한 번만."""
        sid = row.get("signal_id") or f"{row['symbol']}:{row['trade_date']}:{row['direction']}:{row.get('bar_time')}"
        if sid in self._team_seen:
            return
        self._team_seen.add(sid)
        code = row["symbol"]
        name = self.names.get(code, code)
        day = str(row["trade_date"])
        a = {"code": code, "name": name, "change_rate": (row.get("stock_return") or 0) * 100,
             "z": row.get("z_score"), "speech": team_anomaly.speech(row, name), "date": day,
             "source": "team", "bar_time": row.get("bar_time")}
        self.alerts = [x for x in self.alerts if x["date"] == day][-9:] + [a]
        self.publish("alert", a)

    async def _poll_team(self, interval: float = 60) -> None:
        """장중에 흐름 6 알림을 1분마다 읽는다. 구독자가 없거나 장이 끝나면 멈춘다."""
        from datetime import datetime
        from zoneinfo import ZoneInfo
        from .market import market
        kst = ZoneInfo("Asia/Seoul")
        while self.subs or (self._idle_since and time.time() - self._idle_since <= IDLE_CLOSE):
            now = datetime.now(kst)
            if team_anomaly.kr_session_open(now) or now.hour == 15:
                try:
                    rows = await market.anomaly_signals(sorted(self.codes), days=0)
                    for r in sorted((r for r in rows if r["signal_scope"] == "intraday"
                                     and str(r["trade_date"]) == now.date().isoformat()),
                                    key=lambda r: r.get("bar_time") or ""):
                        self.on_team_signal(r)
                except Exception as e:
                    log.warning("팀 장중 알림 조회 실패: %s", e)
            await asyncio.sleep(interval)

    async def _register(self, codes: list[str]) -> None:
        if codes:
            await self._ws.send(json.dumps({"trnm": "REG", "grp_no": "1", "refresh": "1",
                                            "data": [{"item": codes, "type": ["0B"]}]}))

    async def _run(self) -> None:
        import websockets
        from .market import market

        backoff = 1
        url = WS_MOCK if settings.kiwoom_use_mock_server else WS_REAL
        while True:
            if not self.subs and self._idle_since and time.time() - self._idle_since > IDLE_CLOSE:
                break
            try:
                self.status = "connecting"
                token = await market.kiwoom._get_token()
                async with websockets.connect(url, ping_interval=None, open_timeout=10, ssl=_ssl_ctx()) as ws:
                    self._ws = ws
                    await ws.send(json.dumps({"trnm": "LOGIN", "token": token}))
                    while True:
                        try:
                            msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=30))
                        except asyncio.TimeoutError:  # 장 마감 등으로 조용할 때: 구독자가 없으면 끝낸다
                            if not self.subs and self._idle_since and time.time() - self._idle_since > IDLE_CLOSE:
                                break
                            continue
                        if msg.get("trnm") == "PING":
                            await ws.send(json.dumps(msg))
                            continue
                        if msg.get("trnm") == "LOGIN":
                            if str(msg.get("return_code")) != "0":
                                raise RuntimeError(f"실시간 로그인 실패: {msg.get('return_msg')}")
                            await self._register(sorted(self.codes))
                            self.status, backoff = "live", 1
                            self.publish("status", {"status": "live"})
                            continue
                        if msg.get("trnm") == "REG" and str(msg.get("return_code")) != "0":
                            log.warning("실시간 등록 실패: %s", msg.get("return_msg"))
                        for tick in parse_real(msg):
                            self.on_tick(tick)
                        if not self.subs and self._idle_since and time.time() - self._idle_since > IDLE_CLOSE:
                            break
                break
            except Exception as e:
                self.status = "error"
                self.publish("status", {"status": "error"})
                log.warning("실시간 시세 연결 오류: %s (%s초 뒤 재시도)", e, backoff)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 60)
            finally:
                self._ws = None
        self.status = "off"


realtime = Realtime()
