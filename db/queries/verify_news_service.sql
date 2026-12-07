-- Read-only operational checks. Filter by this source to avoid counting other AIR work.
select cr.run_id, cr.status, cr.items_seen, cr.documents_written, cr.started_at, cr.finished_at
from air.collection_runs cr join air.source_registry s using(source_id)
where s.source_code='bok_policy_rss' order by cr.started_at;

select q.reason_code,count(*) from air.event_review_queue q
join air.source_documents d using(document_id)
where d.provider='bok_policy_release' and q.status='pending' group by q.reason_code;

select d.external_id,d.title,e.case_key,ee.event_version_id,ee.evidence_key
from air.source_documents d join air.event_evidence ee using(document_id)
join air.event_versions v using(event_version_id) join air.events e using(event_id)
where d.provider='bok_policy_release' and ee.review_status='accepted';

select provider,external_id,payload_hash,count(*) from air.source_documents
where provider='bok_policy_release' group by provider,external_id,payload_hash having count(*)>1;
select event_version_id,document_id,count(*) from air.event_evidence
where review_status='accepted' group by event_version_id,document_id having count(*)>1;

select c.* from air.collection_checkpoints c join air.source_registry s using(source_id)
where s.source_code='bok_policy_rss';
select pe.error_code,pe.error_message,pe.occurred_at from air.processing_errors pe
join air.collection_runs cr using(run_id) join air.source_registry s using(source_id)
where s.source_code='bok_policy_rss';
