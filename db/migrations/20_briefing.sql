-- ============================================================================
-- 20. 정기 브리핑 (흐름 7) — 아침·점심·장마감·취침 전 4회
--
-- 작성: 2026-12-07. 운영 적용 2026-12-08 (Supabase 마이그레이션 이름 20_briefing).
-- 설계: flows/07-briefing/README.md
--
-- 왜 필요한가
--   브리핑은 "숫자(시세·수급·지표)" 와 "이유(공시·공식 발표)" 로 이뤄진다.
--   이유 쪽은 이미 있다: events / event_versions / event_evidence / source_documents.
--   숫자 쪽이 비어 있다. 지금 Supabase 에는
--     - 종목·지수 시세가 없다 (시세 원천은 로컬 parquet 이다)
--     - 투자자별 수급이 없다
--     - 종목 이름이 없다 (instruments 2,782건 중 issuer_entity_id 가 붙은 것은 일부뿐)
--     - 미국 종목이 없다 (listing_venue 가 전부 KRX)
--   그래서 브리핑이 읽을 숫자 테이블 3개와, RAG 조각·생성 기록 테이블 2개를 더한다.
--
-- 원칙
--   (1) 숫자는 RAG 로 꺼내지 않는다. 구조화 테이블에서 SQL 로 꺼낸다.
--       벡터 검색은 "왜 움직였나" 를 설명할 근거 문서에만 쓴다.
--   (2) 모든 숫자 행은 기준시각(as_of)·단위(unit)·잠정 여부(is_provisional)를 갖는다.
--       LLM 은 이 세 값을 그대로 옮겨 쓴다.
--   (3) RAG 조각은 발표 시각(available_at)과 적재 시각(known_from)을 함께 갖는다.
--       시간 창은 발표 시각으로, 미래 누설 방지는 적재 시각으로 자른다.
--       known_from 만 쓰면 안 된다: 금리 결정 40건(2022~2026)을 2026-12-05 에 백필해서
--       known_from 이 전부 12-05 다. 발표 시각으로 자르지 않으면 그날 "새 사건" 40건이 된다.
--   (4) 새 테이블은 전부 RLS 를 켠다. 사용자 직결은 briefing_runs 하나뿐이고
--       나머지는 정책 없이 서비스 롤 중계로 읽는다 (백엔드_연결_테이블_분류 문서와 같은 방식).
-- ============================================================================

create extension if not exists vector  with schema extensions;
create extension if not exists pg_trgm with schema extensions;

-- ---------------------------------------------------------------------------
-- 1. instrument_profiles — 종목 이름·시장. instruments 에는 이름이 없다.
--    브리핑 문장은 "삼성전자" 로 써야 하고, 사용자가 "삼전" 이라 불러도 찾아야 한다.
-- ---------------------------------------------------------------------------
create table air.instrument_profiles (
  instrument_id uuid primary key references air.instruments(instrument_id),
  name_ko       text not null,
  name_en       text,
  market        text not null
                check (market in ('KOSPI','KOSDAQ','KONEX','NASDAQ','NYSE','AMEX','OTHER')),
  sector_label  text,                      -- 사람이 읽는 업종명 (표시용)
  aliases       text[] not null default '{}',  -- 약칭: '삼전', '두에빌'
  updated_at    timestamptz not null default now(),
  constraint instrument_profiles_name_check check (btrim(name_ko) <> '')
);
create index instrument_profiles_aliases_idx on air.instrument_profiles using gin (aliases);

-- ---------------------------------------------------------------------------
-- 2. market_quotes — 시세 스냅샷. 종목·지수·환율·금리·원자재·선물 공통.
--    수집기가 슬롯 직전에 한 번씩 넣는다 (07:20 / 12:20 / 16:00 / 22:20).
--    같은 대상·세션·시각은 한 행. 다시 넣으면 갱신한다 (publish_quotes.py).
-- ---------------------------------------------------------------------------
create table air.market_quotes (
  quote_id        bigint generated always as identity primary key,
  subject_kind    text not null
                  check (subject_kind in ('instrument','index','fx','rate','commodity','future','crypto')),
  subject_code    text not null,           -- 종목은 instruments.symbol, 나머지는 아래 코드표
  instrument_id   uuid references air.instruments(instrument_id),
  session         text not null
                  check (session in ('pre','regular','after','close','overnight')),
  as_of           timestamptz not null,    -- 이 값이 유효한 시각 (체결 기준)
  price           numeric not null,
  prev_close      numeric,
  change_pct      numeric,                 -- 전일 종가 대비 %. 수집기가 계산해 넣는다
  volume          numeric,
  avg_volume_20d  numeric,                 -- "거래량이 평소와 다른가" 판단용
  unit            text not null,           -- 'KRW','USD','pt','%','USD/bbl' ...
  is_provisional  boolean not null,        -- 장중·프리마켓 값은 true
  source          text not null,           -- 'kiwoom','krx','manual' ...
  observed_at     timestamptz not null default now(),

  constraint market_quotes_instrument_check
    check ((subject_kind = 'instrument') = (instrument_id is not null)),
  constraint market_quotes_close_final_check
    check (session <> 'close' or not is_provisional),
  constraint market_quotes_key unique (subject_kind, subject_code, session, as_of)
);
create index market_quotes_latest_idx
  on air.market_quotes (subject_kind, subject_code, as_of desc);

