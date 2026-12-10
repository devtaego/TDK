"""키움 REST API 클라이언트.

- 토큰: POST /oauth2/token (au10001), 응답 token / expires_dt → 캐싱해서 재사용
- 잔고: kt00018 계좌평가잔고내역요청, POST /api/dostk/acnt
- 시세: ka10001 주식기본정보요청, POST /api/dostk/stkinfo
- 일봉: ka10081 주식일봉차트조회요청, POST /api/dostk/chart
- 코스피·코스닥: ka20001 업종현재가요청, POST /api/dostk/sect
- 미국 종목 시세: usa20100 미국주식 현재가 종목정보, POST /api/us/mrkcond

주의: 응답 필드명은 키움 공식 문서(openapi.kiwoom.com) 기준으로 꼭 다시 확인할 것.
종목코드는 'A005930'처럼 접두어가 붙고, 숫자는 '+00071300' 같은 문자열로 온다.
"""
import asyncio
import logging
from datetime import date, datetime, timedelta

import httpx

from ..schemas import Holding, IndexQuote, Quote

log = logging.getLogger("air.kiwoom")

REAL = "https://api.kiwoom.com"
MOCK = "https://mockapi.kiwoom.com"  # 모의투자 (KRX만 지원)
US_EXCHANGES = ["ND", "NY", "NA"]  # 나스닥, 뉴욕, 아멕스


# 키움 숫자 문자열(+, -, 콤마 포함)을 숫자로 바꿈
def _num(v) -> float:
    """'+00071300', '-3.90', '1,234' 같은 값을 숫자로."""
    if v is None:
        return 0.0
    s = str(v).strip().replace(",", "")
    if not s:
        return 0.0
    sign = -1 if s.startswith("-") else 1
    s = s.lstrip("+-").lstrip("0") or "0"
    if s.startswith("."):
        s = "0" + s
    try:
        return sign * float(s)
    except ValueError:
        return 0.0


# 키움 종목코드 앞의 A 접두어 제거
def _code(v: str) -> str:
    v = (v or "").strip()
    return v[1:] if v[:1].isalpha() else v


# 키움 API 오류
class KiwoomError(RuntimeError):
    pass


