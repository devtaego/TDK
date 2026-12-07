-- ============================================================================
-- 12. 관심 종목 (watchlist)
--
-- 작성: 2026-12-06. **운영 DB에 적용 완료.**
--
-- 왜 필요한가
--   흐름 5(장마감 후 이상치 판정)의 알림 대상은 "보유 종목 + 관심 종목"이다.
--   보유 종목은 air.portfolio_snapshots + air.positions 로 이미 표현된다.
--   관심 종목은 그 구조에 담을 수 없다. 보유는 "시점 스냅샷 + 그 시점의 수량·평가액"이고,
--   관심은 "지금 지켜보는 목록"이라 스냅샷도 수량도 평가액도 없다.
--   그래서 별도 테이블로 둔다.
--
-- 알아 둘 것
--   관심 종목에는 평가금이 없으므로 "평가금 비율" 우선순위 산식이 돌지 않는다.
--   정렬 규칙은 아직 정해지지 않았다 (docs/05-alerting.md, docs/07-open-items.md D10).
--   그 결정에 따라 watchlist_items 에 sort_order 같은 컬럼이 필요해질 수 있다.
-- ============================================================================

-- ---------------------------------------------------------------------------
-- 1. watchlists — 사용자별 관심 목록
--    사용자가 여러 목록을 만들 수 있게 둔다 (예: "반도체", "배당주").
--    목록을 하나만 쓸 거라면 name 을 NULL 로 두고 사용자당 1행만 만든다.
-- ---------------------------------------------------------------------------
create table air.watchlists (
  watchlist_id uuid primary key default gen_random_uuid(),
  user_id      uuid not null,
  name         text,
  created_at   timestamptz not null default now(),
  updated_at   timestamptz not null default now(),

  constraint watchlists_name_check
    check (name is null or btrim(name) <> '')
);

-- 같은 사용자가 같은 이름의 목록을 두 개 만들지 못하게 한다.
-- 이름이 NULL 인 기본 목록은 사용자당 하나만 허용한다.
create unique index watchlists_user_name_idx
  on air.watchlists using btree (user_id, name)
  where name is not null;

create unique index watchlists_user_default_idx
  on air.watchlists using btree (user_id)
  where name is null;

-- ---------------------------------------------------------------------------
-- 2. watchlist_items — 목록에 담긴 종목
-- ---------------------------------------------------------------------------
create table air.watchlist_items (
  watchlist_id  uuid not null
                references air.watchlists(watchlist_id) on delete cascade,
  instrument_id uuid not null
                references air.instruments(instrument_id),
  added_at      timestamptz not null default now(),
  note          text,

  primary key (watchlist_id, instrument_id),

  constraint watchlist_items_note_check
    check (note is null or btrim(note) <> '')
);

-- 알림 대상 조회: "이 종목을 관심에 담은 사용자" 방향으로 읽는다.
create index watchlist_items_instrument_idx
  on air.watchlist_items using btree (instrument_id, watchlist_id);

-- ---------------------------------------------------------------------------
-- 3. RLS — 기존 portfolio_snapshots / positions 와 같은 방식
--    본인 것만 읽는다. 쓰기는 서버 측 연결(service_role)이 한다.
--    쓰기 정책이 필요해지면(앱에서 직접 추가·삭제) INSERT/DELETE 정책을 따로 만든다.
-- ---------------------------------------------------------------------------
alter table air.watchlists      enable row level security;
alter table air.watchlist_items enable row level security;

create policy read_own_watchlist on air.watchlists
  for select to authenticated
  using (user_id = (select auth.uid()));

create policy read_own_watchlist_items on air.watchlist_items
  for select to authenticated
  using (exists (
    select 1 from air.watchlists w
     where w.watchlist_id = watchlist_items.watchlist_id
       and w.user_id = (select auth.uid())
  ));
