-- ============================================================================
-- 30. 흐름 7(정기 브리핑) 삭제 — 20_briefing · 26_briefing_retention 되돌리기
--
-- 작성·운영 적용: 2026-12-09.
--
-- 왜
--   정기 브리핑은 앱 서버(TDK backend)가 키움·DART·네이버를 직접 불러 만든다. 흐름 7 은 운영에 들어가지 않았고
--   (정기 실행 없음) 구조화 브리핑도 앱에서 빠져 흐름 7 코드(flows/07-briefing)를 지웠다.
--   그 흐름만 쓰던 표·함수·예약 작업·확장을 지운다.
--
-- 사용 확인 (2026-12-09)
--   air-voice-integration · backend · briefing · data_analysis(flows/07 제외) · air-local 수집기 · 등록된 Windows 작업
--   어디에서도 아래 표·함수를 읽거나 쓰지 않는다. 다른 표·뷰의 외래키·의존도 없다.
--   운영 행: market_quotes 17, market_flows 10, briefing_chunks 0, briefing_runs 0, instrument_profiles 0,
--   notification_deliveries 0 (briefing_id 열). vector · pg_trgm 은 briefing_chunks 인덱스와 match_briefing_chunks 만 썼다.
--   지우기 전 백업: analysis-data/backup/flow7_drop_20261209/backup.json (행·열 정의·함수 원문·예약 작업)
-- ============================================================================
begin;

select cron.unschedule('air-briefing-prune');
drop function air.prune_briefing_data(integer, integer);
drop function air.match_briefing_chunks(text, extensions.vector, uuid[], timestamptz, timestamptz, integer, boolean);

-- notification_deliveries: briefing_id 열·인덱스·외래키를 빼고 대상 검사를 13_alerting 모양으로
drop index air.notification_deliveries_briefing_idx;
alter table air.notification_deliveries drop constraint notification_deliveries_target_check;
alter table air.notification_deliveries drop column briefing_id;
alter table air.notification_deliveries
  add constraint notification_deliveries_target_check check (alert_id is not null or signal_id is not null);

drop table air.briefing_runs;
drop table air.briefing_chunks;
drop table air.market_quotes;
drop table air.market_flows;
drop table air.instrument_profiles;

drop extension vector;
drop extension pg_trgm;

commit;
