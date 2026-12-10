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
import time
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


# 키움 호출 줄: 동시에 여러 폰이 열려도 서버가 밀려 멈추지 않도록 대기 수·대기 시간에 상한
MAX_QUEUE = 16
QUEUE_WAIT = 8.0


class KiwoomError(RuntimeError):
    pass


class KiwoomClient:
    def __init__(self, appkey: str, secretkey: str, use_mock_server: bool = True):
        self.appkey = appkey
        self.secretkey = secretkey
        self.base = MOCK if use_mock_server else REAL
        self._token: str | None = None
        self._us_ex: dict[str, str] = {}  # 미국 티커 → 찾아낸 거래소
        self._token_exp: datetime | None = None
        self._lock = asyncio.Lock()
        self._call_sem = asyncio.Semaphore(1)  # 모의서버는 동시 요청에 429를 주므로 모든 호출을 한 번에 하나씩
        # 호출 사이 최소 간격. 모의서버는 연달아 부르면 429가 자주 나서(실측 9번 중 4번), 미리 띄워 재시도 대기를 줄인다
        self._gap = 0.25 if use_mock_server else 0.06
        self._last = 0.0
        self._http = httpx.AsyncClient(timeout=httpx.Timeout(6, connect=3))
        self._recent_q: dict[str, tuple[float, Quote]] = {}  # 종목코드 → (받은 시각, 시세)
        self._waiting = 0  # 줄 선 호출 수: 너무 길면 바로 실패시켜 서버가 밀려 멈추지 않게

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
        if self._waiting >= MAX_QUEUE:
            raise KiwoomError(f"{api_id} 대기 초과(요청이 몰림)")
        self._waiting += 1
        try:
            await asyncio.wait_for(self._call_sem.acquire(), QUEUE_WAIT)
        except asyncio.TimeoutError:
            raise KiwoomError(f"{api_id} 대기 시간 초과") from None
        finally:
            self._waiting -= 1
        try:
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
        finally:
            self._call_sem.release()
        r.raise_for_status()
        data = r.json()
        if str(data.get("return_code", "0")) != "0":
            raise KiwoomError(f"{api_id} 실패: {data.get('return_msg')}")
        return data

    async def stock_list(self, mrkt_tp: str) -> list[dict]:
        """ka10099 종목정보 리스트 (0 코스피, 10 코스닥, 8 ETF, 60 ETN). 이 TR만 응답 필드가 camelCase(code, name, state…).
        cont-yn이 Y면 next-key로 이어 받는다."""
        token = await self._get_token()
        out: list[dict] = []
        cont, nkey = "N", ""
        for _ in range(30):
            async with self._call_sem:
                wait = self._last + self._gap - asyncio.get_running_loop().time()
                if wait > 0:
                    await asyncio.sleep(wait)
                h = {"Content-Type": "application/json;charset=UTF-8", "authorization": f"Bearer {token}", "api-id": "ka10099"}
                if cont == "Y":
                    h.update({"cont-yn": "Y", "next-key": nkey})
                r = await self._http.post(f"{self.base}/api/dostk/stkinfo", headers=h, json={"mrkt_tp": mrkt_tp})
                self._last = asyncio.get_running_loop().time()
            r.raise_for_status()
            d = r.json()
            if str(d.get("return_code", "0")) != "0":
                raise KiwoomError(f"ka10099 실패: {d.get('return_msg')}")
            out += d.get("list") or []
            cont, nkey = r.headers.get("cont-yn", "N"), r.headers.get("next-key", "")
            if cont != "Y" or not nkey:
                break
        return out

    async def stock_info(self, code: str) -> Quote:
        d = await self._post("/api/dostk/stkinfo", "ka10001", {"stk_cd": code})
        price, rate = abs(_num(d.get("cur_prc"))), _num(d.get("flu_rt"))
        # 장 마감 뒤 모의투자 서버는 cur_prc가 등락률(flu_rt)·잔고 현재가와 다른 값(호가 쪽)으로 오는 경우가 있음 (12/09 확인: 186,200 vs 잔고 187,000·+0.38%).
        # 기준가(base_pric)+전일대비(pred_pre)가 있으면 그 값과 맞춰 봄: 0.2% 넘게 다르면 등락률과 맞는 쪽을 씀 (답·주문 화면·잔고가 같은 값을 말하게)
        base, diff = abs(_num(d.get("base_pric"))), _num(d.get("pred_pre"))
        if base > 0 and diff and price > 0:
            implied = base + diff
            if abs(implied - price) / price > 0.002 and abs((implied / base - 1) * 100 - rate) < 0.05:
                log.info("ka10001 %s cur_prc %r → %r (base %r pred %r flu %r)", code, price, implied, base, diff, rate)
                price = implied
        if not rate and base > 0 and price > 0 and abs(price / base - 1) > 0.0005:
            # 등락률이 비어 0으로 온 응답: '보합'이라고 잘못 말하지 않게 기준가로 계산
            rate = round((price / base - 1) * 100, 2)
        q = Quote(code=code, name=d.get("stk_nm", code), price=price, change_rate=rate)
        self.__dict__.setdefault("_recent_q", {})[code] = (time.monotonic(), q)
        return q

    async def _quote_for_balance(self, code: str) -> Quote:
        """잔고 등락률 채우기용 시세: 30초 안에 받은 시세(보유 종목 미리 받기·시세 질문)가 있으면 다시 부르지 않는다.
        잔고를 받을 때마다 보유 종목 수만큼 ka10001이 줄 서서 키움 대기열이 밀리던 것을 줄임."""
        hit = self.__dict__.get("_recent_q", {}).get(code)
        if hit and time.monotonic() - hit[0] < 30:
            return hit[1]
        return await self.stock_info(code)

    async def sector_index(self, mrkt_tp: str, inds_cd: str, name: str) -> IndexQuote:
        """업종(지수) 현재가 ka20001. 코스피 mrkt_tp=0·inds_cd=001, 코스닥 mrkt_tp=1·inds_cd=101.
        cur_prc는 부호가 붙은 지수값(예: "-2394.49")이라 절댓값, flu_rt는 등락률(%)."""
        d = await self._post("/api/dostk/sect", "ka20001", {"mrkt_tp": mrkt_tp, "inds_cd": inds_cd})
        return IndexQuote(name=name, value=abs(_num(d.get("cur_prc"))), change_rate=_num(d.get("flu_rt")))

    # ----- 시장 한눈에 재료 (응답 모양은 실제 호출로 확인: 2026-12-08) -----
    async def all_sector_index(self, inds_cd: str) -> list[dict]:
        """전업종지수 ka20003. inds_cd 001=코스피, 101=코스닥. 첫 줄이 종합지수 (rising/stdns/fall = 오른·보합·떨어진 종목 수)."""
        d = await self._post("/api/dostk/sect", "ka20003", {"inds_cd": inds_cd})
        return d.get("all_inds_idex") or []

    async def theme_groups(self) -> list[dict]:
        """테마그룹별 ka90001. 오늘 등락률 기준 (thema_nm, flu_rt, stk_num, main_stk)."""
        d = await self._post("/api/dostk/thme", "ka90001", {"qry_tp": "0", "date_tp": "1", "flu_pl_amt_tp": "3", "stex_tp": "1"})
        return d.get("thema_grp") or []

    async def foreign_inst_top(self, mrkt_tp: str = "001") -> list[dict]:
        """외국인·기관 매매 상위 ka90009 (한 줄에 외국인 순매도/순매수, 기관 순매도/순매수 종목)."""
        d = await self._post("/api/dostk/rkinfo", "ka90009", {"mrkt_tp": mrkt_tp, "amt_qty_tp": "1", "qry_dt_tp": "0", "stex_tp": "1"})
        return d.get("frgnr_orgn_trde_upper") or []

    async def _us_post(self, path: str, api_id: str, code: str, exchange: str | None, **body) -> dict:
        """미국 종목 조회에는 거래소가 필요하다. 모르면 나스닥·뉴욕·아멕스 차례로 찾아보고 찾은 거래소를 기억한다 (팀 backend 브랜치 방식)."""
        known = exchange or self._us_ex.get(code)
        last: Exception | None = None
        for ex in [known] if known else ["ND", "NY", "NA"]:
            try:
                d = await self._post(path, api_id, {"stex_tp": ex, "stk_cd": code, **body})
            except KiwoomError as e:
                if "1903" in str(e) and not known:  # 이 거래소에 없는 종목
                    last = e
                    continue
                raise
            self._us_ex[code] = ex
            return d
        raise last or KiwoomError(f"{code}: 미국 거래소에서 찾지 못함")

    async def us_quote(self, code: str, exchange: str | None = None) -> IndexQuote:
        """미국 종목 현재가. exchange: ND=NASDAQ, NY=NYSE, NA=AMEX. 비우면 자동으로 찾음."""
        d = await self._us_post("/api/us/mrkcond", "usa20100", code, exchange)
        return IndexQuote(name=d.get("stk_nm", code), value=abs(_num(d.get("cur_prc"))), change_rate=_num(d.get("flu_rt")))

    async def us_daily_closes(self, ticker: str, days: int = 20, exchange: str | None = None) -> list[float]:
        """미국 종목 일별 종가 (usa06012 미국주식 일봉, 오늘 제외, 오래된 것 → 최근). 팀 backend 브랜치에서 모의 서버 응답 확인."""
        today = date.today().strftime("%Y%m%d")
        d = await self._us_post("/api/us/chart", "usa06012", ticker, exchange, base_dt=today)
        rows = d.get("result_list", []) or []
        rows = sorted((r for r in rows if r.get("dt") != today), key=lambda r: r.get("dt", ""))
        return [abs(_num(r.get("cur_prc"))) for r in rows][-days:]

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
        quotes = await asyncio.gather(*(self.us_quote(h.code, _us_exchange(r.get("stex_nm", ""))) for h, r in zip(holdings, rows)),
                                      return_exceptions=True)
        for h, q in zip(holdings, quotes):
            if isinstance(q, IndexQuote):
                h.change_rate = q.change_rate
            else:
                log.warning("%s 미국 등락률 조회 실패: %r", h.code, q)
        return holdings

    async def account_no(self) -> str:
        """현재 토큰의 계좌번호: ka00001 계좌번호조회, POST /api/dostk/acnt, 응답 acctNo (10자리)."""
        d = await self._post("/api/dostk/acnt", "ka00001", {})
        return str(d.get("acctNo") or "").strip()

    async def cash(self) -> dict:
        """예수금: kt00001 예수금상세현황요청, POST /api/dostk/acnt (qry_tp 3 = 추정조회).
        응답 entr(예수금), d2_entra(D+2 추정예수금), ord_alow_amt(주문가능금액). 필드가 하나도 없으면 빈 dict."""
        d = await self._post("/api/dostk/acnt", "kt00001", {"qry_tp": "3"})
        out = {}
        for key, names in (("cash", ("entr",)), ("d2", ("d2_entra",)), ("orderable", ("ord_alow_amt",))):
            v = next((d.get(n) for n in names if str(d.get(n) or "").strip() != ""), None)
            if v is not None:
                out[key] = abs(_num(v))
        return out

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
        quotes = await asyncio.gather(*(self._quote_for_balance(h.code) for h in holdings), return_exceptions=True)
        if any(not isinstance(q, Quote) for q in quotes):  # 키움 호출 한도(429) 등으로 빠진 종목만 한 번 더
            await asyncio.sleep(0.6)
            quotes = [q if isinstance(q, Quote) else (await asyncio.gather(self.stock_info(h.code), return_exceptions=True))[0]
                      for h, q in zip(holdings, quotes)]
        for h, q in zip(holdings, quotes):
            if isinstance(q, Quote):
                h.change_rate = q.change_rate
                # 현재가도 시세 값으로: 모의 서버 잔고의 cur_prc는 평가용 값이라 시세·호가와 어긋남 (12/09: 잔고 187,000 vs 시세 186,200, 등락률은 시세 기준)
                # 그래서 홈·답·주문 화면이 같은 값을 말하게 시세 현재가로 덮음. 평가금액·수익률은 이 값으로 다시 계산됨
                if q.price > 0:
                    h.price = q.price
            else:  # 실패를 조용히 0.0으로 두지 않고 로그로 남김
                log.warning("%s 등락률 조회 실패: %r", h.code, q)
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

    async def daily_ohlc(self, code: str, days: int = 60) -> list[list]:
        """최근 days거래일 일봉 [[YYYYMMDD, 시, 고, 저, 종, 거래량], …] 오래된 것 → 최근 (오늘 포함, 수정주가)."""
        d = await self._post(
            "/api/dostk/chart",
            "ka10081",
            {"stk_cd": code, "base_dt": date.today().strftime("%Y%m%d"), "upd_stkpc_tp": "1"},
        )
        rows = d.get("stk_dt_pole_chart_qry", []) or []  # 최신 → 과거 순
        out = []
        for r in rows[:days]:
            o, h, l, c = (abs(_num(r.get(k))) for k in ("open_pric", "high_pric", "low_pric", "cur_prc"))
            if c > 0:
                out.append([r.get("dt", ""), o or c, h or c, l or c, c, abs(_num(r.get("trde_qty")))])
        return list(reversed(out))

    async def daily_series(self, code: str) -> list[tuple[str, float]]:
        """한 번 조회로 받을 수 있는 만큼의 (거래일 YYYYMMDD, 종가), 오래된 것 → 최근. 과거 공시 반응 분석용."""
        d = await self._post(
            "/api/dostk/chart",
            "ka10081",
            {"stk_cd": code, "base_dt": date.today().strftime("%Y%m%d"), "upd_stkpc_tp": "1"},
        )
        rows = d.get("stk_dt_pole_chart_qry", []) or []
        return sorted((str(r.get("dt")), abs(_num(r.get("cur_prc")))) for r in rows if r.get("dt"))

    async def market_codes(self, mrkt_tp: str) -> set[str]:
        """시장별 상장 종목코드 (ka10099, 0=코스피, 10=코스닥). 이상 변동에서 뺄 시장 지수를 고르는 데 쓴다."""
        return {_code(str(r.get("code") or "")) for r in await self.stock_list(mrkt_tp) if r.get("code")}

    async def index_daily(self, inds_cd: str) -> list[tuple[str, float]]:
        """업종(지수) 일봉 ka20006 첫 쪽: (거래일 YYYYMMDD, 종가), 오래된 것부터. 코스피 001, 코스닥 101.
        종가는 100배 정수로 오지만(데이터팀 09_kiwoom_index_daily) 등락률만 쓰므로 그대로 둔다 (backend 브랜치)."""
        d = await self._post("/api/dostk/chart", "ka20006", {"inds_cd": inds_cd, "base_dt": date.today().strftime("%Y%m%d")})
        rows = next((v for v in d.values() if isinstance(v, list)), [])
        return sorted((str(r.get("dt")), abs(_num(r.get("cur_prc")))) for r in rows if isinstance(r, dict) and r.get("dt"))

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
