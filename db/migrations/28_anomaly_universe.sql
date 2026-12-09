-- ============================================================================
-- 28. 이상치 판정 대상 종목 (유니버스) — air.anomaly_universe
--
-- 작성: 2026-12-09.
-- 전제: 13_alerting.sql (air.instruments 참조). 다른 마이그레이션과 겹치는 테이블 없음.
--
-- 왜
--   앱(키바 서버)은 데이터팀이 판정하는 종목(흐름 5 종가 791 · 흐름 6 장중 757, 코스피 보통주)에는
--   자체 판정을 하지 않고 팀 판정만 쓴다 (2026-12-09 결정). 서버에는 종목별 β 가 없어 흐름 5 와 같은 판정을 못 한다.
--   그런데 유니버스 목록이 로컬(stock_universe_flags.csv)에만 있어 서버는 '코스피 + 코드 끝자리 0' 으로 근사했고,
--   코스피 ETF·스팩·리츠를 대상으로 잘못 잡았다. 이 표가 그 목록이다.
--
-- 쓰는 곳
--   올리기: flows/05-anomaly-daily/publish_universe.py --publish (목록 전체를 바꿔 넣는다. 빠진 종목은 지운다)
--   읽기:   앱 app/clients/supabase.py anomaly_universe() (service_role, PostgREST)
-- ============================================================================
begin;

create table if not exists air.anomaly_universe (
  universe      text not null check (universe in ('kospi_common')),
  instrument_id uuid not null references air.instruments(instrument_id),
  symbol        text not null,
  index_code    text not null check (index_code in ('001','101')),
  asof          date not null,                    -- 목록을 만든 날 (종목 플래그·5분봉 파일 기준)
  published_at  timestamptz not null default now(),
  primary key (universe, instrument_id)
);

create index if not exists anomaly_universe_symbol_idx on air.anomaly_universe (symbol);

comment on table air.anomaly_universe is
  '데이터팀 이상치 판정 대상 종목. kospi_common = 코스피 보통주에서 ETF·ETN·스팩·리츠·인프라펀드·기본 제외 빼고 5분봉 있는 종목 (흐름 5 종가 판정). 흐름 6 장중은 이 중 기준 이력이 충분한 종목. 원본 flows/05-anomaly-daily/air_anomaly/universe.py';

-- RLS: 시스템 데이터 관례 (13·21번과 같다). 켜고 정책은 두지 않는다. 서버 측 연결만 읽는다
alter table air.anomaly_universe enable row level security;
grant select on air.anomaly_universe to service_role;

commit;
