-- Read only. Run before and after ingestion; compare the BOK fact digest.
-- Scope every document/evidence check to these providers, preserving other AIR work.
select jsonb_build_object(
  'bok',(
    select jsonb_build_object('events',count(distinct e.event_id),'facts',count(f.*),
      'digest',md5(string_agg(row_to_json(f)::text,'|' order by f.event_version_id,f.fact_key)))
    from air.events e join air.event_versions v using(event_id)
    join air.event_facts f using(event_version_id)
    where e.case_key like 'KR:BOK:RATE_DECISION:%'
  ),
  'providers',(
    select jsonb_agg(x) from (
      select provider,count(*) as documents,count(published_at) as with_publication_time
      from air.source_documents where provider in ('newscham','gdelt_doc') group by provider
    ) x
  ),
  'links',(
    select jsonb_agg(x) from (
      select d.provider,e.case_key,count(*) as evidence_count
      from air.source_documents d join air.event_evidence ee using(document_id)
      join air.event_versions v using(event_version_id) join air.events e using(event_id)
      where d.provider in ('newscham','gdelt_doc') and ee.review_status='accepted'
      group by d.provider,e.case_key
    ) x
  ),
  'reviews',(
    select jsonb_agg(x) from (
      select d.provider,q.reason_code,count(*) as reviews
      from air.source_documents d join air.event_review_queue q using(document_id)
      where d.provider in ('newscham','gdelt_doc') group by d.provider,q.reason_code
    ) x
  ),
  'duplicate_document_groups',(
    select count(*) from (
      select provider,external_id,payload_hash from air.source_documents
      where provider in ('newscham','gdelt_doc') group by 1,2,3 having count(*)>1
    ) x
  ),
  'duplicate_evidence_groups',(
    select count(*) from (
      select ee.event_version_id,ee.document_id from air.event_evidence ee
      join air.source_documents d using(document_id)
      where d.provider in ('newscham','gdelt_doc') and ee.review_status='accepted'
      group by 1,2 having count(*)>1
    ) x
  ),
  'duplicate_review_groups',(
    select count(*) from (
      select q.document_id,q.candidate_key,q.reason_code from air.event_review_queue q
      join air.source_documents d using(document_id)
      where d.provider in ('newscham','gdelt_doc') group by 1,2,3 having count(*)>1
    ) x
  ),
  'runs',(
    select jsonb_agg(x) from (
      select s.source_code,r.run_id,r.status,r.items_seen,r.documents_written,r.started_at,
        (select jsonb_agg(pe.error_code) from air.processing_errors pe where pe.run_id=r.run_id) as error_codes
      from air.collection_runs r join air.source_registry s using(source_id)
      where s.source_code in ('newscham_bok_rate_noncommercial','gdelt_doc_bok_rate')
      order by r.started_at
    ) x
  ),
  'checkpoints',(
    select jsonb_agg(x) from (
      select s.source_code,c.stream_key,c.last_successful_run_id,c.cursor
      from air.collection_checkpoints c join air.source_registry s using(source_id)
      where s.source_code in ('newscham_bok_rate_noncommercial','gdelt_doc_bok_rate')
    ) x
  )
) as verification;