comment on column air.market_quotes.subject_code is
  '지수: KOSPI, KOSDAQ, SPX, NDX, DJI, SOX / 선물: ES, NQ, KOSPI200F / '
  '환율: USDKRW, DXY / 금리: UST10Y, UST2Y, KTB3Y / 원자재: WTI, GOLD';

-- ---------------------------------------------------------------------------
-- 3. market_flows — 투자자별 순매수. 시장 전체와 종목 단위.
-- ---------------------------------------------------------------------------
create table air.market_flows (
  flow_id         bigint generated always as identity primary key,
  subject_kind    text not null check (subject_kind in ('market','instrument')),
  subject_code    text not null,           -- 'KOSPI','KOSDAQ' 또는 종목 symbol
  instrument_id   uuid references air.instruments(instrument_id),
  trade_date      date not null,
  as_of           timestamptz not null,
  investor        text not null check (investor in ('foreign','institution','individual')),
  net_value       numeric,                 -- 순매수 금액
  net_volume      numeric,                 -- 순매수 수량
  unit            text not null,           -- 'KRW_100M'(억원), 'shares' ...
  is_provisional  boolean not null,
  source          text not null,
  observed_at     timestamptz not null default now(),

  constraint market_flows_instrument_check
    check ((subject_kind = 'instrument') = (instrument_id is not null)),
  constraint market_flows_key unique (subject_kind, subject_code, investor, as_of)
);
create index market_flows_latest_idx
  on air.market_flows (subject_kind, subject_code, trade_date desc, as_of desc);

-- ---------------------------------------------------------------------------
-- 4. briefing_chunks — RAG 문서 조각
--    원천: event_versions(제목·요약·사실) + source_documents(제목·URL) + (있으면) 원문 본문.
--    원문 본문은 지금 DB 에 없다 (source_documents.raw_ref 만 있다).
--    index_documents.py 가 만든다. content_hash 로 중복 없이 다시 돌릴 수 있다.
-- ---------------------------------------------------------------------------
create table air.briefing_chunks (
  chunk_id          uuid primary key default gen_random_uuid(),
  document_id       uuid references air.source_documents(document_id),
  event_version_id  uuid references air.event_versions(event_version_id),
  chunk_no          integer not null default 0,
  source_kind       text not null,         -- source_documents.source_kind 또는 'event'
  type_code         text references air.event_types(type_code),
  scope_kind        text,                  -- issuer / sector / market
  title             text,
  body              text not null,
  canonical_url     text,
  available_at      timestamptz not null,  -- 공시·발표 시각 (날짜만 있으면 그날 00:00 KST). 시간 창은 이것으로 자른다
  known_from        timestamptz,           -- DB 가 알게 된 시각. 마감 뒤에 적재된 조각은 검색에서 뺀다
  instrument_ids    uuid[] not null default '{}',
  content_hash      text not null unique,
  embedding         extensions.vector(1024),
  embed_model       text,
  created_at        timestamptz not null default now(),

  constraint briefing_chunks_origin_check
    check (num_nonnulls(document_id, event_version_id) >= 1),
  constraint briefing_chunks_embed_check
    check ((embedding is null) = (embed_model is null))
);
create index briefing_chunks_available_idx  on air.briefing_chunks (available_at desc);
create index briefing_chunks_instr_idx      on air.briefing_chunks using gin (instrument_ids);
create index briefing_chunks_trgm_idx
  on air.briefing_chunks using gin (body extensions.gin_trgm_ops);
create index briefing_chunks_embedding_idx
  on air.briefing_chunks using hnsw (embedding extensions.vector_cosine_ops);

-- ---------------------------------------------------------------------------
-- 5. briefing_runs — 생성 기록. 무엇을 보고 무엇을 썼는지 남긴다.
--    context 에 LLM 이 본 사실 묶음 전체를, verification 에 검증 결과를 둔다.
--    "이 숫자 어디서 나왔나" 를 나중에 되짚을 수 있어야 한다.
-- ---------------------------------------------------------------------------
create table air.briefing_runs (
  briefing_id     uuid primary key default gen_random_uuid(),
  user_id         uuid not null,
  slot            text not null check (slot in ('morning','midday','close','night')),
  briefing_date   date not null,           -- KST 날짜
  cutoff_at       timestamptz not null,    -- 이 시각까지 알 수 있던 것만 썼다
  context         jsonb not null,
  context_hash    text not null,
  prompt_version  text not null,
  model           text,                    -- 폴백 템플릿이면 NULL
  output          jsonb,
  output_text     text,
  verification    jsonb,
  status          text not null default 'draft'
                  check (status in ('draft','verified','fallback','rejected','sent','failed')),
  created_at      timestamptz not null default now(),
  constraint briefing_runs_once unique (user_id, slot, briefing_date)
);

