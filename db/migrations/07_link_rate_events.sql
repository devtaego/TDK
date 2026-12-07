-- Link matching current observations to already verified official events. No fact/event writes.
insert into air.economic_observation_events(series_id,period_key,content_hash,event_version_id,release_stage,verification_basis)
select o.series_id,o.period_key,o.content_hash,v.event_version_id,'release',
  'Existing official BOK decision date and matching actual rate. ECOS is a later snapshot, not evidence of the original publication time.'
from air.economic_observations_latest o
join air.events e on e.case_key='KR:BOK:RATE_DECISION:'||to_char(o.period_end,'YYYY-MM-DD')
join lateral(select v.* from air.event_versions v where v.event_id=e.event_id order by revision_no desc limit 1)v on true
join air.event_facts f on f.event_version_id=v.event_version_id and f.metric_code='BOK_BASE_RATE'
  and f.value_role='actual' and f.value_number=o.value
join air.source_documents d on d.document_id=f.document_id and d.provider='bok_policy_release'
where o.series_id='BOK_BASE_RATE' and v.type_code='MONETARY_POLICY.RATE_DECISION'
  and v.stage in ('announced','confirmed') and v.announced_date=o.period_end
on conflict do nothing;

select count(*) as linked_rate_decisions from air.economic_observation_events where series_id='BOK_BASE_RATE';
