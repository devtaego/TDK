"""RAG 조각(air.briefing_chunks)을 만든다. 다시 돌려도 중복이 생기지 않는다 (content_hash).

원천
  event_versions (제목·요약·유형) + event_facts (숫자) + event_evidence → source_documents (출처·URL)
  + event_targets → instruments (어느 종목 조각인가)
  + (선택) --body-root 아래의 원문 텍스트. source_documents.raw_ref 를 상대경로로 본다.
    지금 DB 에는 원문 본문이 없어서, 이 옵션이 없으면 조각은 제목·요약·사실만 담는다.

    python index_documents.py                 # 미리보기 (몇 건이 들어갈지)
    python index_documents.py --publish       # 적재 (VOYAGE_API_KEY 가 있으면 임베딩도)
    python index_documents.py --publish --since 2026-11-01
"""
from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from air_briefing.llm import embedder_from_env  # noqa: E402

CHUNK_CHARS = 900
OVERLAP = 150

SOURCE_SQL = """
select v.event_version_id::text, v.type_code, t.label_ko, v.scope_kind, v.title, v.summary,
       coalesce(v.announced_at, (v.announced_date::timestamp at time zone 'Asia/Seoul')) as available_at,
       v.known_from,
       d.document_id::text, d.source_kind, d.publisher, d.canonical_url, d.raw_ref,
       coalesce(array_agg(distinct i.instrument_id::text) filter (where i.instrument_id is not null), '{}') as instrument_ids,
       (select string_agg(coalesce(f.metric_code, '값') || coalesce(' (' || f.period_key || ')', '') || ' '
                          || coalesce(f.value_number::text, f.value_text, '') || coalesce(f.unit, ''), ', ' order by f.fact_key)
          from air.event_facts f where f.event_version_id = v.event_version_id) as facts
from air.event_versions v
join air.event_types t using (type_code)
left join lateral (
  select d.* from air.event_evidence ev join air.source_documents d using (document_id)
  where ev.event_version_id = v.event_version_id order by ev.linked_at limit 1) d on true
left join air.event_targets et on et.event_version_id = v.event_version_id and et.review_status <> 'rejected'
left join air.instruments i on et.instrument_id = i.instrument_id
                            or (et.entity_id is not null and et.entity_id = i.issuer_entity_id)
where v.stage not in ('scheduled', 'withdrawn')
  and coalesce(v.announced_at, (v.announced_date::timestamp at time zone 'Asia/Seoul')) >= %(since)s
group by v.event_version_id, v.type_code, t.label_ko, v.scope_kind, v.title, v.summary, available_at, v.known_from,
         d.document_id, d.source_kind, d.publisher, d.canonical_url, d.raw_ref
"""

UPSERT_SQL = """
insert into air.briefing_chunks
  (document_id, event_version_id, chunk_no, source_kind, type_code, scope_kind, title, body,
   canonical_url, available_at, known_from, instrument_ids, content_hash, embedding, embed_model)
values (%(document_id)s, %(event_version_id)s, %(chunk_no)s, %(source_kind)s, %(type_code)s, %(scope_kind)s,
        %(title)s, %(body)s, %(canonical_url)s, %(available_at)s, %(known_from)s, %(instrument_ids)s::uuid[], %(content_hash)s,
        %(embedding)s::extensions.vector, %(embed_model)s)
on conflict (content_hash) do update set
  embedding = excluded.embedding, embed_model = excluded.embed_model
where air.briefing_chunks.embedding is null and excluded.embedding is not null
"""


def split_text(text: str, size: int = CHUNK_CHARS, overlap: int = OVERLAP) -> list[str]:
    text = text.strip()
    if len(text) <= size:
        return [text]
    out, start = [], 0
    while start < len(text):
        out.append(text[start:start + size])
        if start + size >= len(text):
            break
        start += size - overlap
    return out


def build_chunks(row: dict, body_root: Path | None) -> list[dict]:
    head = f"[{row['label_ko']}] {row['title']}"
    parts = [head]
    if row.get("summary"):
        parts.append(row["summary"])
    if row.get("facts"):
        parts.append("사실: " + row["facts"])
    if row.get("publisher"):
        parts.append("출처: " + row["publisher"])
    base = "\n".join(parts)
    body = ""
    if body_root and row.get("raw_ref"):
        path = (body_root / row["raw_ref"]).resolve()
        if path.is_file() and body_root.resolve() in path.parents:
            body = path.read_text(encoding="utf-8", errors="ignore")
    texts = [base] if not body else [f"{head}\n{piece}" for piece in split_text(body)]
    if body:
        texts.insert(0, base)
    chunks = []
    for no, text in enumerate(texts):
        h = hashlib.sha256(f"{row['event_version_id']}|{no}|{text}".encode("utf-8")).hexdigest()
        chunks.append({
            "document_id": row.get("document_id"), "event_version_id": row["event_version_id"], "chunk_no": no,
            "source_kind": row.get("source_kind") or "event", "type_code": row["type_code"],
            "scope_kind": row["scope_kind"], "title": row["title"], "body": text,
            "canonical_url": row.get("canonical_url"), "available_at": row["available_at"],
            "known_from": row.get("known_from"),
            "instrument_ids": row["instrument_ids"], "content_hash": h,
            "embedding": None, "embed_model": None,
        })
    return chunks


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="브리핑 RAG 조각 적재")
    ap.add_argument("--since", default="2024-01-01")
    ap.add_argument("--body-root", help="원문 텍스트 폴더 (source_documents.raw_ref 기준)")
    ap.add_argument("--publish", action="store_true")
    args = ap.parse_args(argv)

    from air_briefing.repository import SupabaseRepository, connect
    conn = connect()
    try:
        repo = SupabaseRepository(conn)
        if "briefing_chunks" in repo.missing_tables:
            raise SystemExit("air.briefing_chunks 가 없다. db/migrations/20_briefing.sql 을 먼저 적용하라.")
        with conn.cursor() as cur:
            cur.execute(SOURCE_SQL, {"since": args.since})
            rows = cur.fetchall()
        body_root = Path(args.body_root) if args.body_root else None
        chunks = [c for r in rows for c in build_chunks(r, body_root)]
        print(f"사건 {len(rows)}건 → 조각 {len(chunks)}개 (종목 붙은 조각 {sum(1 for c in chunks if c['instrument_ids'])}개)")
        if not args.publish:
            print("미리보기만 했다. 적재하려면 --publish")
            return 0
        embed = embedder_from_env()
        if embed:
            for i in range(0, len(chunks), 64):
                batch = chunks[i:i + 64]
                for c, v in zip(batch, embed([c["body"] for c in batch], "document")):
                    c["embedding"] = "[" + ",".join(f"{x:.7f}" for x in v) + "]"
                    c["embed_model"] = embed.model
        else:
            print("VOYAGE_API_KEY 없음 → 임베딩 없이 적재 (검색은 3-gram + 최신순)")
        with conn.cursor() as cur:
            cur.executemany(UPSERT_SQL, chunks)
        print(f"적재 완료: {len(chunks)}개 (이미 있던 조각은 임베딩만 채움)")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