-- ---------------------------------------------------------------------------
-- 6. 발송 장부를 하나로: notification_deliveries 에 briefing_id 를 더한다
-- ---------------------------------------------------------------------------
alter table air.notification_deliveries
  add column briefing_id uuid references air.briefing_runs(briefing_id);

alter table air.notification_deliveries
  drop constraint notification_deliveries_target_check;
alter table air.notification_deliveries
  add constraint notification_deliveries_target_check
  check (alert_id is not null or signal_id is not null or briefing_id is not null);

create unique index notification_deliveries_briefing_idx
  on air.notification_deliveries using btree (user_id, briefing_id, channel)
  where briefing_id is not null;

-- ---------------------------------------------------------------------------
-- 7. RLS — 새 테이블 전부 켠다. 사용자 직결은 briefing_runs 하나.
-- ---------------------------------------------------------------------------
alter table air.instrument_profiles enable row level security;
alter table air.market_quotes       enable row level security;
alter table air.market_flows        enable row level security;
alter table air.briefing_chunks     enable row level security;
alter table air.briefing_runs       enable row level security;

create policy read_own_briefing_runs on air.briefing_runs
  for select using (user_id = (select auth.uid()));

-- ---------------------------------------------------------------------------
-- 8. 하이브리드 검색 — 벡터 + 3-gram, 순위 융합(RRF)
--    p_query_embedding 이 NULL 이면 3-gram 과 최신순만으로 찾는다 (임베딩 키가 없을 때).
--    시간 창(p_from, p_to] 와 종목 필터가 먼저다. 점수는 그 안에서만 매긴다.
--    p_include_market: 종목이 안 붙은 시장·섹터 사건(금리 결정 등)도 함께 볼지.
-- ---------------------------------------------------------------------------
create or replace function air.match_briefing_chunks(
  p_query_text      text,
  p_query_embedding extensions.vector(1024),
  p_instrument_ids  uuid[],
  p_from            timestamptz,
  p_to              timestamptz,
  p_limit           integer default 8,
  p_include_market  boolean default true
) returns table (
  chunk_id uuid, document_id uuid, event_version_id uuid, source_kind text,
  type_code text, title text, body text, canonical_url text,
  available_at timestamptz, instrument_ids uuid[], score double precision
)
language sql stable
set search_path = air, extensions, public
as $$
  with candidates as (
    select c.*
    from air.briefing_chunks c
    where c.available_at >  p_from
      and c.available_at <= p_to
      and (c.known_from is null or c.known_from <= p_to)
      and ( c.instrument_ids && coalesce(p_instrument_ids, '{}')
            or (p_include_market and c.scope_kind in ('market','sector')) )
  ),
  by_vector as (
    select c.chunk_id, row_number() over (order by c.embedding <=> p_query_embedding) as rk
    from candidates c
    where p_query_embedding is not null and c.embedding is not null
  ),
  by_text as (
    select c.chunk_id,
           row_number() over (order by similarity(c.body, coalesce(p_query_text,'')) desc,
                                       c.available_at desc) as rk
    from candidates c
  )
  select c.chunk_id, c.document_id, c.event_version_id, c.source_kind, c.type_code,
         c.title, c.body, c.canonical_url, c.available_at, c.instrument_ids,
         coalesce(1.0 / (60 + v.rk), 0) + coalesce(1.0 / (60 + t.rk), 0) as score
  from candidates c
  left join by_vector v using (chunk_id)
  left join by_text   t using (chunk_id)
  order by score desc, c.available_at desc
  limit greatest(p_limit, 1);
$$;

revoke all on function air.match_briefing_chunks(text, extensions.vector, uuid[], timestamptz, timestamptz, integer, boolean) from public, anon, authenticated;

-- ---------------------------------------------------------------------------
-- 9. 서비스 롤 권한 (2026-12-08 적용 때 더함) — 앱 서버 REST 경로(PostgREST, service_role)가 읽을 수 있게.
--    air 스키마는 기본 권한이 없어 표마다 준다 (공시 반응 표와 같은 방식).
-- ---------------------------------------------------------------------------
grant select on air.instrument_profiles, air.market_quotes, air.market_flows,
                air.briefing_chunks, air.briefing_runs to service_role;
grant execute on function air.match_briefing_chunks(text, extensions.vector, uuid[], timestamptz, timestamptz, integer, boolean)
  to service_role;
