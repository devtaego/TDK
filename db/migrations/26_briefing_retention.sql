-- ============================================================================
-- 26. 브리핑 수집 데이터 보존 기간 (흐름 7) — 시세·수급·뉴스를 쌓지 않고 주기적으로 지운다
--
-- 작성·운영 적용: 2026-12-08. 사용자 요청: "누적 데이터가 필요한 거 아니면 주기적으로 삭제".
--
-- 무엇을 얼마나 두나 (브리핑이 실제로 보는 범위 + 여유)
--   market_quotes / market_flows   14일. 브리핑은 마감 시각 전 96시간 안 최신 행, 수급은 4일 안만 읽는다.
--                                  20일 평균 거래량은 수집기가 키움 일봉에서 매번 계산해 넣으므로 DB 이력이 필요 없다.
--                                  14일 = 설·추석 같은 긴 연휴 뒤에도 마지막 종가 행이 남는 여유
--   뉴스 (briefing_chunks source_kind='news' + source_documents provider='NAVER_NEWS')
--                                  14일. 브리핑은 직전 장마감 이후 기사만 찾는다 (길어야 연휴 며칠)
--   지우지 않는 것: 공시·사건 조각(briefing_chunks 의 event 조각), briefing_runs(무엇을 보냈는지 기록),
--                  instrument_profiles(종목 이름), ECOS 일별(그 동기화 함수가 1년을 따로 관리)
--
-- 언제: 매일 03:30 KST (pg_cron, UTC 18:30). 장중·브리핑 시각과 겹치지 않는다.
-- 손으로 돌리기: select * from air.prune_briefing_data();          -- 기본 14일·14일
--               select * from air.prune_briefing_data(30, 7);     -- 시세 30일, 뉴스 7일
-- ============================================================================

create extension if not exists pg_cron;

create or replace function air.prune_briefing_data(p_market_days integer default 14, p_news_days integer default 14)
returns table (market_quotes bigint, market_flows bigint, news_chunks bigint, news_documents bigint)
language plpgsql
security definer
set search_path = air, public
as $$
declare
  q bigint; f bigint; c bigint; d bigint;
begin
  if p_market_days < 7 or p_news_days < 3 then
    raise exception '보존 기간이 너무 짧다 (시세 7일·뉴스 3일 이상): %, %', p_market_days, p_news_days;
  end if;

  delete from air.market_quotes where as_of < now() - make_interval(days => p_market_days);
  get diagnostics q = row_count;

  delete from air.market_flows where as_of < now() - make_interval(days => p_market_days);
  get diagnostics f = row_count;

  delete from air.briefing_chunks
   where source_kind = 'news' and available_at < now() - make_interval(days => p_news_days);
  get diagnostics c = row_count;

  -- 뉴스 원문 기록: 수집기가 넣은 것(NAVER_NEWS)만, 어디에서도 참조하지 않는 것만
  delete from air.source_documents sd
   where sd.provider = 'NAVER_NEWS' and sd.source_kind = 'news'
     and coalesce(sd.published_at, sd.observed_at) < now() - make_interval(days => p_news_days)
     and not exists (select 1 from air.briefing_chunks bc where bc.document_id = sd.document_id)
     -- source_documents 를 참조하는 표 전부 (2026-12-08 운영 외래키 조회). 하나라도 쓰고 있으면 남긴다
     and not exists (select 1 from air.event_evidence x where x.document_id = sd.document_id)
     and not exists (select 1 from air.event_facts x where x.document_id = sd.document_id)
     and not exists (select 1 from air.processing_queue x where x.document_id = sd.document_id)
     and not exists (select 1 from air.event_review_queue x where x.document_id = sd.document_id)
     and not exists (select 1 from air.economic_release_rounds x where x.document_id = sd.document_id)
     and not exists (select 1 from air.economic_release_times x where x.source_document_id = sd.document_id);
  get diagnostics d = row_count;

  return query select q, f, c, d;
end;
$$;

revoke all on function air.prune_briefing_data(integer, integer) from public, anon, authenticated;

-- 같은 이름의 예약이 있으면 바꾼다 (다시 적용해도 하나)
select cron.unschedule(jobid) from cron.job where jobname = 'air-briefing-prune';
select cron.schedule('air-briefing-prune', '30 18 * * *', $cron$select air.prune_briefing_data()$cron$);
