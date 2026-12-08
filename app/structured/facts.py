"""브리핑 재료 → 사실 묶음(context). LLM 이 보는 것은 이것 하나다.

숫자는 여기서 다 계산하고 문자열로 고정한다. LLM 은 display/speech 안의 숫자만 옮길 수 있고 verify.py 가 대조한다.
이 브랜치에 이미 있는 기능을 그대로 쓴다 — 새로 계산하지 않는다.

  시세·잔고·지수·수급   services/market.py (키움 ka10001·kt00018·ka20001·ka10059, usa20100)
  미국 지수·금리       FRED (관측일 as_of 포함 — 공표 지연을 판단)
  원·달러·국고채       ECOS 일별 (팀 DB economic_observations, 직전 거래일). 없으면 원·달러는 FRED
  공시                 OpenDART + DART 웹 게시 시각(clients/dart_web.py, 데이터팀 정본과 같은 원천)
  뉴스                 네이버 (pubDate 로 시간 창)
  이상 변동            데이터팀 판정 air.anomaly_signals(흐름 5·6) 우선, 없을 때만 analysis/anomaly.py
  일정 × 업종 반응      air_db.upcoming_events + analysis/event_impact.ranked (data_analysis 정렬 규칙)
  과거 비슷한 공시 반응   air.disclosure_reaction_recent·cells (데이터팀 공시 반응 측정, 마이그레이션 22)
  근거 글(RAG)          air_db.chunks (data_analysis 마이그레이션 20 적용 후)
"""
from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime
from email.utils import parsedate_to_datetime

from .. import clock, storage
from ..analysis import event_impact, flow, importance, precedent, team_anomaly
from ..analysis.impact import portfolio_impacts
from ..clients import air_db
from ..config import settings
from ..schemas import Holding
from ..services.market import is_us, market
from ..speech import disclosure_title, krw, krw_approx, move, pct, price_text
from ..market_calendar import is_trading_day, prev_trading_day
from .slots import KST, SESSION_KO, Window, build_window, kr_session_at, previous_us_session_date, us_session_at

log = logging.getLogger("air.structured")

STALE_MACRO_DAYS = 4  # FRED 값이 이보다 오래되면 '시장 전체' 에 넣지 않고 missing 으로 돌린다 (환율은 주 1회 공표)


def stamp(ts: datetime) -> str:
    return ts.astimezone(KST).strftime("%m/%d %H:%M")


def _josa(word: str, pair: str = "이가") -> str:
    ch = word[-1] if word else ""
    has = "가" <= ch <= "힣" and (ord(ch) - 0xAC00) % 28 != 0
    return word + (pair[0] if has else pair[1])


class FactBook:
    def __init__(self):
        self.facts: dict[str, dict] = {}
        self._seq: dict[str, int] = {}
        self._keys: dict[str, str] = {}

    def add(self, prefix: str, key: str, **fact) -> str:
        if key in self._keys:
            return self._keys[key]
        self._seq[prefix] = self._seq.get(prefix, 0) + 1
        fid = f"{prefix}{self._seq[prefix]}"
        fact.setdefault("links", {})
        self.facts[fid] = {"id": fid, **fact}
        self._keys[key] = fid
        return fid


def _kr_label(now: datetime) -> tuple[str, bool]:
    """키움 국내 현재가의 성격. 정규장이면 잠정, 15:30 뒤면 오늘 종가, 장 전·주말이면 직전 종가."""
    k = now.astimezone(KST)
    s = kr_session_at(k)
    if s == "regular":
        return "장중 잠정", True
    if is_trading_day(k.date()) and (k.hour, k.minute) >= (15, 30):
        return "오늘 종가", False
    return "직전 종가", False


def _kr_day(now: datetime) -> str:
    k = now.astimezone(KST)
    return "오늘" if is_trading_day(k.date()) and (k.hour, k.minute) >= (9, 0) else "직전 거래일"


