"""DB 없이 흐름을 보여 주는 가상 저장소. 숫자는 전부 **가상 값**이다.

`python run_briefing.py --demo --slot midday` 로 컨텍스트·프롬프트·검증·렌더를 끝까지 돌려 볼 수 있다.
테스트도 이것을 쓴다. 앤트로픽(ANT)은 일부러 시세를 넣지 않았다 — "데이터 없음" 경로를 보이려고.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

from .slots import KST

U_SAMSUNG = "75669da7-11d5-4f6a-9e23-92ee319702ad"   # 운영 DB 의 실제 instrument_id
U_DOOSAN = "47035b78-aeb2-427d-972c-57601da737d3"    # 운영 DB 의 실제 instrument_id
U_NVDA = "00000000-0000-4000-8000-00000000a001"      # 운영 DB 에 아직 없음 (가상)
U_ANT = "00000000-0000-4000-8000-00000000a002"       # 운영 DB 에 아직 없음 (가상)


def _q(kind, code, session, as_of, price, prev, unit, prov, inst=None, vol=None, avg=None):
    chg = None if prev is None else round((price - prev) / prev * 100, 2)
    return {"subject_kind": kind, "subject_code": code, "instrument_id": inst, "session": session,
            "as_of": as_of, "price": price, "prev_close": prev, "change_pct": chg, "volume": vol,
            "avg_volume_20d": avg, "unit": unit, "is_provisional": prov, "source": "demo"}


class DemoRepository:
    def __init__(self, day: date = date(2026, 12, 8)):
        self.missing_tables: set[str] = set()
        d = day
        t = lambda hh, mm, dd=0: datetime(d.year, d.month, d.day, hh, mm, tzinfo=KST) + timedelta(days=dd)
        self._quotes = [
            # 국내 지수·종목: 전일 종가 + 오늘 장중
            _q("index", "KOSPI", "close", t(15, 30, -1), 2851.20, 2860.10, "pt", False),
            _q("index", "KOSPI", "regular", t(12, 25), 2839.48, 2851.20, "pt", True),
            _q("index", "KOSDAQ", "close", t(15, 30, -1), 802.11, 799.80, "pt", False),
            _q("index", "KOSDAQ", "regular", t(12, 25), 797.30, 802.11, "pt", True),
            _q("fx", "USDKRW", "regular", t(12, 25), 1391.40, 1388.10, "KRW", True),
            _q("rate", "KTB3Y", "regular", t(12, 20), 2.871, 2.903, "%", True),
            _q("instrument", "005930", "close", t(15, 30, -1), 71800, 72300, "KRW", False, U_SAMSUNG, 14_200_000, 15_000_000),
            _q("instrument", "005930", "regular", t(12, 25), 70900, 71800, "KRW", True, U_SAMSUNG, 11_900_000, 15_000_000),
            _q("instrument", "034020", "close", t(15, 30, -1), 21450, 21000, "KRW", False, U_DOOSAN, 6_100_000, 5_200_000),
            _q("instrument", "034020", "regular", t(12, 25), 22100, 21450, "KRW", True, U_DOOSAN, 9_800_000, 5_200_000),
            # 미국: 전일 정규장 종가
            _q("index", "SPX", "close", t(6, 0), 6012.30, 6040.85, "pt", False),
            _q("index", "NDX", "close", t(6, 0), 21480.10, 21655.40, "pt", False),
            _q("index", "SOX", "close", t(6, 0), 5120.70, 5233.10, "pt", False),
            _q("future", "NQ", "overnight", t(12, 20), 21530.25, 21510.00, "pt", True),
            _q("rate", "UST10Y", "close", t(6, 0), 4.412, 4.385, "%", False),
            _q("instrument", "NVDA", "close", t(6, 0), 141.20, 144.05, "USD", False, U_NVDA, 210_000_000, 240_000_000),
        ]
        self._flows = [
            {"subject_kind": "market", "subject_code": "KOSPI", "instrument_id": None, "trade_date": d,
             "as_of": t(12, 20), "investor": "foreign", "net_value": -1820, "net_volume": None,
             "unit": "KRW_100M", "is_provisional": True, "source": "demo"},
            {"subject_kind": "market", "subject_code": "KOSPI", "instrument_id": None, "trade_date": d,
             "as_of": t(12, 20), "investor": "institution", "net_value": 640, "net_volume": None,
             "unit": "KRW_100M", "is_provisional": True, "source": "demo"},
            {"subject_kind": "instrument", "subject_code": "034020", "instrument_id": U_DOOSAN, "trade_date": d,
             "as_of": t(12, 20), "investor": "foreign", "net_value": 312, "net_volume": None,
             "unit": "KRW_100M", "is_provisional": True, "source": "demo"},
        ]
        self._events = [
            {"event_version_id": "ev-demo-1", "event_id": "e-demo-1", "type_code": "OPERATIONS.CONTRACT",
             "label_ko": "계약·수주", "stage": "announced", "scope_kind": "issuer",
             "title": "단일판매ㆍ공급계약체결 (가상)", "summary": None, "available_at": t(10, 12),
             "time_precision": "minute", "canonical_url": "https://dart.fss.or.kr/", "publisher": "DART",
             "facts": [{"metric": "계약금액", "role": "reported", "number": 4870, "text": None, "unit": "억원", "period": None}],
             "instrument_id": U_DOOSAN, "link": "direct", "impact_basis": None, "impact_score": None,
             "estimate_status": None, "relative_reaction": None},
        ]
        self._schedule = [
            {"event_version_id": "sv-demo-1", "type_code": "MACRO_RELEASE.GROWTH", "label_ko": "성장 통계",
             "title": "국내총생산(GDP) 잠정치 (가상)", "scope_kind": "market", "time_precision": "minute",
             "scheduled_at": t(8, 0, 1), "date_only": False, "schedule_source_url": None},
        ]

    def holdings(self, user_id):
        return [
            {"instrument_id": U_SAMSUNG, "symbol": "005930", "listing_venue": "KRX", "currency": "KRW",
             "asset_type": "equity", "issuer_entity_id": None, "name": "삼성전자", "market": "KOSPI",
             "sector_label": "전기·전자", "aliases": ["삼전"], "role": "held", "quantity": None,
             "market_value": None, "holding_as_of": None},
            {"instrument_id": U_DOOSAN, "symbol": "034020", "listing_venue": "KRX", "currency": "KRW",
             "asset_type": "equity", "issuer_entity_id": None, "name": "두산에너빌리티", "market": "KOSPI",
             "sector_label": "기계", "aliases": ["두에빌"], "role": "held", "quantity": None,
             "market_value": None, "holding_as_of": None},
            {"instrument_id": U_NVDA, "symbol": "NVDA", "listing_venue": "NASDAQ", "currency": "USD",
             "asset_type": "equity", "issuer_entity_id": None, "name": "엔비디아", "market": "NASDAQ",
             "sector_label": "반도체", "aliases": [], "role": "held", "quantity": None,
             "market_value": None, "holding_as_of": None},
            {"instrument_id": U_ANT, "symbol": "ANT", "listing_venue": "OTHER", "currency": "USD",
             "asset_type": "equity", "issuer_entity_id": None, "name": "앤트로픽", "market": "OTHER",
             "sector_label": None, "aliases": [], "role": "held", "quantity": None,
             "market_value": None, "holding_as_of": None},
        ]

    def quotes(self, subjects, cutoff, max_age_hours):
        wanted = set(subjects)
        lo = cutoff - timedelta(hours=max_age_hours)
        best: dict = {}
        for q in self._quotes:
            if (q["subject_kind"], q["subject_code"]) in wanted and lo < q["as_of"] <= cutoff:
                key = (q["subject_kind"], q["subject_code"], q["session"])
                if key not in best or q["as_of"] > best[key]["as_of"]:
                    best[key] = q
        return list(best.values())

    def flows(self, subjects, cutoff):
        wanted = set(subjects)
        return [f for f in self._flows if (f["subject_kind"], f["subject_code"]) in wanted and f["as_of"] <= cutoff]

    def events_for_instruments(self, ids, since, cutoff):
        return [e for e in self._events if e["instrument_id"] in ids and since < e["available_at"] <= cutoff]

    def market_events(self, since, cutoff):
        return []

    def schedule(self, cutoff, until):
        return [s for s in self._schedule if cutoff < s["scheduled_at"] <= until]

    def schedule_impacts(self, evs, ids):
        if "sv-demo-1" in evs and U_SAMSUNG in ids:
            return [{"event_version_id": "sv-demo-1", "instrument_id": U_SAMSUNG, "impact_basis": "sector_profile",
                     "impact_score": None, "estimate_status": "ready", "relative_reaction": 1.376}]
        return []

    def anomalies(self, ids, since, cutoff):
        return []

    def search_chunks(self, query_text, query_embedding, instrument_ids, since, cutoff, limit, include_market):
        return []
