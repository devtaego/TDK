begin;
create table air.economic_release_rounds(
  release_key text not null,
  document_id uuid not null references air.source_documents,
  family text not null,
  period_key text not null,
  cycle text not null check(cycle in ('M','Q','A','metadata')),
  release_stage text not null check(release_stage in ('advance','preliminary','final','release','benchmark_revision')),
  source_vintage text not null default 'published_document_current_copy',
  primary key(release_key,document_id)
);
create table air.economic_release_values(
  release_key text not null,
  document_id uuid not null,
  period_key text not null,
  metric_code text not null,
  value numeric(38,12) not null,
  unit text not null,
  comparison text not null,
  seasonal_adjustment text not null,
  rounding_tolerance numeric(38,12) not null check(rounding_tolerance>=0),
  extraction_basis text not null,
  comparison_status text not null,
  current_series_id text,
  current_value numeric(38,12),
  current_content_hash text,
  primary key(release_key,document_id,period_key,metric_code),
  foreign key(release_key,document_id) references air.economic_release_rounds
);
alter table air.economic_release_rounds enable row level security;
alter table air.economic_release_values enable row level security;
revoke all on air.economic_release_rounds,air.economic_release_values from public,anon,authenticated;
grant select,insert,update,delete on air.economic_release_rounds,air.economic_release_values to service_role;

create function air.sync_official_macro_releases(batch jsonb) returns jsonb
language plpgsql security invoker set search_path=pg_catalog,air as $$
declare
  lo date := (batch->>'start')::date; hi date := (batch->>'end')::date;
  rid uuid := (batch->>'run_id')::uuid; fingerprint text := md5(batch::text);
  prior air.ecos_service_batches%rowtype; source uuid; did uuid;
  item jsonb; round_item jsonb; value_item jsonb;
  docs integer:=0; rounds integer:=0; facts integer:=0; reviews integer:=0; delta integer;
  receipt jsonb;
begin
  perform pg_advisory_xact_lock(hashtextextended('air.official_macro_releases',0));
  if lo is null or hi is null or rid is null or lo<>(hi-interval '1 year')::date+1
    or hi>(now() at time zone 'Asia/Seoul')::date
    or batch->>'rule_version' is distinct from 'official-macro-values-v1'
    or jsonb_typeof(batch->'documents') is distinct from 'array' then
    raise exception 'Invalid official macro service contract';
  end if;
  select * into prior from air.ecos_service_batches where run_id=rid;
  if found then
    if prior.batch_hash<>fingerprint then raise exception 'Official macro run payload changed'; end if;
    return prior.receipt||jsonb_build_object('already_applied',true);
  end if;
  insert into air.source_registry(source_code,source_kind,collection_method,endpoint_url,enabled,usage_notes)
    values('kr_macro_official_releases','official_release','http_file','https://www.bok.or.kr/',true,
      'Original BOK/MODS/REB/Customs release documents. Five-year DuckDB archive; one-year service by publication date. No ECOS value substituted for a release vintage.')
    on conflict(source_code) do nothing;
  select source_id into source from air.source_registry where source_code='kr_macro_official_releases';
  for item in select value from jsonb_array_elements(batch->'documents') loop
    if (item->>'published_date')::date not between lo and hi
      or item->>'canonical_url'!~'^https://(www[.])?(bok[.]or[.]kr|mods[.]go[.]kr|reb[.]or[.]kr|customs[.]go[.]kr)/'
      or item->>'family' not in ('GDP','GNI','NATIONAL_ACCOUNTS','PPI','BOP','CPI','LABOR','INDUSTRY','HOUSING','TRADE')
      or item->>'payload_hash'!~'^[0-9a-f]{64}$' then
      raise exception 'Invalid official macro document or publication window';
    end if;
    insert into air.source_documents(provider,source_kind,publisher,external_id,payload_hash,canonical_url,title,
      published_at,published_date,time_precision,source_timezone,observed_at,raw_ref)
      values(item->>'provider','official_release',item->>'publisher',item->>'external_id',item->>'payload_hash',
        item->>'canonical_url',item->>'title',(item->>'published_at')::timestamptz,(item->>'published_date')::date,
        item->>'time_precision','Asia/Seoul',(item->>'observed_at')::timestamptz,item->>'raw_ref')
      on conflict(provider,external_id,payload_hash) do nothing;
    get diagnostics delta=row_count; docs:=docs+delta;
    select document_id into did from air.source_documents where provider=item->>'provider'
      and external_id=item->>'external_id' and payload_hash=item->>'payload_hash';
    for round_item in select value from jsonb_array_elements(item->'rounds') loop
      insert into air.economic_release_rounds(release_key,document_id,family,period_key,cycle,release_stage)
        values(round_item->>'release_key',did,item->>'family',round_item->>'period_key',round_item->>'cycle',round_item->>'release_stage')
        on conflict do nothing;
      get diagnostics delta=row_count; rounds:=rounds+delta;
      if jsonb_array_length(round_item->'facts')=0 then
        insert into air.event_review_queue(document_id,candidate_key,reason_code,status,review_note)
          select did,round_item->>'release_key','OFFICIAL_VALUE_EXTRACTION_REQUIRED','pending',
            'Official release archived; numeric extraction needs a source-specific table parser.'
          where not exists(select 1 from air.event_review_queue q where q.document_id=did
            and q.candidate_key=round_item->>'release_key' and q.reason_code='OFFICIAL_VALUE_EXTRACTION_REQUIRED');
        get diagnostics delta=row_count; reviews:=reviews+delta;
      end if;
      for value_item in select value from jsonb_array_elements(round_item->'facts') loop
        if (value_item->>'value')::numeric::text in ('NaN','Infinity','-Infinity') then raise exception 'Invalid official numeric value'; end if;
        insert into air.economic_release_values values(round_item->>'release_key',did,value_item->>'period_key',
          value_item->>'metric_code',(value_item->>'value')::numeric,value_item->>'unit',value_item->>'comparison',
          value_item->>'seasonal_adjustment',(value_item->>'rounding_tolerance')::numeric,value_item->>'extraction_basis',
          value_item->>'comparison_status',value_item->>'current_series_id',(value_item->>'current_value')::numeric,value_item->>'current_content_hash')
          on conflict do nothing;
        get diagnostics delta=row_count; facts:=facts+delta;
      end loop;
    end loop;
  end loop;
  insert into air.collection_runs(run_id,source_id,stream_key,mode,status,started_at,finished_at,items_seen,documents_written)
    values(rid,source,'official-macro-releases','backfill','succeeded',(batch->>'started_at')::timestamptz,now(),jsonb_array_length(batch->'documents'),docs);
  receipt:=jsonb_build_object('run_id',rid,'new_documents',docs,'new_release_rounds',rounds,'new_values',facts,
    'new_reviews',reviews,'service_start',lo,'service_end',hi,'already_applied',false);
  insert into air.ecos_service_batches values(rid,fingerprint,receipt,now());
  return receipt;
end $$;
revoke all on function air.sync_official_macro_releases(jsonb) from public,anon,authenticated;
grant execute on function air.sync_official_macro_releases(jsonb) to service_role;
comment on table air.economic_release_values is 'Values explicitly extracted from original published documents. Source copies and subsequent ECOS snapshots remain separate vintages.';
commit;
