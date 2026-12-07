-- Dedicated observation storage: ECOS TIME never becomes a release timestamp.
begin;
create table air.economic_series (
  series_id text primary key,
  type_code text not null references air.event_types,
  definition jsonb not null,
  check (definition->>'series_id' = series_id)
);
create table air.economic_observations (
  series_id text not null references air.economic_series,
  period_key text not null,
  content_hash text not null check (content_hash ~ '^[0-9a-f]{64}$'),
  period_start date not null,
  period_end date not null,
  value numeric(38,12) not null,
  unit text not null,
  first_observed_at timestamptz not null,
  last_observed_at timestamptz not null,
  raw jsonb not null,
  primary key(series_id,period_key,content_hash),
  check (period_start <= period_end),
  check (first_observed_at <= last_observed_at)
);
create index economic_observations_period_end on air.economic_observations(period_end);
create table air.economic_observation_events (
  series_id text not null,
  period_key text not null,
  content_hash text not null,
  event_version_id uuid not null references air.event_versions,
  release_stage text not null check (release_stage in ('advance','preliminary','final','release')),
  verification_basis text not null,
  primary key(series_id,period_key,content_hash,event_version_id),
  foreign key(series_id,period_key,content_hash) references air.economic_observations on delete cascade
);
create table air.ecos_service_batches (
  run_id uuid primary key references air.collection_runs,
  batch_hash text not null,
  receipt jsonb not null,
  applied_at timestamptz not null default now()
);
alter table air.economic_series enable row level security;
alter table air.economic_observations enable row level security;
alter table air.economic_observation_events enable row level security;
alter table air.ecos_service_batches enable row level security;
revoke all on air.economic_series, air.economic_observations, air.economic_observation_events, air.ecos_service_batches from public, anon, authenticated;
grant select,insert,update,delete on air.economic_series, air.economic_observations, air.economic_observation_events, air.ecos_service_batches to service_role;
create view air.economic_observations_latest with (security_invoker=true) as
  select distinct on (series_id,period_key) * from air.economic_observations
  order by series_id,period_key,last_observed_at desc,first_observed_at desc,content_hash;
revoke all on air.economic_observations_latest from public,anon,authenticated;
grant select on air.economic_observations_latest to service_role;

create function air.sync_ecos_observations(batch jsonb) returns jsonb
language plpgsql security invoker set search_path = pg_catalog, air as $$
declare
  lo date := (batch->>'start')::date;
  hi date := (batch->>'end')::date;
  rid uuid := (batch->>'run_id')::uuid;
  source uuid;
  fingerprint text := md5(batch::text);
  previous air.ecos_service_batches%rowtype;
  result jsonb;
  item jsonb;
  item_count integer := jsonb_array_length(batch->'observations');
  added integer := 0;
  prior integer;
  n integer;
  pruned integer;
