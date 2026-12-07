begin;
alter table air.economic_release_times
  drop constraint economic_release_times_time_precision_check,
  drop constraint economic_release_times_time_kind_check,
  drop constraint economic_release_times_check;
alter table air.economic_release_times
  add constraint economic_release_times_time_precision_check check(time_precision in ('date','minute','second')),
  add constraint economic_release_times_time_kind_check check(time_kind in ('date_only','official_embargo','official_release','distribution_immediate','yonhap_first_bulletin_proxy')),
  add constraint economic_release_times_check check(
    (release_at is null and time_precision='date' and time_kind='date_only')
    or (release_at is not null and time_precision in ('minute','second') and time_kind<>'date_only' and jsonb_array_length(evidence)>0)),
  add constraint economic_release_times_yonhap_proxy_check check(
    (time_kind='yonhap_first_bulletin_proxy' and family='RATE' and time_precision='second'
      and verification_status='verified_yonhap_publication_proxy')
    or (time_kind<>'yonhap_first_bulletin_proxy' and time_precision<>'second'));
comment on table air.economic_release_times is 'Official document header times; RATE uses explicitly marked Yonhap first-bulletin publication metadata as a historical announcement proxy. No first-market-arrival claim. RSS metadata stays separate.';
create or replace function air.sync_priority_release_times(batch jsonb) returns jsonb
language plpgsql security invoker set search_path=pg_catalog,air as $$
declare
  lo date := (batch->>'start')::date;
  hi date := (batch->>'end')::date;
  rid uuid := (batch->>'run_id')::uuid;
  fingerprint text := md5(batch::text);
  prior air.ecos_service_batches%rowtype;
  item jsonb; linked uuid; stamp timestamptz; day date; old_hash text; source uuid;
  inserted integer:=0; revised integer:=0; duplicates integer:=0; pruned integer:=0;
  receipt jsonb;
