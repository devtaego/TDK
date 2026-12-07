"""Publish only one-year decision-document metadata; keep five-year PDFs local."""
from datetime import date, datetime, timezone
import json
from pathlib import Path
import uuid

from collect_indicators import canonical, sql_literal

HERE = Path(__file__).resolve().parent


def main():
    root=HERE/'data/official'
    lo,hi=date(2025,12,5),date(2026,12,4)
    all_rows=json.loads((root/'verified-rate-decisions.json').read_text(encoding='utf-8'))['rows']
    rows=[r for r in all_rows if lo<=date.fromisoformat(r['date'])<=hi]
    path=root/'rate-pdf-service-batch.json'
    batch={'run_id':str(uuid.uuid4()),'start':str(lo),'end':str(hi),'created_at':datetime.now(timezone.utc).isoformat(),'rows':rows}
    if path.exists():
        prior=json.loads(path.read_text(encoding='utf-8'))
        if prior['rows']==rows:batch=prior
    path.write_text(canonical(batch)+'\n',encoding='utf-8')
    sql=r"""begin;
do $rate_documents$
declare b jsonb := __BATCH__::jsonb;
  item jsonb; sid uuid; did uuid; vid uuid; seen integer:=0; written integer:=0; delta integer;
begin
  perform pg_advisory_xact_lock(hashtextextended('air.ecos_rate_decision_documents',0));
  if exists(select 1 from air.collection_runs where run_id=(b->>'run_id')::uuid) then return; end if;
  insert into air.source_registry(source_code,source_kind,collection_method,endpoint_url,enabled,usage_notes)
  values('bok_rate_decision_pdfs','official_release','http_file','https://www.bok.or.kr/portal/singl/crncyPolicyDrcMtg/listYear.do',true,
    'Original decision PDFs cross-checked against ECOS values and existing events, including holds. 5 years local, 1 year service.')
  on conflict(source_code) do nothing;
  select source_id into sid from air.source_registry where source_code='bok_rate_decision_pdfs';
  for item in select value from jsonb_array_elements(b->'rows') loop
    if (item->>'date')::date not between (b->>'start')::date and (b->>'end')::date then raise exception 'Decision PDF outside service window'; end if;
    select v.event_version_id into vid from air.events e
      join lateral(select v.* from air.event_versions v where v.event_id=e.event_id order by revision_no desc limit 1)v on true
      where e.case_key='KR:BOK:RATE_DECISION:'||(item->>'date') and v.type_code='MONETARY_POLICY.RATE_DECISION'
        and v.stage in ('announced','confirmed') and v.announced_date=(item->>'date')::date
        and exists(select 1 from air.event_facts f where f.event_version_id=v.event_version_id and f.metric_code='BOK_BASE_RATE' and f.value_role='actual' and f.value_number=(item->>'value')::numeric);
    if vid is null then raise exception 'Decision PDF has no matching verified event and actual fact'; end if;
    insert into air.source_documents(provider,source_kind,publisher,external_id,payload_hash,canonical_url,title,published_date,time_precision,source_timezone,observed_at,raw_ref)
      values('bok_policy_decision_pdf','official_release','한국은행',item->>'date',item->>'content_hash',item->>'canonical_url',
        '통화정책방향 ('||(item->>'date')||')',(item->>'date')::date,'date','Asia/Seoul',(item->>'observed_at')::timestamptz,item->>'raw_ref')
      on conflict(provider,external_id,payload_hash) do nothing;
    get diagnostics delta=row_count; written:=written+delta; seen:=seen+1;
    select document_id into did from air.source_documents where provider='bok_policy_decision_pdf' and external_id=item->>'date' and payload_hash=item->>'content_hash';
    insert into air.event_evidence(event_version_id,document_id,evidence_key,novelty,baseline_event_version_id,delta_summary,match_confidence,review_status,rule_version)
      values(vid,did,'official-decision-pdf','confirmation',vid,'Official PDF decision date, direction and rate matched ECOS and existing fact.',1,'accepted','ecos-official-rate-pdf-v1')
      on conflict(event_version_id,document_id,evidence_key) do nothing;
    insert into air.economic_observation_events(series_id,period_key,content_hash,event_version_id,release_stage,verification_basis)
      select o.series_id,o.period_key,o.content_hash,vid,'release','Original official decision PDF, date and actual rate verified, including holds.'
      from air.economic_observations_latest o where o.series_id='BOK_BASE_RATE' and o.period_end=(item->>'date')::date and o.value=(item->>'value')::numeric
      on conflict do nothing;
  end loop;
  insert into air.collection_runs(run_id,source_id,stream_key,mode,status,started_at,finished_at,items_seen,documents_written)
    values((b->>'run_id')::uuid,sid,'official-rate-pdfs','backfill','succeeded',(b->>'created_at')::timestamptz,now(),seen,written);
end $rate_documents$;
select count(*) as official_pdf_documents from air.source_documents where provider='bok_policy_decision_pdf';
commit;
""".replace('__BATCH__',sql_literal(canonical(batch)))
    (root/'rate-pdf-service.sql').write_text(sql,encoding='utf-8')
    print(f"Prepared {len(rows)} recent official PDF documents; {len(all_rows)} remain in the local archive.")


if __name__=='__main__':main()
