"""브리핑 컨텍스트 묶음(context packet)을 만든다.

LLM 이 보는 것은 이 묶음 하나뿐이다. 구조:

    briefing  — 슬롯, 마감시각, 시간 창, 지금 열려 있는 세션
    facts     — {id: 사실}. id 접두어: Q 시세 / F 수급 / E 사건 / S 일정 / A 이상치 / D 근거 문서
    market    — 시장 전체 섹션이 쓸 사실 id
    holdings  — 종목별로 쓸 사실 id
    schedule  — 예정 일정 사실 id
    missing   — 없어서 못 쓴 것. LLM 은 이것을 "데이터 없음" 으로 말해야 한다

각 사실은 ``display`` (사람이 읽는 한 줄, 숫자 포함) 와 ``provisional`` (잠정 여부) 를 갖는다.
숫자를 LLM 이 계산하지 않도록, 등락률·배율·bp 는 여기서 미리 계산해 display 에 넣는다.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta
from typing import Callable

from . import formatting as fm
from .repository import BriefingRepository
from .slots import SESSION_KO, build_window, kr_session_at, us_session_at

Embedder = Callable[[list[str], str], list[list[float]] | None]

KR_INDEXES = {"KOSPI", "KOSDAQ", "KOSPI200F", "KTB3Y"}


class FactBook:
    def __init__(self):
        self.facts: dict[str, dict] = {}
        self._seq: dict[str, int] = {}
        self._by_key: dict[str, str] = {}

    def add(self, prefix: str, key: str, fact: dict) -> str:
        if key in self._by_key:
            return self._by_key[key]
        self._seq[prefix] = self._seq.get(prefix, 0) + 1
        fid = f"{prefix}{self._seq[prefix]}"
        fact = {"id": fid, **fact}
        self.facts[fid] = fact
        self._by_key[key] = fid
        return fid


def _quote_market(row: dict) -> str:
    if row["subject_kind"] == "instrument":
        return "KR" if row["unit"] == "KRW" else "US"
    if row["subject_kind"] == "index":
        return "KR" if row["subject_code"] in KR_INDEXES else "US"
    return "GLOBAL"


def _pick_quotes(rows: list[dict]) -> list[dict]:
    """같은 대상의 세션별 최신 행들 중 보여줄 것: 가장 최근 1개 + (그게 시간외·프리마켓이면) 직전 정규장/종가."""
    if not rows:
        return []
    rows = sorted(rows, key=lambda r: r["as_of"], reverse=True)
    primary = rows[0]
    picked = [primary]
    if primary["session"] in ("after", "pre", "overnight"):
        for r in rows[1:]:
            if r["session"] in ("close", "regular") and primary["as_of"] - r["as_of"] <= timedelta(hours=24):
                picked.append(r)
                break
    return picked


def _is_stale(row: dict, cutoff: datetime, live_minutes: int) -> bool:
    """장이 열려 있는데 값이 오래됐으면 stale. 장이 닫혀 있으면 마지막 값이 정상이다."""
    market = _quote_market(row)
    if market == "KR" and kr_session_at(cutoff) == "regular":
        return cutoff - row["as_of"] > timedelta(minutes=live_minutes)
    if market == "US" and us_session_at(cutoff) == "regular":
        return cutoff - row["as_of"] > timedelta(minutes=live_minutes)
    return False


def build_context(repo: BriefingRepository, user_id: str, slot: str, cutoff_at: datetime,
                  cfg: dict, embedder: Embedder | None = None) -> dict:
    slot_cfg = cfg["slots"][slot]
    w = build_window(slot, cutoff_at, slot_cfg)
    book = FactBook()
    missing: list[str] = []
    live_minutes = int(slot_cfg.get("live_fresh_minutes", 30))

    for table in sorted(repo.missing_tables):
        missing.append(f"air.{table} 테이블이 아직 없다 (마이그레이션 20 미적용)")

    def add_quotes(rows: list[dict], name: str) -> list[str]:
        ids = []
        for r in _pick_quotes(rows):
            stale = _is_stale(r, w.cutoff_at, live_minutes)
            display = fm.quote_display(r, name) + (" · 갱신 지연" if stale else "")
            ids.append(book.add("Q", f"Q:{r['subject_kind']}:{r['subject_code']}:{r['session']}:{r['as_of']}", {
                "kind": "quote", "subject": r["subject_code"], "display": display,
                "session": r["session"], "as_of": r["as_of"], "provisional": bool(r["is_provisional"]),
                "stale": stale, "source": r["source"],
            }))
        return ids

    def add_flows(rows: list[dict], name: str) -> list[str]:
        return [book.add("F", f"F:{r['subject_kind']}:{r['subject_code']}:{r['investor']}:{r['as_of']}", {
            "kind": "flow", "subject": r["subject_code"], "display": fm.flow_display(r, name),
            "as_of": r["as_of"], "provisional": bool(r["is_provisional"]), "source": r["source"],
        }) for r in rows]

    def add_event(r: dict) -> str:
        return book.add("E", f"E:{r['event_version_id']}", {
            "kind": "event", "type_code": r["type_code"], "scope": r["scope_kind"],
            "display": fm.event_display(r, cfg.get("max_facts_per_event", 4)),
            "as_of": r["available_at"], "provisional": r["stage"] in ("rumor", "proposed"),
            "url": r.get("canonical_url"), "event_version_id": r["event_version_id"], "links": {},
        })

    def add_chunks(rows: list[dict]) -> list[str]:
        ids = []
        for c in rows:
            excerpt = (c.get("body") or "")[:400]
            existing = c.get("event_version_id") and book._by_key.get(f"E:{c['event_version_id']}")
            if existing:
                book.facts[existing].setdefault("excerpt", excerpt)
                ids.append(existing)
                continue
            ids.append(book.add("D", f"D:{c['chunk_id']}", {
                "kind": "doc", "type_code": c.get("type_code"), "display": f"{c.get('title') or ''} — {excerpt}".strip(" —"),
                "as_of": c["available_at"], "provisional": c.get("source_kind") == "news",
                "url": c.get("canonical_url"), "source_kind": c.get("source_kind"),
            }))
        return ids

    # ---- 1. 시장 전체 --------------------------------------------------------
    market_subjects = [tuple(s) for s in slot_cfg["market_subjects"]]
    market_quote_rows = repo.quotes(market_subjects, w.cutoff_at, cfg["quote_max_age_hours"])
    market_quote_ids: list[str] = []
    absent = []
    for kind, code in market_subjects:
        rows = [r for r in market_quote_rows if r["subject_kind"] == kind and r["subject_code"] == code]
        if not rows:
            absent.append(code)
        market_quote_ids += add_quotes(rows, fm.SUBJECT_KO.get(code, code))
    if absent and "market_quotes" not in repo.missing_tables:
        missing.append("시장 시세 없음: " + ", ".join(absent))

    flow_subjects = [("market", c) for c in slot_cfg.get("market_flows", [])]
    market_flow_ids = add_flows(repo.flows(flow_subjects, w.cutoff_at), "")
    for fid in market_flow_ids:  # 시장 수급은 이름 앞에 시장명을 붙인다
        f = book.facts[fid]
        f["display"] = fm.SUBJECT_KO.get(f["subject"], f["subject"]) + f["display"]
    if flow_subjects and not market_flow_ids and "market_flows" not in repo.missing_tables:
        missing.append("시장 수급 없음: " + ", ".join(c for _, c in flow_subjects))

    market_event_ids = [add_event(r) for r in repo.market_events(w.events_from, w.cutoff_at)]

    q_market = slot_cfg.get("focus", "")
    emb = embedder([q_market], "query")[0] if embedder else None
    market_doc_ids = add_chunks(repo.search_chunks(q_market, emb, [], w.events_from, w.cutoff_at,
                                                   cfg.get("rag_top_k_market", 4), True))

    # ---- 2. 종목별 -----------------------------------------------------------
    holdings = repo.holdings(user_id)
    if not holdings:
        missing.append("보유·관심 종목이 없다 (positions, watchlist_items, user_settings.watchlist 모두 비어 있음)")
    ids = [h["instrument_id"] for h in holdings]

    inst_quotes = repo.quotes([("instrument", h["symbol"]) for h in holdings], w.cutoff_at, cfg["quote_max_age_hours"])
    flow_rows = repo.flows([("instrument", h["symbol"]) for h in holdings if h.get("currency") == "KRW"], w.cutoff_at) \
        if slot_cfg.get("holding_flows") else []
    event_rows = repo.events_for_instruments(ids, w.events_from, w.cutoff_at)
    anomaly_rows = repo.anomalies(ids, w.events_from, w.cutoff_at)

    out_holdings = []
    max_events = cfg.get("max_events_per_holding", 5)
    for h in holdings:
        name, sym = h["name"], h["symbol"]
        entry = {"symbol": sym, "name": name, "role": h["role"], "market": h.get("market") or h.get("listing_venue"),
                 "currency": h.get("currency"),
                 "fact_ids": {"quotes": [], "flows": [], "events": [], "anomalies": [], "docs": []}}

        rows = [r for r in inst_quotes if r["subject_code"] == sym]
        entry["fact_ids"]["quotes"] = add_quotes(rows, name)
        if not rows and "market_quotes" not in repo.missing_tables:
            missing.append(f"{name}({sym}) 시세 없음 — {fm.kst_stamp(w.cutoff_at)} 기준 market_quotes 에 행이 없다")

        entry["fact_ids"]["flows"] = add_flows([r for r in flow_rows if r["subject_code"] == sym], name)

        # 직접 공시가 사건 중요도(업종 경로)보다 앞, 그다음 최신순
        mine = [r for r in event_rows if r["instrument_id"] == h["instrument_id"]]
        mine.sort(key=lambda r: (r["link"] != "direct", -r["available_at"].timestamp()))
        for r in mine[:max_events]:
            fid = add_event(r)
            link = {"link": r["link"], "impact": fm.impact_display(r)}
            book.facts[fid]["links"][sym] = link
            entry["fact_ids"]["events"].append(fid)

        entry["fact_ids"]["anomalies"] = [book.add("A", f"A:{a['signal_id']}", {
            "kind": "anomaly", "display": fm.anomaly_display(a, name), "as_of": a["judged_at"],
            "provisional": False}) for a in anomaly_rows if a["instrument_id"] == h["instrument_id"]]

        query = " ".join([name, sym, *(h.get("aliases") or [])])
        q_emb = embedder([query], "query")[0] if embedder else None
        entry["fact_ids"]["docs"] = [d for d in add_chunks(repo.search_chunks(
            query, q_emb, [h["instrument_id"]], w.events_from, w.cutoff_at, cfg.get("rag_top_k_per_holding", 3), False))
            if d not in entry["fact_ids"]["events"]]

        entry["no_new_events"] = not entry["fact_ids"]["events"] and not entry["fact_ids"]["docs"] \
            and not entry["fact_ids"]["anomalies"]
        out_holdings.append(entry)

    # ---- 3. 예정 일정 + 내 종목에 대한 과거 반응 -------------------------------
    sched_rows = repo.schedule(w.cutoff_at, w.schedule_to)
    schedule_ids = [book.add("S", f"S:{r['event_version_id']}", {
        "kind": "schedule", "display": fm.schedule_display(r), "as_of": r["scheduled_at"],
        "provisional": False, "type_code": r["type_code"], "links": {}}) for r in sched_rows]
    sid_by_ev = {r["event_version_id"]: sid for r, sid in zip(sched_rows, schedule_ids)}
    sym_by_id = {h["instrument_id"]: h["symbol"] for h in holdings}
    entry_by_sym = {e["symbol"]: e for e in out_holdings}
    for imp in repo.schedule_impacts(list(sid_by_ev), ids):
        sid, sym = sid_by_ev[imp["event_version_id"]], sym_by_id[imp["instrument_id"]]
        book.facts[sid]["links"][sym] = {"link": "impact", "impact": fm.impact_display(imp)}
        entry_by_sym[sym]["fact_ids"].setdefault("schedule", []).append(sid)

    held_with_qty = [h for h in holdings if h["role"] == "held" and h.get("quantity")]
    ctx = {
        "briefing": {
            "slot": slot, "label": slot_cfg["label"], "focus": slot_cfg.get("focus", ""),
            "cutoff_at": w.cutoff_at, "events_from": w.events_from, "schedule_to": w.schedule_to,
            "kr_session": SESSION_KO[w.kr_session], "us_session": SESSION_KO[w.us_session],
            "prompt_version": cfg["prompt_version"],
        },
        "facts": book.facts,
        "market": {"quotes": market_quote_ids, "flows": market_flow_ids,
                   "events": market_event_ids, "docs": market_doc_ids},
        "holdings": out_holdings,
        "schedule": schedule_ids,
        "missing": missing,
        "holding_basis": "수량·평가액 있음" if held_with_qty else
                         "수량·평단을 모른다. 평가손익·비중은 쓰지 않는다",
    }
    return ctx


def to_json(ctx: dict) -> str:
    return json.dumps(ctx, ensure_ascii=False, default=_default, indent=1)


def context_hash(ctx: dict) -> str:
    return hashlib.sha256(json.dumps(ctx, ensure_ascii=False, default=_default, sort_keys=True)
                          .encode("utf-8")).hexdigest()


def _default(o):
    if isinstance(o, datetime):
        return o.isoformat()
    if hasattr(o, "isoformat"):
        return o.isoformat()
    return str(o)
