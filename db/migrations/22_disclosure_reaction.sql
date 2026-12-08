-- ============================================================================
-- 22. 공시 반응 — 앱이 바로 쓰는 값만 (공시 유형 반응 배수, 종목 섹터·규모, 같은 종목 최근 사례 3건)
--
-- 작성: 2026-12-08. 같은 날 처음 판(분석 결과 전체: 칸 1,440행 · 사건 29,081행 × 27열)을 이 판으로 바꿨다.
-- 2026-12-08 별점 열(stars)을 뺐다 (마이그레이션 23 과 같은 결정: 반응성으로 별점을 매기지 않는다).
--   대신 신뢰구간(ci_low·ci_high)과 표본 수(n)를 싣는다. '평소보다 확실히 크다' 는 ci_low > 1 로 판단한다.
--
-- **운영 DB 상태 (2026-12-08 10:00 확인): 이 판이 적용돼 있다.** Supabase 이력은 22_disclosure_reaction(처음 판)
--   → 22b_disclosure_reaction_app_only → 22c_disclosure_reaction_no_stars 세 단계다. 새 DB 에서는 이 파일 하나로 같은 상태가 된다.
--   아래 drop 은 처음 판(cells 18열 · events · 뷰 stock_latest)이 남아 있는 DB 를 위한 것이다 (빈 테이블이라 잃는 값이 없다).
--   분석 결과 전체는 로컬(analysis-data/parquet/reaction/data/disclosure-v1)에 두고, 운영 DB 에는 앱이 읽는 것만 올린다.
-- 전제: 없음 (다른 air 테이블을 참조하지 않는다. 종목은 종목코드 문자열).
--
-- 원천 → 테이블 (load_disclosure_reaction.py 가 만들어 통째로 바꿔 넣는다)
--   sector_shrunk.csv (1일)   → disclosure_reaction_cells   약 60행
--       섹터별 값이 다른 유형은 잠정실적뿐이라, 나머지 유형은 섹터를 접어 sector = '' 한 행만 둔다.
--       잠정실적은 섹터별 44행 + 섹터 모를 때 행(sector = '', 유형 평균, 구간은 섹터 간 차이까지 넓힌 예측 구간).
--       규모 축은 자사주취득·자사주신탁체결에만 (나머지 size = '전체').
--   precedents.parquet        → disclosure_reaction_stocks  약 2,300행   종목의 가장 최근 측정 사건 당시 섹터·규모
--                             → disclosure_reaction_recent  약 14,000행  (종목, 유형)마다 최근 3건 + 전체 건수
--
-- RLS: 시스템 데이터 관례 (13·21번과 같다). 켜고 정책은 두지 않는다. 앱 서버(service_role)에는 select 만.
-- ============================================================================

begin;

drop view  if exists air.disclosure_reaction_stock_latest;
drop table if exists air.disclosure_reaction_events;
drop table if exists air.disclosure_reaction_cells;

create table air.disclosure_reaction_cells (
  type         text     not null,              -- 잠정실적·공급계약체결·…·자사주신탁해지 (12종, 데이터팀 event_type)
  sector       text     not null default '',   -- 업종지수 코드 (잠정실적만). '' = 섹터와 무관하거나 모름
  size         text     not null,              -- 대형·중형·소형 (자사주 두 유형) / 전체
  relative     double precision not null,              -- 평소 대비 배수 (반영일 1일, 위약 T-10 대비)
  ci_low       double precision not null,              -- 95% 구간 하단. > 1 이면 평소보다 확실히 크다
  ci_high      double precision not null,
  n            integer  not null,                      -- 이 값을 낸 사건 수 (섹터를 접은 칸은 유형(×규모) 전체)
  rule_version text     not null,              -- disclosure-sector-v1
  primary key (type, sector, size)
);

create table air.disclosure_reaction_stocks (
  stock_code text not null primary key,
  sector     text,                             -- 업종지수 코드 (없으면 NULL)
  size       text not null,                    -- 대형·중형·소형: 그 사건 당시 사전 60거래일 거래대금 시장 내 순위
  as_of      date not null                     -- 그 사건의 반영 거래일
);

create table air.disclosure_reaction_recent (
  stock_code     text    not null,
  type           text    not null,
  effective_date date    not null,             -- 반영 거래일 (DART 웹 게시 시각 15:30 기준)
  ar1            double precision not null,             -- 그날 시장조정 초과수익률 (0.012 = +1.2%)
  overlapped     boolean not null,             -- 같은 날 같은 종목 다른 주가영향 공시가 겹쳤나
  n_total        integer not null,             -- 이 종목·유형의 전체 측정 사건 수 (최근 3건만 행으로 둔다)
  primary key (stock_code, type, effective_date)
);

comment on table air.disclosure_reaction_cells is
  '공시 유형(×섹터×규모) 평소 대비 반응 배수·95% 구간·표본 수. 별점은 없다 (23번). 앱 공시 중요도용. 원본은 로컬 disclosure-v1/sector_shrunk.csv';
comment on table air.disclosure_reaction_stocks is
  '종목의 최근 섹터·규모 (가장 최근 측정 공시 당시). 앱이 공시 칸을 고를 때 씀';
comment on table air.disclosure_reaction_recent is
  '같은 종목·유형 공시의 최근 3건 시장조정 반응. 앱 과거 공시 반응용. 원본은 로컬 disclosure-v1/precedents.parquet';

alter table air.disclosure_reaction_cells  enable row level security;
alter table air.disclosure_reaction_stocks enable row level security;
alter table air.disclosure_reaction_recent enable row level security;

grant select on air.disclosure_reaction_cells, air.disclosure_reaction_stocks, air.disclosure_reaction_recent
  to service_role;

commit;