def _us_label(now: datetime) -> tuple[str, bool]:
    s = us_session_at(now)
    if s == "regular":
        return "미국 정규장 잠정", True
    # usa20100 이 프리·애프터 가격을 주는지 확인되지 않았다 → 세션을 단정하지 않는다
    return f"조회 시각 기준 (미국 {SESSION_KO[s]}, 세션 구분 미확인)", s != "closed"


def _pub(v: str) -> datetime | None:
    try:
        return parsedate_to_datetime(v) if v else None
    except (TypeError, ValueError):
        return None


def _posted(item) -> datetime | None:
    return datetime.strptime(item.posted_at, "%Y%m%d%H%M").replace(tzinfo=KST) if item.posted_at else None


async def _safe(coro, default, label: str, missing: list[str]):
    try:
        return await coro
    except Exception as e:  # 한 원천이 실패해도 브리핑은 나간다
        log.warning("%s 실패: %s", label, e)
        missing.append(f"{label} 조회 실패")
        return default


async def build_context(user_id: str, slot: str, now: datetime | None = None) -> dict:
    now = (now or datetime.now(KST)).astimezone(KST)
    w: Window = build_window(slot, now)
    s = storage.get_settings(user_id)
    mode = s.mode
    book = FactBook()
    missing: list[str] = []

    holdings: list[Holding] = await market.holdings()
    held = [h.code for h in holdings]
    watch = [c for c in s.watchlist if c not in held]
    codes = held + watch
    kr = [c for c in codes if not is_us(c)]

    (quotes, kr_idx, us_closes, us_etfs, macro_rows, kr_rates, flows, discs, hists, team_rows,
     kr_sched, us_sched) = await asyncio.gather(
        asyncio.gather(*(market.quote(c) for c in codes)),
        market.kr_indices(),
        market.us_index_closes(),
        market.us_index_etfs(),
        market.fred_macro(),
        _safe(market.kr_market_rates(), [], "환율·국고채 (ECOS)", missing),
        asyncio.gather(*(market.investor_flow(c) for c in kr)),
        _safe(market.timed_disclosures(kr), [], "공시", missing),
        asyncio.gather(*(market.history(c) for c in kr)),
        _safe(market.anomaly_signals(kr, days=5), [], "데이터팀 이상치 판정", missing),
        _safe(market.kr_schedule(kr, days=8), [], "국내 발표 일정", missing),
        _safe(market.schedule(), [], "미국 일정", missing),
    )
    qby = dict(zip(codes, quotes))
    names = {h.code: h.name for h in holdings} | {c: q.name for c, q in qby.items() if q}
    news_lists = await asyncio.gather(*(market.news(c, names.get(c, c)) for c in codes))
    flow_by, hist_by = dict(zip(kr, flows)), dict(zip(kr, hists))

    # ---- ① 시장 전체 ------------------------------------------------------
    market_ids: list[str] = []
    if slot in ("lunch", "close", "weekend"):
        label, prov = _kr_label(now)
        for q in kr_idx:
            market_ids.append(book.add(
                "I", f"I:{q.name}", kind="index", subject=q.name, source="키움 ka20001",
                display=f"{q.name} {q.value:,.2f} ({q.change_rate:+.2f}%) · {stamp(now)} {label}",
                speech=f"{_josa(q.name, '은는')} {move(q.change_rate)}", as_of=now.isoformat(timespec="seconds"),
                provisional=prov))
        if not kr_idx:
            missing.append("코스피·코스닥 지수 (키움 키 없음 또는 ka20001 실패)")
        missing.append("시장 전체 외국인·기관 순매수 (원천 미연결)")
    if slot in ("morning", "night", "weekend"):
        expect = previous_us_session_date(now)
        for q in us_closes:
            d = date.fromisoformat(q.as_of) if q.as_of else None
            stale = d is None or d < expect
            market_ids.append(book.add(
                "I", f"I:{q.name}", kind="index", subject=q.name, source="FRED",
                display=f"{q.name} {q.value:,.2f} ({q.change_rate:+.2f}%) · {q.as_of} 종가"
                        + (" · 최신 세션 아님(FRED 공표 지연)" if stale else ""),
                speech=(f"{d.month}월 {d.day}일 종가 기준 " if d else "") + f"{_josa(q.name, '은는')} {move(q.change_rate)}",
                as_of=q.as_of, stale=stale))
        label, prov = _us_label(now)
        for name, ticker, q in us_etfs:
            if any(c.name == name for c in us_closes) and name == "나스닥100":
                continue  # 나스닥100 은 실지수가 있으면 ETF 를 겹쳐 말하지 않는다
            market_ids.append(book.add(
                "I", f"I:{ticker}", kind="index", subject=ticker, source="키움 usa20100",
                display=f"{name} 추종 ETF({ticker}) {q.value:,.2f}달러 ({q.change_rate:+.2f}%) · {stamp(now)} {label}",
                speech=f"{name}를 따라가는 {ticker}는 {move(q.change_rate)}", as_of=now.isoformat(timespec="seconds"),
                provisional=prov))
        # 국내 환율·국고채: ECOS 일별 (직전 거래일 값). 있으면 FRED 원·달러(주 1회 공표)는 쓰지 않는다
        ecos_names = set()
        for name, unit, q in kr_rates:
            d = date.fromisoformat(q.as_of)
            if d < prev_trading_day(prev_trading_day(now.date())):
                missing.append(f"{name}: ECOS 최신값이 {q.as_of} — 브리핑에 쓰기엔 늦다")
                continue
            ecos_names.add(name)
            day = f"{d.month}월 {d.day}일"
            if unit == "%":
                bp = round((q.value - q.prev) * 100) if q.prev is not None else None
                disp = f"{name} {q.value:.2f}%" + (f" (전일 대비 {bp:+d}bp)" if bp is not None else "") + f" · {q.as_of} (ECOS)"
                sp = f"{day} {name} 금리는 {q.value:.2f}%"
            else:
                disp = f"{name} {q.value:,.1f}원 ({q.change_rate:+.2f}%) · {q.as_of} 15:30 종가 (ECOS)"
                sp = f"{day} 종가 기준 {_josa(name, '은는')} {krw(q.value)}"
            market_ids.append(book.add("I", f"I:{name}", kind="macro", subject=name, display=disp, speech=sp,
                                       as_of=q.as_of, source="ECOS"))
        for name, unit, q in macro_rows:
            if name in ecos_names:
                continue
            d = date.fromisoformat(q.as_of) if q.as_of else None
            if d is None or (now.date() - d).days > STALE_MACRO_DAYS:
                missing.append(f"{name}: FRED 최신값이 {q.as_of} — 브리핑에 쓰기엔 늦다")
                continue
            if unit == "%":
                bp = f" (전일 대비 {round((q.value - q.prev) * 100):+d}bp)" if q.prev is not None else ""
                disp, sp = f"{name} {q.value:.2f}%{bp} · {q.as_of} (FRED)", f"{name} 금리는 {q.value:.2f}%"
            elif unit == "KRW":
                disp, sp = f"{name} {q.value:,.2f}원 ({q.change_rate:+.2f}%) · {q.as_of} (FRED)", f"{_josa(name, '은는')} {krw(q.value)}"
            else:
                disp, sp = f"{name} {q.value:,.2f}달러 ({q.change_rate:+.2f}%) · {q.as_of} (FRED)", f"{_josa(name, '은는')} {move(q.change_rate)}"
            market_ids.append(book.add("I", f"I:{name}", kind="macro", subject=name, display=disp, speech=sp,
                                       as_of=q.as_of, source="FRED"))
        if not us_closes and not us_etfs:
            missing.append("미국 지수 (FRED·키움 키 없음 또는 조회 실패)")
        missing.append("미국 지수 선물·프리마켓 가격 (원천 없음)")

    # ---- ② 종목별 ---------------------------------------------------------
    impacts, _, _ = portfolio_impacts(holdings)
    weight = {i.holding.code: i.weight for i in impacts}
    delta = {i.holding.code: i.delta for i in impacts}
    all_news = [n for ns in news_lists for n in ns]
    delivered = storage.already_delivered(user_id, [f"{i.source}:{i.code}:{i.title}" for i in discs + all_news])
    session_open = team_anomaly.kr_session_open(now)
    kr_day = clock.move_word(now)  # 키움 국내 등락이 가리키는 거래일: 장 전·주말이면 '어제'·'지난 금요일'
    entries = []
    for code, news_list in zip(codes, news_lists):
        name, q = names.get(code, code), qby.get(code)
        ids = {k: [] for k in ("quote", "position", "flow", "anomaly", "disclosure", "precedent", "news",
                               "schedule", "doc")}
        if q:
            label, prov = _us_label(now) if is_us(code) else _kr_label(now)
            price = f"{q.price:,.2f}달러" if q.currency == "USD" else f"{q.price:,.0f}원"
            ids["quote"].append(book.add(
                "Q", f"Q:{code}", kind="quote", subject=code, source="키움",
                display=f"{name} {price} ({q.change_rate:+.2f}%) · {stamp(now)} {label}",
                speech=f"{name} {price_text(q.price, q.currency)}, "
                       + ("" if is_us(code) or kr_day == "오늘" else f"{kr_day} ") + move(q.change_rate),
                as_of=now.isoformat(timespec="seconds"), provisional=prov))
        else:
            missing.append(f"{name}({code}) 시세 조회 실패" + (" — 티커·상장 거래소 확인 필요" if is_us(code) else ""))

        h = next((x for x in holdings if x.code == code), None)
        if h and h.qty:
            ids["position"].append(book.add(
                "P", f"P:{code}", kind="position", subject=code, source="키움 잔고",
                display=f"{name} {h.qty:,}주 보유 · 평가 {krw_approx(h.value)} · 비중 {weight.get(code, 0) * 100:.0f}%"
                        f" · 수익률 {h.profit_rate:+.2f}% · {_kr_day(now)} 평가손익 {delta.get(code, 0):+,.0f}원",
                speech=f"{name} 평가금액은 {krw_approx(h.value)}, 수익률 {pct(h.profit_rate)} "
                       f"{'이익' if h.profit_rate >= 0 else '손실'}",
                as_of=now.isoformat(timespec="seconds"), provisional=session_open))

        rows = flow_by.get(code) or []
        if rows and slot in ("lunch", "close") and rows[0]["dt"] == now.strftime("%Y%m%d"):
            avg_value = await _safe(market.avg_trade_value(code), None, "하루 평균 거래대금", missing)
            fr, org = rows[0]["frgn"] / 100, rows[0]["orgn"] / 100  # 백만원 → 억원
            ids["flow"].append(book.add(
                "F", f"F:{code}", kind="flow", subject=code, source="키움 ka10059",
                display=f"{name} 외국인 {fr:+,.0f}억원 · 기관 {org:+,.0f}억원 순매수 · {stamp(now)}"
                        + (" 장중 잠정" if session_open else ""),
                speech=flow.flow_speech(rows, intraday=session_open, avg_value_won=avg_value)
                       or f"{name} 수급 변화는 크지 않아요",
                as_of=now.isoformat(timespec="seconds"), provisional=session_open))

        # 이상 변동: 데이터팀 판정이 정본, 장중에 팀 기준이 있으면 '신호 없음 = 정상'
        t = team_anomaly.pick(team_rows, code, now.date(), slot, intraday=False) if not is_us(code) else None
        if t:
            ids["anomaly"].append(book.add(
                "A", f"A:{t.get('signal_id') or code}", kind="anomaly", subject=code, source="데이터팀 흐름 5·6",
                display=team_anomaly.display(t, name), speech=team_anomaly.speech(t, name, mode, now.date()),
                as_of=str(t["trade_date"]), provisional=t["signal_scope"] == "intraday"))
        elif q and code in hist_by and not session_open:  # 자체 판정은 장 마감 뒤 종가로만 (12-08)
            a = await market.local_anomaly(code, q.change_rate, hist_by[code])
            if a.is_anomaly:
                basis = f"시장 지수 대비 초과 {a.excess:+.2f}% · 최근 20일 초과 변동폭 {a.daily_vol:.1f}%의 " if a.adjusted \
                    else f"최근 20일 하루 변동폭 {a.daily_vol:.1f}%의 "
                ids["anomaly"].append(book.add(
                    "A", f"A:{code}:{w.day}", kind="anomaly", subject=code,
                    source="키바 자체 판정 (20일 변동폭" + (", 지수 차감)" if a.adjusted else ")"),
                    display=f"{name} {_kr_day(now)} {q.change_rate:+.2f}% · {basis}"
                            f"{abs(a.z):.1f}배 · 자체 판정(데이터팀 판정 없음), 원인은 판정에 포함되지 않음",
                    speech=f"{_josa(name, '은는')} " + ("시장 움직임을 빼고 봐도 " if a.adjusted else "")
                           + f"평소 하루 변동폭의 {abs(a.z):.1f}배로 크게 움직였어요",
                    as_of=now.isoformat(timespec="seconds"), provisional=False))

        for d in [x for x in discs if x.code == code]:
            key = f"disclosure:{code}:{d.title}"
            posted = _posted(d)
            if key in delivered or (posted and not (w.events_from < posted <= w.cutoff_at)) or \
                    (not posted and d.published < w.events_from.strftime("%Y%m%d")):
                continue
            when = posted.strftime("%m/%d %H:%M") + " 게시" if posted else f"{d.published[4:6]}/{d.published[6:]} 접수 (시각 미상)"
            after_close = posted is not None and (posted.hour, posted.minute) >= (15, 30)
            ids["disclosure"].append(book.add(
                "D", key, kind="disclosure", subject=code, source="DART", url=d.url, dedup_key=key,
                display=f"[공시] {name} · {d.title} · {when}" + (" · 장 마감 뒤 게시, 다음 거래일 반영" if after_close else ""),
                speech=f"{name} 공시, {disclosure_title(d.title)}", as_of=d.posted_at or d.published,
                importance=importance.score(d, weight.get(code, 0.0))))
            if len(ids["disclosure"]) >= 3:
                break
        # 과거 비슷한 공시 반응 (가장 중요한 공시 하나만)
        top = max((book.facts[i] for i in ids["disclosure"]), key=lambda f: f["importance"], default=None)
        if top:
            title = top["display"].split(" · ")[1]
            p = await _safe(market.precedent(code, title, now.strftime("%Y%m%d")), None, "과거 공시 반응", missing)
            if p:
                ids["precedent"].append(book.add(
                    "H", f"H:{code}:{p.category}", kind="precedent", subject=code,
                    source="데이터팀 공시 반응 측정 (air.disclosure_reaction_*)",
                    display=precedent.display(p, name), speech=precedent.speech(p, mode), as_of=None))

        for n in news_list:
            pub = _pub(n.published)
            key = f"news:{code}:{n.title}"
            if pub is None or not (w.events_from < pub <= w.cutoff_at) or key in delivered:
                continue
            ids["news"].append(book.add(
                "N", key, kind="news", subject=code, source="네이버 뉴스", url=n.url, dedup_key=key,
                display=f"[뉴스] {n.title} · {stamp(pub)}", speech=f"{name} 관련 보도, {n.title}",
                as_of=pub.isoformat(), importance=importance.score(n, weight.get(code, 0.0))))
            break  # 한 종목은 기사 하나 (기존 브리핑 규칙과 같다)

        entries.append({"code": code, "name": name, "role": "held" if code in held else "watch",
                        "change_rate": q.change_rate if q else None, "fact_ids": ids})
    if any(is_us(c) for c in codes):
        missing.append("미국 종목 공시(SEC) (원천 미연결)")

    # ---- 일정 + 내 종목 업종의 과거 반응 (data_analysis 정렬 규칙) -------------
    schedule_ids: list[str] = []
    by_code = {e["code"]: e for e in entries}
    for ev in kr_sched:
        if not (w.cutoff_at.date() <= ev["date"] <= w.schedule_to.date()):
            continue
        sid = book.add("S", f"S:{ev['case_key']}", kind="schedule", subject=ev.get("indicator", ""),
                       source="Supabase air (흐름 2)",
                       display=f"{ev['date'].strftime('%m/%d')} {ev['title']} (시각 미표기)"
                               + (f" · 달력 중요도 {'★' * ev['calendar_stars']}" if ev.get("calendar_stars") else ""),
                       speech=f"{event_impact.spoken_date(ev['date'], now.date())} {ev['title']}", as_of=ev["date"].isoformat())
        schedule_ids.append(sid)
        for imp in event_impact.ranked(ev, kr):
            if imp["status"] == "ready":
                txt = (f"{names.get(imp['code'], imp['code'])} 업종({imp['sector']}) 과거 이 발표 다음 날 반응 "
                       f"평소의 {imp['reaction']:.1f}배 · 표본 {imp['samples']}회 · 측정 근거 있음")
            else:
                txt = f"{names.get(imp['code'], imp['code'])} 업종({imp['sector']}) 과거 반응 측정 기록 부족 (달력 사전값만)"
            book.facts[sid]["links"].setdefault(imp["code"], {"impact": txt})
            if imp["code"] in by_code and sid not in by_code[imp["code"]]["fact_ids"]["schedule"]:
                by_code[imp["code"]]["fact_ids"]["schedule"].append(sid)
    for ev in us_sched[:3]:
        schedule_ids.append(book.add("S", f"S:us:{ev.date}:{ev.title}", kind="schedule", subject="US",
                                     source="연준 일정표·FRED", display=f"{ev.date} {ev.title} (시각 미표기)",
                                     speech=f"{ev.date} {ev.title}", as_of=None))
    missing.append("보유 종목 실적 발표 예정일 (원천 미적재)")

    # ---- 근거 글 (RAG, 마이그레이션 20 이후) ----------------------------------
    if settings.air_database_url:
        for e in entries:
            if is_us(e["code"]):
                continue
            for c in await _safe(air_db.chunks(settings.air_database_url, e["name"], [e["code"]], w.events_from,
                                               w.cutoff_at, 2, False), [], "근거 글 검색", missing):
                e["fact_ids"]["doc"].append(book.add(
                    "R", f"R:{c['chunk_id']}", kind="doc", subject=e["code"], source="Supabase briefing_chunks",
                    display=f"{c.get('title') or ''} — {(c.get('body') or '')[:200]}", speech=c.get("title") or "",
                    as_of=str(c.get("available_at")), url=c.get("canonical_url") or ""))

    for e in entries:
        ids = e["fact_ids"]
        e["no_new_events"] = not (ids["disclosure"] or ids["news"] or ids["anomaly"] or ids["doc"])

    return {
        "window": w, "mode": mode,
        "briefing": {"slot": slot, "cutoff_at": w.cutoff_at.isoformat(timespec="seconds"),
                     "events_from": w.events_from.isoformat(timespec="seconds"),
                     "kr_session": SESSION_KO[w.kr_session], "us_session": SESSION_KO[w.us_session]},
        "facts": book.facts, "market": market_ids, "holdings": entries, "schedule": schedule_ids,
        "missing": list(dict.fromkeys(missing)),
        "holding_basis": "보유 수량·평단 있음 (평가손익 사실 P 를 쓸 수 있다)" if any(h.qty for h in holdings)
                         else "보유 잔고 없음 (관심 종목만)",
    }