begin
  perform pg_advisory_xact_lock(hashtextextended('air.ecos_observations',0));
  if lo is null or hi is null or rid is null
     or lo <> (hi - interval '1 year')::date + 1 or hi > (now() at time zone 'Asia/Seoul')::date
     or batch->>'rule_version' is distinct from 'ecos-observations-v1'
     or batch->>'status' is null or batch->>'status' not in ('succeeded','partially_succeeded')
     or jsonb_typeof(batch->'series') is distinct from 'array'
     or jsonb_typeof(batch->'observations') is distinct from 'array'
     or jsonb_typeof(batch->'errors') is distinct from 'array'
     or item_count = 0 then
    raise exception 'Invalid ECOS service window or run contract';
  end if;
  select * into previous from air.ecos_service_batches where run_id=rid;
  if found then
    if previous.batch_hash <> fingerprint then raise exception 'ECOS run payload changed'; end if;
    return previous.receipt || jsonb_build_object('already_applied',true);
  end if;
  if exists(select 1 from jsonb_array_elements(batch->'observations') x
      where (x->>'period_end')::date not between lo and hi
        or (x->>'period_start')::date > (x->>'period_end')::date
        or (x->>'value')::numeric::text in ('NaN','Infinity','-Infinity')
        or not exists(select 1 from jsonb_array_elements(batch->'series') s where s->>'series_id'=x->>'series_id')) then
    raise exception 'ECOS observation outside service window or series';
  end if;
  if exists(select 1 from jsonb_array_elements(batch->'observations') x group by x->>'series_id',x->>'period_key' having count(*)>1) then
    raise exception 'Duplicate ECOS period in batch';
  end if;
  for item in select value from jsonb_array_elements(batch->'series') loop
    if exists(select 1 from air.economic_series where series_id=item->>'series_id' and definition<>item) then
      raise exception 'ECOS series definition conflict';
    end if;
    insert into air.economic_series values(item->>'series_id',item->>'type_code',item) on conflict do nothing;
  end loop;
  select count(*) into prior from jsonb_array_elements(batch->'observations') x
    where exists(select 1 from air.economic_observations o where o.series_id=x->>'series_id' and o.period_key=x->>'period_key' and o.content_hash=x->>'content_hash');
  insert into air.source_registry(source_code,source_kind,collection_method,endpoint_url,enabled,terms_url,usage_notes)
    values('bok_ecos_indicators','official_release','api','https://ecos.bok.or.kr/api/',true,'https://ecos.bok.or.kr/api/',
      'ECOS latest observation snapshots; 5 years DuckDB, 1 year service by period end. Release times and vintages require original release evidence.')
    on conflict(source_code) do nothing;
  select source_id into source from air.source_registry where source_code='bok_ecos_indicators';
  insert into air.collection_runs(run_id,source_id,stream_key,mode,status,started_at,finished_at,items_seen,documents_written)
    values(rid,source,'ecos-indicators','backfill',batch->>'status',(batch->>'started_at')::timestamptz,
      (batch->>'finished_at')::timestamptz,item_count,0);
  for item in select value from jsonb_array_elements(batch->'observations') loop
    if item->>'unit' <> (select definition->>'unit' from air.economic_series where series_id=item->>'series_id') then
      raise exception 'ECOS observation unit conflict';
    end if;
    insert into air.economic_observations values(
      item->>'series_id',item->>'period_key',item->>'content_hash',
      (item->>'period_start')::date,(item->>'period_end')::date,(item->>'value')::numeric,item->>'unit',
      (item->>'observed_at')::timestamptz,(item->>'observed_at')::timestamptz,item->'raw')
      on conflict(series_id,period_key,content_hash) do update
      set last_observed_at=greatest(air.economic_observations.last_observed_at,excluded.last_observed_at);
  end loop;
  for item in select value from jsonb_array_elements(batch->'errors') loop
    insert into air.processing_errors(run_id,error_code,error_message,retryable)
      values(rid,item->>'code',(item->>'series_id')||': '||(item->>'message'),true);
  end loop;
  -- Retention affects only this collector's successfully archived series.
  delete from air.economic_observations o where o.period_end<lo
    and exists(select 1 from jsonb_array_elements(batch->'series') s where s->>'series_id'=o.series_id);
  get diagnostics pruned = row_count;
  result := jsonb_build_object('run_id',rid,'observations',item_count,'inserted_versions',item_count-prior,
    'duplicate_versions',prior,'pruned_versions',pruned,'service_start',lo,'service_end',hi,'already_applied',false);
  insert into air.ecos_service_batches values(rid,fingerprint,result,now());
  return result;
end $$;
revoke all on function air.sync_ecos_observations(jsonb) from public,anon,authenticated;
grant execute on function air.sync_ecos_observations(jsonb) to service_role;
comment on table air.economic_observations is 'Latest ECOS snapshots and observed revisions. period_end is not a publication date; no release stage or first-release vintage is inferred.';
commit;