# 키움 REST 클라이언트 (토큰, 호출 직렬화, 조회 함수 모음)
class KiwoomClient:
    def __init__(self, appkey: str, secretkey: str, use_mock_server: bool = True):
        self.appkey = appkey
        self.secretkey = secretkey
        self.base = MOCK if use_mock_server else REAL
        self._token: str | None = None
        self._token_exp: datetime | None = None
        self._lock = asyncio.Lock()
        self._call_sem = asyncio.Semaphore(1)  # 모의서버는 동시 요청에 429를 주므로 모든 호출을 한 번에 하나씩
        self._us_exchange: dict[str, str] = {}  # 미국 티커 → 찾아낸 거래소
        self._http = httpx.AsyncClient(timeout=10)

    async def _get_token(self) -> str:
        async with self._lock:
            if self._token and self._token_exp and datetime.now() < self._token_exp:
                return self._token
            r = await self._http.post(
                f"{self.base}/oauth2/token",
                headers={"Content-Type": "application/json;charset=UTF-8"},
                json={"grant_type": "client_credentials", "appkey": self.appkey, "secretkey": self.secretkey},
            )
            r.raise_for_status()
            data = r.json()
            if not data.get("token"):
                raise KiwoomError(f"토큰 발급 실패: {data.get('return_msg', data)}")
            self._token = data["token"]
            try:  # 만료 1분 전에 갱신되도록
                exp = datetime.strptime(data.get("expires_dt", ""), "%Y%m%d%H%M%S")
                self._token_exp = exp - timedelta(minutes=1)
            except ValueError:
                self._token_exp = datetime.now() + timedelta(hours=1)
            return self._token

    async def _post(self, path: str, api_id: str, body: dict, retry: bool = True) -> dict:
        token = await self._get_token()
        async with self._call_sem:
            for attempt in range(3):  # 429(요청 과다)면 잠시 쉬고 재시도
                r = await self._http.post(
                    f"{self.base}{path}",
                    headers={
                        "Content-Type": "application/json;charset=UTF-8",
                        "authorization": f"Bearer {token}",
                        "api-id": api_id,
                    },
                    json=body,
                )
                if r.status_code != 429 or attempt == 2:
                    break
                await asyncio.sleep(0.5 * (attempt + 1))
        r.raise_for_status()
        data = r.json()
        if str(data.get("return_code", "0")) != "0":
            if retry and "[8005:" in str(data.get("return_msg")):  # 만료 전에 무효가 된 토큰은 새로 받아 한 번만 더 해본다
                if self._token == token:  # 다른 요청이 이미 새로 받았으면 그대로 쓴다
                    self._token = None
                return await self._post(path, api_id, body, retry=False)
            raise KiwoomError(f"{api_id} 실패: {data.get('return_msg')}")
        return data

    async def stock_info(self, code: str) -> Quote:
        d = await self._post("/api/dostk/stkinfo", "ka10001", {"stk_cd": code})
        if not d.get("stk_nm"):  # 없는 종목코드도 오류 없이 빈 값으로 온다
            raise KiwoomError(f"{code}: 없는 종목")
        return Quote(
            code=code,
            name=d["stk_nm"],
            price=abs(_num(d.get("cur_prc"))),
            change_rate=_num(d.get("flu_rt")),
        )

    async def stock_stats(self, code: str) -> dict[str, float]:
        """PER 같은 수치 (ka10001). 시가총액은 억 원 단위로 온다. 적자 기업의 PER처럼 빈 값은 뺀다. 모의 서버에서 응답 확인."""
        d = await self._post("/api/dostk/stkinfo", "ka10001", {"stk_cd": code})
        out = {k: _num(d.get(k)) for k in ("per", "pbr", "eps", "roe") if str(d.get(k) or "").strip()}
        out |= {name: abs(_num(d.get(k))) for name, k in (("high", "250hgst"), ("low", "250lwst")) if _num(d.get(k))}
        if _num(d.get("mac")):
            out["cap"] = _num(d["mac"]) * 100_000_000
        return out

    async def market_codes(self, mrkt_tp: str) -> set[str]:
        """시장별 상장 종목코드 ka10099. mrkt_tp: 0=코스피, 10=코스닥 (데이터팀 universe 스냅샷과 같은 호출)."""
        return set(await self.market_listing(mrkt_tp))

    async def market_listing(self, mrkt_tp: str) -> dict[str, tuple[str, str]]:
        """시장별 상장 종목 ka10099 → {종목코드: (업종명 upName, 규모 upSizeName)}. 예: ("전기/전자", "대형주").
        응답의 종목 목록 키 이름이 문서마다 달라 첫 번째 리스트 값을 쓴다."""
        d = await self._post("/api/dostk/stkinfo", "ka10099", {"mrkt_tp": mrkt_tp})
        rows = next((v for v in d.values() if isinstance(v, list)), [])
        return {str(r["code"]).strip(): (str(r.get("upName") or "").strip(), str(r.get("upSizeName") or "").strip())
                for r in rows if isinstance(r, dict) and r.get("code")}

    async def index_daily(self, inds_cd: str) -> list[tuple[str, float]]:
        """업종(지수) 일봉 ka20006 첫 쪽: (거래일 YYYYMMDD, 종가), 오래된 것부터. 코스피 001, 코스닥 101.
        종가는 100배 정수로 오지만(데이터팀 09_kiwoom_index_daily) 등락률만 쓰므로 그대로 둔다."""
        d = await self._post("/api/dostk/chart", "ka20006", {"inds_cd": inds_cd, "base_dt": date.today().strftime("%Y%m%d")})
        rows = next((v for v in d.values() if isinstance(v, list)), [])
        return sorted((str(r.get("dt")), abs(_num(r.get("cur_prc")))) for r in rows if isinstance(r, dict) and r.get("dt"))

    async def daily_series(self, code: str) -> list[tuple[str, float]]:
        """한 번 조회로 받을 수 있는 만큼의 (거래일 YYYYMMDD, 종가), 오래된 것 → 최근 (ka10081)."""
        d = await self._post(
            "/api/dostk/chart", "ka10081",
            {"stk_cd": code, "base_dt": date.today().strftime("%Y%m%d"), "upd_stkpc_tp": "1"},
        )
        rows = d.get("stk_dt_pole_chart_qry", []) or []
        return sorted((str(r.get("dt")), abs(_num(r.get("cur_prc")))) for r in rows if r.get("dt"))

    async def regular_closes(self, code: str) -> dict[str, float]:
        """최근 며칠의 KRX 정규장 종가 {거래일 YYYYMMDD: 종가} (ka10080 5분봉 한 번 조회, 수정주가).
        2026-09-14 애프터마켓(16:00~20:00) 시행 뒤 일봉·현재가는 20:00 까지 움직여 15:30 종가가 아니다.
        데이터팀 regular_close.py 와 같은 규칙: 09:00~15:30 라벨 봉의 마지막 종가 (보통 15:30 마감 동시호가 봉)."""
        d = await self._post(
            "/api/dostk/chart", "ka10080",
            {"stk_cd": code, "tic_scope": "5", "upd_stkpc_tp": "1", "base_dt": date.today().strftime("%Y%m%d")},
        )
        return regular_closes_from_bars(next((v for v in d.values() if isinstance(v, list)), []))

    async def indices(self) -> list[IndexQuote]:
        """코스피와 코스닥 지수. 모의 서버에서 응답 확인."""
        return [await self.index_quote(name, market_type, code)
                for name, market_type, code in (("코스피", "0", "001"), ("코스닥", "1", "101"))]

    async def index_quote(self, name: str, market_type: str, inds_cd: str) -> IndexQuote:
        """업종·규모 지수 하나의 현재가 (ka20001). market_type 0=코스피, 1=코스닥. 예: 코스피 소형주 004, 전기/전자 013."""
        d = await self._post("/api/dostk/sect", "ka20001", {"mrkt_tp": market_type, "inds_cd": inds_cd})
        return IndexQuote(name=name, value=abs(_num(d["cur_prc"])), change_rate=_num(d["flu_rt"]))

    async def _us_post(self, path: str, api_id: str, code: str, **body) -> dict:
        """미국 종목 조회에는 거래소가 필요하다. 모르면 차례로 찾아보고, 찾은 거래소를 기억한다."""
        known = self._us_exchange.get(code)
        for exchange in [known] if known else US_EXCHANGES:
            try:
                d = await self._post(path, api_id, {"stex_tp": exchange, "stk_cd": code, **body})
            except KiwoomError as e:
                if "1903" in str(e):  # 이 거래소에 없는 종목
                    continue
                raise
            self._us_exchange[code] = exchange
            return d
        raise KiwoomError(f"{code}: 미국 거래소에서 찾지 못함")

    async def us_quote(self, code: str) -> Quote:
        """미국 종목 현재가 (달러)."""
        d = await self._us_post("/api/us/mrkcond", "usa20100", code)
        return Quote(code=code, name=d.get("stk_nm", code), price=abs(_num(d.get("cur_prc"))),
                     change_rate=_num(d.get("flu_rt")), currency="USD")

    async def us_daily_closes(self, code: str, days: int = 20, before: date | None = None) -> list[float]:
        """미국 종목 일별 종가 (usa06012 미국주식 일봉, before 전날까지, 비우면 오늘 제외, 오래된 것 → 최근). 모의 서버에서 응답 확인."""
        today = date.today().strftime("%Y%m%d")
        d = await self._us_post("/api/us/chart", "usa06012", code, base_dt=today)
        rows = d.get("result_list", []) or []
        end = before.strftime("%Y%m%d") if before else today
        rows = sorted((r for r in rows if r.get("dt", "") < end), key=lambda r: r.get("dt", ""))
        return [abs(_num(r.get("cur_prc"))) for r in rows][-days:]

    async def us_balance(self) -> list[Holding]:
        """미국 보유 종목 (ust21070). 금액은 원화(_krw 필드)로 바꿔 국내 종목과 합산 가능하게 한다."""
        d = await self._post("/api/us/acnt", "ust21070", {"stex_tp": "", "stk_cd": ""})
        rows = [r for r in d.get("result_list") or [] if r.get("stk_cd")]
        holdings = [
            Holding(
                code=row["stk_cd"],
                name=row.get("frgn_stk_nm") or row["stk_cd"],
                qty=int(_num(row.get("qty"))),
                avg_price=abs(_num(row.get("frgn_stk_book_uv_krw"))),
                price=abs(_num(row.get("now_pric_krw"))),
                change_rate=0.0,
            )
            for row in rows
        ]
        return await self._fill_rates(holdings, self.us_quote)

    async def balance(self) -> list[Holding]:
        d = await self._post("/api/dostk/acnt", "kt00018", {"qry_tp": "1", "dmst_stex_tp": "KRX"})
        rows = d.get("acnt_evlt_remn_indv_tot", []) or []
        holdings = []
        for row in rows:
            code = _code(row.get("stk_cd", ""))
            holdings.append(
                Holding(
                    code=code,
                    name=row.get("stk_nm", code),
                    qty=int(_num(row.get("rmnd_qty"))),
                    avg_price=abs(_num(row.get("pur_pric"))),
                    price=abs(_num(row.get("cur_prc"))),
                    change_rate=0.0,
                )
            )
        return await self._fill_rates(holdings, self.stock_info)

    async def _fill_rates(self, holdings: list[Holding], get_quote) -> list[Holding]:
        """잔고 응답에는 당일 등락률이 없어서 시세 조회로 채운다 (호출은 _post에서 한 번에 하나씩 나간다)."""
        quotes = await asyncio.gather(*(get_quote(h.code) for h in holdings), return_exceptions=True)
        for h, q in zip(holdings, quotes):
            if isinstance(q, Quote):
                h.change_rate = q.change_rate
            else:  # 실패를 조용히 0.0으로 두지 않고 로그로 남김
                log.warning("%s 등락률 조회 실패: %s", h.code, q)
        return holdings

    async def daily_closes(self, code: str, days: int = 20, before: date | None = None) -> list[float]:
        """before 전날까지의 종가 (비우면 오늘 제외, 오래된 것 → 최근)."""
        d = await self._post(
            "/api/dostk/chart",
            "ka10081",
            {"stk_cd": code, "base_dt": date.today().strftime("%Y%m%d"), "upd_stkpc_tp": "1"},
        )
        rows = d.get("stk_dt_pole_chart_qry", []) or []  # 최신 → 과거 순
        end = (before or date.today()).strftime("%Y%m%d")
        closes = [abs(_num(r.get("cur_prc"))) for r in rows if r.get("dt", "") < end]
        return list(reversed(closes[:days]))

    async def aclose(self):
        await self._http.aclose()


REGULAR_FIRST, REGULAR_LAST = "0900", "1530"  # 봉 시작 라벨 기준 (데이터팀 regular_close.py)


def regular_closes_from_bars(rows: list[dict]) -> dict[str, float]:
    """5분봉 행(cntr_tm YYYYMMDDHHMMSS, cur_prc) → {거래일: 정규장 마지막 봉 종가}. 애프터마켓 봉은 뺀다."""
    last: dict[str, tuple[str, float]] = {}
    for r in rows:
        tm = str(r.get("cntr_tm") or "")
        if len(tm) < 12 or not (REGULAR_FIRST <= tm[8:12] <= REGULAR_LAST):
            continue
        price = abs(_num(r.get("cur_prc")))
        if price and (tm[:8] not in last or tm > last[tm[:8]][0]):
            last[tm[:8]] = (tm, price)
    return {d: p for d, (_, p) in last.items()}
