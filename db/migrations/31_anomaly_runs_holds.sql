-- ============================================================================
-- 31. 이상치 판정 실행 기록·보류 종목 — air.anomaly_runs · air.anomaly_holds
--
-- 작성: 2026-12-10.
-- 전제: 13_alerting.sql (air.instruments), 28_anomaly_universe.sql. 다른 마이그레이션과 겹치는 테이블 없음.
--
-- 왜
--   앱(키바 서버)은 판정 대상(air.anomaly_universe) 종목이면 팀 판정만 쓰고, 그날 판정 행이 없으면 '이상 없음' 으로 본다
--   (2026-12-09 결정). 그런데 행이 없는 이유가 셋이라 앱이 구분할 수 없었다.
--     ① 판정했고 정상  ② 판정 보류 (기준선 이력 부족, 그날 값 없음)  ③ 판정 작업이 돌지 않음
--   ② 는 12-09 에 17종목이었고, 이 종목들은 팀 판정도 자체 판정도 받지 못했다. ③ 은 PC 가 꺼지면 생긴다.
--   anomaly_runs 로 ③ 을, anomaly_holds 로 ② 를 알린다. 앱은 보류 종목이나 실행 기록이 없는 날만 자체 판정으로 대신한다.
--
-- 쓰는 곳
--   올리기: flows/05-anomaly-daily/daily_check.py --publish (publish.py publish_run). 판정한 거래일마다 실행 1행 + 보류 종목 행
--           같은 거래일·param_version 을 다시 돌리면 실행 행은 덮어쓰고 보류 행은 바꿔 넣는다
--   읽기:   앱 app/clients/supabase.py (service_role, PostgREST)
--   흐름 6(장중)은 아직 쓰지 않는다. scope 칸은 나중에 장중 실행 기록을 같은 표에 넣을 자리다
-- ============================================================================
begin;

create table if not exists air.anomaly_runs (
  signal_scope   text not null check (signal_scope in ('close','intraday')),
  trade_date     date not null,
  param_version  text not null,
  universe_count int  not null check (universe_count >= 0),   -- 판정 대상 종목 수
  normal_count   int  not null check (normal_count >= 0),
  alert_count    int  not null check (alert_count >= 0),      -- 알림 종목 수 (방향 둘이면 1)
  hold_count     int  not null check (hold_count >= 0),       -- 보류 + 그날 행 없음
  finished_at    timestamptz not null default now(),
  primary key (signal_scope, trade_date, param_version)
);

create table if not exists air.anomaly_holds (
  signal_scope   text not null check (signal_scope in ('close','intraday')),
  trade_date     date not null,
  param_version  text not null,
  instrument_id  uuid not null references air.instruments(instrument_id),
  symbol         text not null,
  reason         text not null check (reason in ('short_history','no_value','no_data')),
  baseline_count int,                                          -- 기준선 유효 값 수 (short_history 일 때 얼마나 모자랐나)
  baseline_min_valid int,
  primary key (signal_scope, trade_date, param_version, instrument_id),
  foreign key (signal_scope, trade_date, param_version)
    references air.anomaly_runs (signal_scope, trade_date, param_version) on delete cascade
);

create index if not exists anomaly_holds_date_idx on air.anomaly_holds (trade_date, symbol);

comment on table air.anomaly_runs is
  '이상치 판정 작업이 그 거래일을 판정했다는 기록. 행이 없으면 그날 판정이 돌지 않은 것 (앱은 이때 팀 판정을 믿지 않는다).';
comment on table air.anomaly_holds is
  '판정 대상인데 그날 판정하지 못한 종목. short_history = 기준선 유효 값이 min_valid 미만 (상장 직후·긴 거래정지 뒤), '
  'no_value = 그날 값이 없음 (거래량 10주 이하·정규장 종가 없음·거래정지), no_data = 그날 시세 행 자체가 없음.';

-- RLS: 시스템 데이터 관례 (13·21·28번과 같다). 켜고 정책은 두지 않는다. 서버 측 연결만 읽는다
alter table air.anomaly_runs enable row level security;
alter table air.anomaly_holds enable row level security;
grant select on air.anomaly_runs, air.anomaly_holds to service_role;

-- 보관: anomaly_signals 와 같이 1년 (ops/retention.py 에 같은 정책을 더한다)

commit;
