-- ============================================================================
-- 29. 흐름 6 기준 표 읽기 권한 — service_role SELECT
--
-- 작성·운영 적용: 2026-12-09.
--
-- 왜
--   21_intraday_anomaly.sql 이 air.intraday_thresholds · air.intraday_baselines 에 RLS 만 켜고
--   service_role 에 SELECT 를 주지 않았다. 앱 서버(백엔드, PostgREST service_role)가 종목별 β·기준을 읽으려 하면
--   권한 오류가 났다. anomaly_signals · disclosure_reaction_* · anomaly_universe 와 같은 관례로 읽기만 연다.
--   쓰기는 계속 흐름 6 배치(직접 연결)만 한다.
-- ============================================================================
begin;

grant select on air.intraday_thresholds, air.intraday_baselines to service_role;

commit;
