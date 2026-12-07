-- ============================================================================
-- 21. 장중 이상치 (흐름 6) — 기준값 k, 종목별 새벽 기준, 신호 테이블의 장중 컬럼
--
-- 작성: 2026-12-07.
-- 전제: 18_anomaly_beta.sql 적용 (air.anomaly_signals.beta). 18 → 21 순서로 적용한다.
--       20_briefing.sql 과는 겹치는 테이블이 없어 순서와 무관하다.
--
-- 흐름
--   새벽  flows/06-anomaly-intraday/nightly_baseline.py --publish
--         로컬 5분봉(매일 갱신)으로 종목별 기준을 다시 계산해 intraday_baselines 에 올린다.
--         기준값 k(시간대 6구간 × 규모군)는 intraday_thresholds 에 같은 param_version 으로 올린다.
--   장중  flows/06-anomaly-intraday/realtime_judge.py
--         data_asof 가 오늘보다 이전인 가장 최근 기준을 읽고, 5분봉이 끝날 때마다 판정한다.
--         알림은 anomaly_signals 에 signal_scope = 'intraday' 로 넣는다.
--
-- 왜 슬롯 값을 배열로 두는가
--   종목당 슬롯 77개 × 2 (center, scale). 행으로 펴면 하루 약 58,000행, 배열이면 약 760행이다.
--   장중 판정은 종목의 77개를 한 번에 읽고, 슬롯 하나만 따로 읽는 쿼리는 없다.
--   배열 순서 = 슬롯 09:00, 09:05, …, 15:15, 15:30 (봉 시작 시각, 15:20·15:25 없음).
--
-- 왜 trade_date 가 아니라 data_asof 인가
--   새벽 계산 시점에는 다음 거래일(휴장일 반영)을 확정할 거래일 달력이 없다.
--   "어느 날까지의 데이터로 만들었나"만 적고, 장중 판정이 오늘보다 이전인 가장 최근 data_asof 를 고른다.
--
-- 보관: nightly_baseline.py 가 올릴 때 data_asof 가 30일보다 오래된 기준을 지운다.
--   알림 행에 판정에 쓴 center·scale·β 가 함께 실리므로 지난 기준이 없어도 근거는 남는다.
-- ============================================================================

-- ---------------------------------------------------------------------------
-- 1. intraday_thresholds — 시간대 구간 × 규모군 기준값 k (prototype/thresholds.json)
-- ---------------------------------------------------------------------------
create table air.intraday_thresholds (
  param_version text not null,
  size_group    text not null check (size_group in ('대형주','중형주','소형주','미분류')),
  bucket        text not null,            -- '09:00-09:15' 처럼 첫 슬롯-끝 슬롯
  slot_from     time not null,
  slot_to       time not null,
  k             numeric not null check (k > 0),
  budget_k_on   numeric not null,         -- 알림 예산 기준 (흐름 5 종가 k_on)
  created_at    timestamptz not null default now(),

  primary key (param_version, size_group, bucket),
  constraint intraday_thresholds_slot_check check (slot_from <= slot_to),
  constraint intraday_thresholds_param_version_check check (btrim(param_version) <> '')
);

-- ---------------------------------------------------------------------------
-- 2. intraday_baselines — 종목별 기준 (다음 거래일 판정용)
-- ---------------------------------------------------------------------------
create table air.intraday_baselines (
  instrument_id uuid not null references air.instruments(instrument_id),
  data_asof     date not null,            -- 계산에 쓴 마지막 거래일. 그다음 거래일 판정에 쓴다
  param_version text not null,
  size_group    text not null check (size_group in ('대형주','중형주','소형주','미분류')),
  index_code    text not null check (index_code in ('001','101')),
  index_proxy   text not null,            -- 장중 지수 대용 ETF (069500 / 229200)
  beta          numeric not null,         -- 판정일 β (data_asof 까지 250일, 13_build_beta.py)
  sigma_daily   numeric not null check (sigma_daily > 0),   -- 1.4826·MAD(60일 종가 초과수익률)
  daily_median  numeric,
  n_daily       integer not null,         -- σ 창 유효 일수
  n_window      integer not null,         -- 120일 창 유효 일수
  last_day      date not null,            -- 종목 데이터 마지막 거래일 (거래정지면 data_asof 보다 이르다)
  slot_center   real[] not null,          -- 슬롯별 중앙값_120(ε)
  slot_scale    real[] not null,          -- 슬롯별 σ·√g. NULL 원소 = 그 슬롯 판정 안 함
  computed_at   timestamptz not null default now(),

  primary key (instrument_id, data_asof, param_version),
  constraint intraday_baselines_slots_check
    check (cardinality(slot_center) = 77 and cardinality(slot_scale) = 77),
  constraint intraday_baselines_param_version_check check (btrim(param_version) <> '')
);

-- 장중 판정이 "오늘 이전 가장 최근 기준"을 찾는다
create index intraday_baselines_asof_idx
  on air.intraday_baselines using btree (data_asof desc, param_version);

-- ---------------------------------------------------------------------------
-- 3. anomaly_signals — 장중 알림도 같은 테이블에 넣는다
--    param_version 이 흐름 5(price-exret-…)와 다르므로(intraday-v4b-…) 기존 unique 키
--    (instrument_id, trade_date, direction, param_version) 가 "하루 종목당 방향별 1회"를 그대로 지킨다.
--    근거 컬럼 대응 (장중):
--      stock_return = 시가 대비 누적 log 수익률, index_code/index_return = 대용 ETF 와 그 누적수익률,
--      excess_return = ε, baseline_median = center(τ), baseline_scale = σ·√g(τ), baseline_window = 120,
--      baseline_count = 120일 창 유효 일수, threshold_on = k, threshold_off·cooldown = NULL
-- ---------------------------------------------------------------------------
alter table air.anomaly_signals
  add column if not exists signal_scope  text not null default 'close',
  add column if not exists bar_time      time,      -- 알림이 난 5분봉 (봉 시작 시각)
  add column if not exists time_bucket   text,      -- 시간대 구간
  add column if not exists baseline_asof date;      -- 쓴 기준의 data_asof

alter table air.anomaly_signals
  add constraint anomaly_signals_scope_check check (signal_scope in ('close','intraday'));

alter table air.anomaly_signals
  add constraint anomaly_signals_intraday_fields_check
  check ((signal_scope = 'intraday') = (bar_time is not null));

comment on column air.anomaly_signals.signal_scope is
  'close = 흐름 5 장마감 판정, intraday = 흐름 6 장중 판정 (5분봉)';
comment on column air.anomaly_signals.bar_time is
  '장중 알림이 난 5분봉 시작 시각 (KST). 종가 판정이면 NULL';
comment on table air.intraday_baselines is
  '흐름 6 장중 판정 기준. 새벽 nightly_baseline.py 가 올린다. 슬롯 배열 순서는 09:00…15:15, 15:30 (77개)';
comment on table air.intraday_thresholds is
  '흐름 6 시간대 구간 × 규모군 기준값 k. prototype/select_thresholds.py 가 고른 값';

-- 발송 결정은 "그날 장중 신호"를 시각 순으로 읽는다
create index anomaly_signals_intraday_idx
  on air.anomaly_signals using btree (trade_date desc, bar_time)
  where signal_scope = 'intraday';

-- ---------------------------------------------------------------------------
-- 4. RLS — 시스템 데이터 관례 (13번과 같다): 켜고 정책은 두지 않는다. 서버 측 연결만 읽고 쓴다
-- ---------------------------------------------------------------------------
alter table air.intraday_thresholds enable row level security;
alter table air.intraday_baselines  enable row level security;
