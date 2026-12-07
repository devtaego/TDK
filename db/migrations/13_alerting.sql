-- ============================================================================
-- 13. 알림 테이블 5개 (이상치 신호 · 히스테리시스 상태 · 사용자 설정 · 발송 이력)
--
-- 작성: 2026-12-06. 초안은 docs/05-alerting.md 에 있었다. 적용하면서 세 가지를 바꿨다.
--
--   (1) anomaly_signals 의 판정 근거를 10개 → 15개로 맞췄다.
--       daily_check.py 가 실제로 내는 컬럼이 15개다. 초안에는 stock_return,
--       baseline_count, baseline_min_valid, threshold_off, cooldown 이 없었다.
--       나중에 컬럼을 늘리면 이미 쌓인 신호에 근거가 비므로 지금 채운다.
--
--   (2) notification_deliveries 의 중복 방지를 부분 유니크 인덱스로 걸었다.
--       alert_id 와 signal_id 가 둘 다 nullable 이라 통짜 unique 로는 막히지 않는다.
--
--   (3) notification_preference_history 에는 외래키를 걸지 않았다.
--       설정을 지워도 변경 이력은 남아야 한다.
--
-- 전제: anomaly_signals.instrument_id 와 alert_states.instrument_id 는
--   air.instruments 를 참조한다. 현재 instruments 는 83건뿐이다(종목 4,326건 아님).
--   **흐름 5 판정 결과를 올리려면 종목 마스터 적재가 먼저다.**
--   테이블 생성 자체는 그와 무관하다.
--
-- 미정 사항: 히스테리시스 기준값(k_on, k_off, N, 쿨다운)과 상태 단위가 산정 중이다.
--   아래는 "종목 × 방향" 단위로 써 두었다. param_version 이 기본키에 들어 있어
--   기준이 바뀌어도 기존 행과 섞이지 않는다. 다만 **상태 단위 자체가 바뀌면
--   alert_states 의 기본키를 고쳐야 한다.** 그때는 새 마이그레이션으로 옮긴다.
-- ============================================================================

-- ---------------------------------------------------------------------------
-- 1. anomaly_signals — 알림 후보만 올린다. 전 종목 판정 로그는 로컬에 둔다.
--    판정 근거를 함께 적어 앱이 시세를 다시 읽지 않게 한다.
-- ---------------------------------------------------------------------------
create table air.anomaly_signals (
  signal_id          uuid primary key default gen_random_uuid(),
  instrument_id      uuid not null references air.instruments(instrument_id),
  trade_date         date not null,
  direction          text not null check (direction in ('up','down')),
  signal_kind        text not null default 'price'
                     check (signal_kind in ('price','data_quality')),

  -- 판정 근거 15개 (daily_check.py 출력과 1:1)
  stock_return       numeric,   -- 종목 로그수익률
  raw_return         numeric,   -- 종목 산술수익률 (사람이 읽는 값)
  index_code         text,      -- 기준 지수 (001 코스피 / 101 코스닥)
  index_return       numeric,   -- 지수 로그수익률
  excess_return      numeric,   -- 초과수익률 = 종목 - 지수
  z_score            numeric,
  baseline_window    integer,   -- N
  baseline_median    numeric,
  baseline_scale     numeric,   -- 1.4826 * MAD
  baseline_count     integer,   -- 창 안의 유효값 수
  baseline_min_valid integer,   -- ceil(0.8N)
  threshold_on       numeric,   -- k_on
  threshold_off      numeric,   -- k_off
  cooldown           integer,
  param_version      text not null,

  judged_at          timestamptz not null default now(),
  event_version_id   uuid references air.event_versions(event_version_id),

  -- 같은 종목·날짜·방향·기준판에서는 신호가 하나다 (하루 1회 규칙)
  unique (instrument_id, trade_date, direction, param_version),

  -- 근거가 비어도 행은 받되, 기준판 표기는 비울 수 없다
  constraint anomaly_signals_param_version_check
    check (btrim(param_version) <> '')
);

-- 발송 결정은 "그날 올라온 신호"를 읽는다
create index anomaly_signals_trade_date_idx
  on air.anomaly_signals using btree (trade_date desc, direction);

-- 종목별 이력 조회
create index anomaly_signals_instrument_idx
  on air.anomaly_signals using btree (instrument_id, trade_date desc);

-- ---------------------------------------------------------------------------
-- 2. alert_states — 히스테리시스 상태 (ARMED ↔ TRIGGERED)
--    |z| >= k_on 이면 발송 후 TRIGGERED, |z| < k_off 를 확인하면 재무장한다.
--    방향별로 독립이다.
-- ---------------------------------------------------------------------------
create table air.alert_states (
  instrument_id      uuid not null references air.instruments(instrument_id),
  direction          text not null check (direction in ('up','down')),
  param_version      text not null,
  state              text not null check (state in ('ARMED','TRIGGERED')),
  last_signal_date   date,
  last_transition_at timestamptz not null default now(),

  primary key (instrument_id, direction, param_version)
);