begin
  perform pg_advisory_xact_lock(hashtextextended('air.priority_release_times',0));
  if lo is null or hi is null or rid is null or lo<>(hi-interval '1 year')::date+1
    or hi>(now() at time zone 'Asia/Seoul')::date
    or batch->>'rule_version' is distinct from 'priority-release-times-v2'
    or jsonb_typeof(batch->'records') is distinct from 'array' then
    raise exception 'Invalid priority release time contract';
  end if;
  select * into prior from air.ecos_service_batches where run_id=rid;
  if found then
    if prior.batch_hash<>fingerprint then raise exception 'Priority time run payload changed'; end if;
    return prior.receipt||jsonb_build_object('already_applied',true);
  end if;
  for item in select value from jsonb_array_elements(batch->'records') loop
    stamp:=(item->>'release_at_utc')::timestamptz;
    day:=coalesce((stamp at time zone 'Asia/Seoul')::date,(item->>'board_date')::date);
    if day is null or day not between lo and hi
      or item->>'canonical_url'!~'^https://(www[.])?(bok[.]or[.]kr|mods[.]go[.]kr|customs[.]go[.]kr|motir[.]go[.]kr)/'
      or item->>'document_id'!~'^[0-9a-f]{64}$'
      or item->>'rule_version' is distinct from 'priority-release-times-v2'
      or jsonb_typeof(item->'evidence') is distinct from 'array' then
      raise exception 'Priority time record outside scope or service window';
    end if;
    if exists(select 1 from jsonb_array_elements(item->'evidence') e
      where e->>'method' not in ('official_pdf_header','official_html_header','official_hwp_header','official_hwpx_header','yonhap_original_publication_metadata')
        or e->>'method' is null or e->>'raw_sha256' is null or e->>'raw_sha256'!~'^[0-9a-f]{64}$') then
      raise exception 'Invalid primary timestamp evidence';
    end if;
    if item->>'time_kind'='yonhap_first_bulletin_proxy' then
      if item->>'family' is distinct from 'RATE'
        or item->>'time_precision' is distinct from 'second'
        or item->>'verification_status' is distinct from 'verified_yonhap_publication_proxy'
        or item->>'announcement_time_policy' is distinct from 'yonhap-rate-first-bulletin-v1'
        or item->>'first_public_posting_proven' is distinct from 'false'
        or jsonb_array_length(item->'evidence')<>1
        or item#>>'{evidence,0,method}' is distinct from 'yonhap_original_publication_metadata'
        or item#>>'{evidence,0,publisher}' is distinct from '연합뉴스'
        or coalesce(item#>>'{evidence,0,source_url}','')!~'^https://www[.]yna[.]co[.]kr/view/AKR[0-9]{17}$'
        or (item#>>'{evidence,0,publisher_date_published}')::timestamptz is distinct from stamp
        or (item#>>'{evidence,0,release_at_utc}')::timestamptz is distinct from stamp
        or day is distinct from (item->>'board_date')::date
        or item#>>'{evidence,0,policy}' is distinct from 'yonhap-rate-first-bulletin-v1'
        or coalesce(item#>>'{evidence,0,expected_direction}','') not in ('hike','cut','hold')
        or coalesce(item#>>'{evidence,0,expected_rate}','')!~'^[0-9]+([.][0-9]+)?$'
        or coalesce(item#>>'{evidence,0,headline}','')!~'^\[(1보|속보)\]'
      then raise exception 'Invalid Yonhap announcement proxy'; end if;
    elsif (item->>'family'='RATE' and stamp is not null)
      or exists(select 1 from jsonb_array_elements(item->'evidence') e
        where e->>'method'='yonhap_original_publication_metadata') then
      raise exception 'Invalid Yonhap announcement proxy';
    end if;
    linked:=null;
    select document_id into linked from air.source_documents
      where provider=item->>'provider' and external_id=item->>'external_id' and payload_hash=item->>'payload_hash';
    select record_hash into old_hash from air.economic_release_times
      where release_key=item->>'release_key' and local_document_id=item->>'document_id';
    if old_hash is null then inserted:=inserted+1;
    elsif old_hash=item->>'record_hash' then duplicates:=duplicates+1;
    else revised:=revised+1; end if;
    insert into air.economic_release_times values(
      item->>'release_key',item->>'document_id',linked,item->>'family',item->>'period_key',item->>'release_stage',
      (item->>'board_date')::date,day,stamp,item->>'time_precision',item->>'time_kind',item->>'verification_status',
      (item->>'eligible_for_primary_release_window')::boolean,item->'metadata_reference',item->'evidence',item,
      item->>'record_hash',now())
    on conflict(release_key,local_document_id) do update set
      source_document_id=excluded.source_document_id,effective_date=excluded.effective_date,release_at=excluded.release_at,
      time_precision=excluded.time_precision,time_kind=excluded.time_kind,verification_status=excluded.verification_status,
      eligible_primary=excluded.eligible_primary,metadata_reference=excluded.metadata_reference,
      evidence=excluded.evidence,provenance=excluded.provenance,record_hash=excluded.record_hash,updated_at=now()
    where economic_release_times.record_hash<>excluded.record_hash;
  end loop;
  delete from air.economic_release_times where effective_date<lo;
  get diagnostics pruned=row_count;
  insert into air.source_registry(source_code,source_kind,collection_method,endpoint_url,enabled,usage_notes)
    values('kr_priority_release_times','official_release','http_file','https://www.bok.or.kr/',true,
      'Official release-time headers; 5-year local evidence, one-year service. Board dates and RSS metadata remain separate.')
    on conflict(source_code) do nothing;
  select source_id into source from air.source_registry where source_code='kr_priority_release_times';
  insert into air.collection_runs(run_id,source_id,stream_key,mode,status,started_at,finished_at,items_seen,documents_written)
    values(rid,source,'priority-release-times','backfill','succeeded',(batch->>'started_at')::timestamptz,
      now(),jsonb_array_length(batch->'records'),0);
  receipt:=jsonb_build_object('run_id',rid,'records',jsonb_array_length(batch->'records'),
    'inserted',inserted,'revised',revised,'duplicates',duplicates,'pruned',pruned,
    'service_start',lo,'service_end',hi,'already_applied',false);
  insert into air.ecos_service_batches values(rid,fingerprint,receipt,now());
  return receipt;
end $$;
revoke all on function air.sync_priority_release_times(jsonb) from public,anon,authenticated;
grant execute on function air.sync_priority_release_times(jsonb) to service_role;
commit;
