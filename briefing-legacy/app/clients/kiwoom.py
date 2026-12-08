"""키움 REST API 클라이언트.

- 토큰: POST /oauth2/token (au10001), 응답 token / expires_dt → 캐싱해서 재사용
- 잔고: kt00018 계좌평가잔고내역요청, POST /api/dostk/acnt
- 시세: ka10001 주식기본정보요청, POST /api/dostk/stkinfo
- 일봉: ka10081 주식일봉차트조회요청, POST /api/dostk/chart
- 투자자별 순매수: ka10059 종목별투자자기관별요청, POST /api/dostk/stkinfo (금액 백만원, 부호 포함)
- 호가: ka10004 주식호가요청, POST /api/dostk/mrkcond (1단계 sel_fpr_bid/buy_fpr_bid, 2~10단계 sel_Nth_pre_bid)
- 모의계좌 주문: kt10000 매수 / kt10001 매도 / kt10003 취소, POST /api/dostk/ordr (응답 ord_no). 모의투자 서버에서만 호출한다
- 미국 종목 시세: usa20100 미국주식 현재가 종목정보, POST /api/us/mrkcond (지수 추종 ETF 조회용)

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


def _code(v: str) -> str:
    v = (v or "").strip()
    return v[1:] if v[:1].isalpha() else v


def _us_exchange(name: str) -> str:
    """잔고 응답의 거래소 이름(stex_nm)을 시세 TR의 거래소 코드로. 모르면 나스닥(ND)."""
    n = (name or "").upper()
    if "NYSE" in n and "AMERICAN" not in n and "AMEX" not in n:
        return "NY"
    if "AMEX" in n or "AMERICAN" in n:
        return "NA"
    return "ND"


class KiwoomError(RuntimeError):
    pass


class KiwoomClient:
    def __init__(self, appkey: str, secretkey: str, use_mock_server: bool = True):
        self.appkey = appkey
        self.secretkey = secretkey
        self.base = MOCK if use_mock_server else REAL
        self._token: str | None = None
        self._token_exp: datetime | None = None
        self._lock = asyncio.Lock()
        self.us_exchange: dict[str, str] = {}  # 미국 보유 종목 티커 → 거래소(ND/NY/NA). 잔고를 받을 때 채운다
        self._call_sem = asyncio.Semaphore(1)  # 모의서버는 동시 요청에 429를 주므로 모든 호출을 한 번에 하나씩
        # 호출 사이 최소 간격. 모의서버는 연달아 부르면 429가 자주 나서(실측 9번 중 4번), 미리 띄워 재시도 대기를 줄인다
        self._gap = 0.25 if use_mock_server else 0.06
        self._last = 0.0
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

    async def _post(self, path: str, api_id: str, body: dict) -> dict:
        token = await self._get_token()
        async with self._call_sem:
            for attempt in range(3):  # 429(요청 과다)면 잠시 쉬고 재시도
                wait = self._last + self._gap - asyncio.get_running_loop().time()
                if wait > 0:
                    await asyncio.sleep(wait)
                r = await self._http.post(
                    f"{self.base}{path}",
                    headers={
                        "Content-Type": "application/json;charset=UTF-8",
                        "authorization": f"Bearer {token}",
                        "api-id": api_id,
                    },
                    json=body,
                )
                self._last = asyncio.get_running_loop().time()
                if r.status_code != 429 or attempt == 2:
                    break
                await asyncio.sleep(0.5 * (attempt + 1))
        r.raise_for_status()
        data = r.json()
        if str(data.get("return_code", "0")) != "0":
            raise KiwoomError(f"{api_id} 실패: {data.get('return_msg')}")
        return data

    async def stock_info(self, code: str) -> Quote:
        d = await self._post("/api/dostk/stkinfo", "ka10001", {"stk_cd": code})
        return Quote(
            code=code,
            name=d.get("stk_nm", code),
            price=abs(_num(d.get("cur_prc"))),
            change_rate=_num(d.get("flu_rt")),
        )

    async def market_codes(self, mrkt_tp: str) -> set[str]:
        """시장별 상장 종목코드 ka10099. mrkt_tp: 0=코스피, 10=코스닥 (데이터팀 universe 스냅샷과 같은 호출).
        응답의 종목 목록 키 이름이 문서마다 달라 첫 번째 리스트 값을 쓴다."""
        d = await self._post("/api/dostk/stkinfo", "ka10099", {"mrkt_tp": mrkt_tp})
        rows = next((v for v in d.values() if isinstance(v, list)), [])
        return {str(r.get("code", "")).strip() for r in rows if isinstance(r, dict) and r.get("code")}

    async def index_daily(self, inds_cd: str) -> list[tuple[str, float]]:
        """업종(지수) 일봉 ka20006 첫 쪽: (거래일 YYYYMMDD, 종가), 오래된 것부터. 코스피 001, 코스닥 101.
        종가는 100배 정수로 오지만(데이터팀 09_kiwoom_index_daily) 등락률만 쓰므로 그대로 둔다."""
        d = await self._post("/api/dostk/chart", "ka20006", {"inds_cd": inds_cd, "base_dt": date.today().strftime("%Y%m%d")})
        rows = next((v for v in d.values() if isinstance(v, list)), [])
        return sorted((str(r.get("dt")), abs(_num(r.get("cur_prc")))) for r in rows if isinstance(r, dict) and r.get("dt"))

    async def sector_index(self, mrkt_tp: str, inds_cd: str, name: str) -> IndexQuote:
        """업종(지수) 현재가 ka20001. 코스피 mrkt_tp=0·inds_cd=001, 코스닥 mrkt_tp=1·inds_cd=101.
        cur_prc는 부호가 붙은 지수값(예: "-2394.49")이라 절댓값, flu_rt는 등락률(%)."""
        d = await self._post("/api/dostk/sect", "ka20001", {"mrkt_tp": mrkt_tp, "inds_cd": inds_cd})
        return IndexQuote(name=name, value=abs(_num(d.get("cur_prc"))), change_rate=_num(d.get("flu_rt")))

    async def us_quote(self, code: str, exchange: str) -> IndexQuote:
        """미국 종목 현재가. exchange: ND=NASDAQ, NY=NYSE, NA=AMEX (QQQ=ND, SPY/DIA=NY로 확인됨)."""
        d = await self._post("/api/us/mrkcond", "usa20100", {"stex_tp": exchange, "stk_cd": code})
        return IndexQuote(name=d.get("stk_nm", code), value=abs(_num(d.get("cur_prc"))), change_rate=_num(d.get("flu_rt")))

    async def us_daily_series(self, ticker: str, exchange: str | None = None) -> list[tuple[str, float]]:
        """미국 종목 (거래일 YYYYMMDD, 종가 USD), 오래된 것 → 최근 (usa06012 미국주식 일봉).
        거래소를 안 주면 잔고에서 본 거래소, 그것도 없으면 나스닥(ND)."""
        exchange = exchange or self.us_exchange.get(ticker, "ND")
        d = await self._post("/api/us/chart", "usa06012",
                             {"stex_tp": exchange, "stk_cd": ticker, "base_dt": date.today().strftime("%Y%m%d")})
        rows = d.get("result_list", []) or []
        return sorted((str(r.get("dt")), abs(_num(r.get("cur_prc")))) for r in rows if r.get("dt"))

    async def us_daily_closes(self, ticker: str, days: int = 20, exchange: str | None = None) -> list[float]:
        """미국 종목 일별 종가 (오늘 제외, 오래된 것 → 최근). 팀 backend 브랜치에서 모의 서버 응답 확인."""
        today = date.today().strftime("%Y%m%d")
        return [c for d, c in await self.us_daily_series(ticker, exchange) if d != today][-days:]

    async def us_balance(self) -> list[Holding]:
        """미국 보유 종목 (ust21070). 금액은 원화(_krw 필드)로 바꿔 국내 종목과 합산 가능하게 한다."""
        d = await self._post("/api/us/acnt", "ust21070", {"stex_tp": "", "stk_cd": ""})
        rows = [r for r in (d.get("result_list", []) or []) if r.get("stk_cd")]
        holdings = [
            Holding(code=row.get("stk_cd", ""), name=row.get("frgn_stk_nm") or row.get("stk_cd", ""),
                    qty=int(_num(row.get("qty"))), avg_price=abs(_num(row.get("frgn_stk_book_uv_krw"))),
                    price=abs(_num(row.get("now_pric_krw"))), change_rate=0.0)
            for row in rows
        ]
        for h, r in zip(holdings, rows):
            self.us_exchange[h.code] = _us_exchange(r.get("stex_nm", ""))
        quotes = await asyncio.gather(*(self.us_quote(h.code, self.us_exchange[h.code]) for h in holdings),
                                      return_exceptions=True)
        for h, q in zip(holdings, quotes):
            if isinstance(q, IndexQuote):
                h.change_rate = q.change_rate
            else:
                log.warning("%s 미국 등락률 조회 실패: %s", h.code, q)
        return holdings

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
                    change_rate=0.0,  # 잔고 응답엔 당일 등락률이 없어 ka10001로 채운다
                )
            )
        # 당일 등락률 채우기 (호출은 _post에서 한 번에 하나씩 처리됨)
        quotes = await asyncio.gather(*(self.stock_info(h.code) for h in holdings), return_exceptions=True)
        for h, q in zip(holdings, quotes):
            if isinstance(q, Quote):
                h.change_rate = q.change_rate
            else:  # 실패를 조용히 0.0으로 두지 않고 로그로 남김
                log.warning("%s 등락률 조회 실패: %s", h.code, q)
        return holdings

    async def daily_closes(self, code: str, days: int = 20) -> list[float]:
        """오늘을 제외한 과거 종가 (오래된 것 → 최근)."""
        d = await self._post(
            "/api/dostk/chart",
            "ka10081",
            {"stk_cd": code, "base_dt": date.today().strftime("%Y%m%d"), "upd_stkpc_tp": "1"},
        )
        rows = d.get("stk_dt_pole_chart_qry", []) or []  # 최신 → 과거 순
        today = date.today().strftime("%Y%m%d")
        closes = [abs(_num(r.get("cur_prc"))) for r in rows if r.get("dt") != today]
        return list(reversed(closes[:days]))

    async def daily_series(self, code: str) -> list[tuple[str, float]]:
        """한 번 조회로 받을 수 있는 만큼의 (거래일 YYYYMMDD, 종가), 오래된 것 → 최근. 과거 공시 반응 분석용."""
        d = await self._post(
            "/api/dostk/chart",
            "ka10081",
            {"stk_cd": code, "base_dt": date.today().strftime("%Y%m%d"), "upd_stkpc_tp": "1"},
        )
        rows = d.get("stk_dt_pole_chart_qry", []) or []
        return sorted((str(r.get("dt")), abs(_num(r.get("cur_prc")))) for r in rows if r.get("dt"))

    async def daily_amounts(self, code: str) -> list[tuple[str, float]]:
        """(거래일 YYYYMMDD, 거래대금 백만원), 오래된 것부터 (ka10081 trde_prica — 데이터팀 hist_daily amount_mil 과 같은 칸)."""
        d = await self._post(
            "/api/dostk/chart", "ka10081",
            {"stk_cd": code, "base_dt": date.today().strftime("%Y%m%d"), "upd_stkpc_tp": "1"},
        )
        rows = d.get("stk_dt_pole_chart_qry", []) or []
        return sorted((str(r.get("dt")), abs(_num(r.get("trde_prica")))) for r in rows if r.get("dt") and r.get("trde_prica"))

    async def investor_flow(self, code: str) -> list[dict]:
        """일자별 투자자 순매수 금액(백만원), 최신 → 과거. [{dt, ind, frgn, orgn}]

        ka10059 응답 목록 stk_invsr_orgn의 ind_invsr(개인)·frgnr_invsr(외국인)·orgn(기관계).
        필드가 없으면 빈 목록 (실응답으로 확인 전까지는 조용히 빠지게).
        """
        d = await self._post("/api/dostk/stkinfo", "ka10059", {
            "dt": date.today().strftime("%Y%m%d"), "stk_cd": code,
            "amt_qty_tp": "1", "trde_tp": "0", "unit_tp": "1000",
        })
        out = []
        for r in d.get("stk_invsr_orgn", []) or []:
            if not r.get("dt") or "frgnr_invsr" not in r:
                continue
            out.append({"dt": str(r["dt"]), "ind": _num(r.get("ind_invsr")),
                        "frgn": _num(r.get("frgnr_invsr")), "orgn": _num(r.get("orgn"))})
        return sorted(out, key=lambda x: x["dt"], reverse=True)

    async def orderbook(self, code: str) -> dict:
        """10단계 호가. {'ask': [(가격, 잔량)...] 1단계부터, 'bid': [...], 'time': 기준시각}"""
        d = await self._post("/api/dostk/mrkcond", "ka10004", {"stk_cd": code})

        def side(pre: str) -> list[tuple[float, float]]:
            out = []
            for n in range(1, 11):
                p, q = (f"{pre}_fpr_bid", f"{pre}_fpr_req") if n == 1 else (f"{pre}_{n}th_pre_bid", f"{pre}_{n}th_pre_req")
                price = abs(_num(d.get(p)))
                if price > 0:
                    out.append((price, abs(_num(d.get(q)))))
            return out
        return {"ask": side("sel"), "bid": side("buy"), "time": d.get("bid_req_base_tm", "")}

    async def place_order(self, side: str, code: str, qty: int, price: float | None) -> dict:
        """모의계좌 현금 주문. price=None이면 시장가. 접수만 확인한다(체결 아님)."""
        if self.base != MOCK:
            raise KiwoomError("실전 서버에서는 주문하지 않아요")
        body = {"dmst_stex_tp": "KRX", "stk_cd": code, "ord_qty": str(int(qty)),
                "ord_uv": "" if price is None else str(int(price)), "trde_tp": "3" if price is None else "0", "cond_uv": ""}
        d = await self._post("/api/dostk/ordr", "kt10000" if side == "buy" else "kt10001", body)
        return {"ord_no": d.get("ord_no", ""), "msg": d.get("return_msg", "")}

    async def cancel_order(self, code: str, ord_no: str) -> dict:
        """모의계좌 미체결 잔량 전부 취소 (cncl_qty '0')."""
        if self.base != MOCK:
            raise KiwoomError("실전 서버에서는 주문하지 않아요")
        d = await self._post("/api/dostk/ordr", "kt10003",
                             {"dmst_stex_tp": "KRX", "orig_ord_no": ord_no, "stk_cd": code, "cncl_qty": "0"})
        return {"ord_no": d.get("ord_no", ""), "msg": d.get("return_msg", "")}

    async def aclose(self):
        await self._http.aclose()