-- ---------------------------------------------------------------------------
-- 3. notification_preferences — opt-in 이므로 enabled 기본값은 false
--    2단계 발송 결정에 쓰는 두 값이 여기 있다:
--      min_priority = 1차 필터 (우선순위 하한)
--      daily_cap    = 2차 제한 (하루 발송 상한)
-- ---------------------------------------------------------------------------
create table air.notification_preferences (
  pref_id      uuid primary key default gen_random_uuid(),
  user_id      uuid not null,
  category     text not null check (category in ('event','anomaly','schedule')),
  scope        text not null check (scope in ('holdings','watchlist','sector','market')),
  channel      text not null check (channel in ('push','email','inapp')),
  enabled      boolean not null default false,
  daily_cap    integer check (daily_cap is null or daily_cap >= 0),
  min_priority numeric,
  quiet_from   time,
  quiet_to     time,
  updated_at   timestamptz not null default now(),

  unique (user_id, category, scope, channel),

  -- 조용한 시간은 둘 다 있거나 둘 다 없다
  constraint notification_preferences_quiet_check
    check ((quiet_from is null) = (quiet_to is null))
);

-- ---------------------------------------------------------------------------
-- 4. notification_preference_history — 설정 변경 이력
--    외래키를 걸지 않는다. 설정을 지워도 이력은 남아야 한다.
-- ---------------------------------------------------------------------------
create table air.notification_preference_history (
  history_id uuid primary key default gen_random_uuid(),
  pref_id    uuid not null,
  user_id    uuid not null,
  changed_at timestamptz not null default now(),
  before     jsonb,
  after      jsonb
);

create index notification_preference_history_user_idx
  on air.notification_preference_history using btree (user_id, changed_at desc);

-- ---------------------------------------------------------------------------
-- 5. notification_deliveries — 발송 이력. 중복 방지를 DB가 맡는다.
--    지금 흐름 5는 로컬 CSV(out/alert_ledger.csv)를 장부로 쓴다.
--    운영에서는 이 테이블이 장부다.
-- ---------------------------------------------------------------------------
create table air.notification_deliveries (
  delivery_id         uuid primary key default gen_random_uuid(),
  alert_id            uuid references air.alert_outbox(alert_id),
  signal_id           uuid references air.anomaly_signals(signal_id),
  user_id             uuid not null,
  channel             text not null check (channel in ('push','email','inapp')),
  delivery_state      text not null
                      check (delivery_state in ('queued','sent','failed','suppressed')),
  suppress_reason     text
                      check (suppress_reason is null or suppress_reason in
                             ('cap_exceeded','quiet_hours','opt_out','duplicate')),
  provider_message_id text,
  created_at          timestamptz not null default now(),
  sent_at             timestamptz,
  opened_at           timestamptz,
  user_reaction       text,

  -- 사건 알림이거나 이상치 알림이다. 둘 다 비면 무엇을 보냈는지 알 수 없다
  constraint notification_deliveries_target_check
    check (alert_id is not null or signal_id is not null),

  -- 막힌 이유는 suppressed 일 때만 적는다
  constraint notification_deliveries_suppress_check
    check ((delivery_state = 'suppressed') = (suppress_reason is not null))
);

-- 중복 발송 방지. alert_id·signal_id 가 nullable 이라 부분 인덱스로 나눈다
create unique index notification_deliveries_signal_idx
  on air.notification_deliveries using btree (user_id, signal_id, channel)
  where signal_id is not null;

create unique index notification_deliveries_alert_idx
  on air.notification_deliveries using btree (user_id, alert_id, channel)
  where alert_id is not null;

-- 하루 상한 계산: "이 사용자가 오늘 몇 건 보냈나"
create index notification_deliveries_user_sent_idx
  on air.notification_deliveries using btree (user_id, sent_at desc)
  where delivery_state = 'sent';

-- ---------------------------------------------------------------------------
-- 6. RLS — 기존 관례를 그대로 따른다
--    시스템 데이터(anomaly_signals, alert_states)는 RLS 를 켜고 정책을 두지 않는다.
--      → authenticated 는 못 읽는다. 서버 측 연결(service_role)만 읽고 쓴다.
--      events, instruments, alert_outbox 등이 같은 방식이다.
--    사용자 데이터는 본인 것만 읽는 SELECT 정책을 붙인다.
--      portfolio_snapshots.read_own_snapshot, watchlists.read_own_watchlist 와 같다.
--    쓰기는 전부 서버가 한다. 앱에서 직접 설정을 바꾸게 되면 INSERT/UPDATE 정책을
--    그때 따로 만든다.
-- ---------------------------------------------------------------------------
alter table air.anomaly_signals                enable row level security;
alter table air.alert_states                   enable row level security;
alter table air.notification_preferences       enable row level security;
alter table air.notification_preference_history enable row level security;
alter table air.notification_deliveries        enable row level security;

create policy read_own_notification_preferences on air.notification_preferences
  for select to authenticated
  using (user_id = (select auth.uid()));

create policy read_own_notification_preference_history on air.notification_preference_history
  for select to authenticated
  using (user_id = (select auth.uid()));

create policy read_own_notification_deliveries on air.notification_deliveries
  for select to authenticated
  using (user_id = (select auth.uid()));
