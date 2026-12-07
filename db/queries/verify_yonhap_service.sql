do $check$
declare item jsonb; bad jsonb; batch jsonb; scenario text; expected text;
begin
  select provenance into strict item from air.economic_release_times
    where family='RATE' and time_kind='yonhap_first_bulletin_proxy' order by board_date limit 1;
  foreach scenario in array array['five_year_window','outside_window','rss','modified_clock','wrong_publisher','wrong_family','unmarked_news','first_arrival_claim'] loop
    bad:=item;
    batch:=jsonb_build_object('start','2025-12-05','end','2026-12-04','run_id',gen_random_uuid(),
      'rule_version','priority-release-times-v2','started_at',now(),'records','[]'::jsonb);
    expected:='Invalid Yonhap announcement proxy';
    if scenario='five_year_window' then
      batch:=jsonb_set(batch,'{start}','"2021-12-05"');expected:='Invalid priority release time contract';
    elsif scenario='outside_window' then
      bad:=jsonb_set(bad,'{release_at_utc}','"2021-12-05T00:50:00+00:00"');
      expected:='Priority time record outside scope or service window';
    elsif scenario='rss' then
      bad:=jsonb_set(bad,'{evidence,0,method}','"official_rss_pubDate"');expected:='Invalid primary timestamp evidence';
    elsif scenario='modified_clock' then
      bad:=jsonb_set(bad,'{release_at_utc}',to_jsonb(((bad->>'release_at_utc')::timestamptz+interval '1 minute')::text));
    elsif scenario='wrong_publisher' then
      bad:=jsonb_set(bad,'{evidence,0,source_url}','"https://www.example.com/view/AKR20260115047600002"');
    elsif scenario='wrong_family' then
      bad:=jsonb_set(bad,'{family}','"CPI"');
    elsif scenario='unmarked_news' then
      bad:=jsonb_set(bad,'{time_kind}','"official_release"');
    elsif scenario='first_arrival_claim' then
      bad:=jsonb_set(bad,'{first_public_posting_proven}','true');
    end if;
    batch:=jsonb_set(batch,'{records}',jsonb_build_array(bad));
    begin
      perform air.sync_priority_release_times(batch);
      raise exception 'Invalid batch accepted: %',scenario;
    exception when raise_exception then
      if sqlerrm<>expected then raise; end if;
    end;
  end loop;
end $check$;
select jsonb_build_object(
 'records',(select count(*) from air.economic_release_times),
 'yonhap_proxy_records',(select count(*) from air.economic_release_times where time_kind='yonhap_first_bulletin_proxy'),
 'official_header_records',(select count(*) from air.economic_release_times where release_at is not null and family<>'RATE'),
 'date_only_records',(select count(*) from air.economic_release_times where release_at is null),
 'primary_release_records',(select count(*) from air.economic_release_times where eligible_primary),
 'outside_window',(select count(*) from air.economic_release_times where effective_date not between date '2025-12-05' and date '2026-12-04'),
 'rss_misused_as_primary',(select count(*) from air.economic_release_times where exists(select 1 from jsonb_array_elements(evidence) e where e->>'method' ilike '%rss%')),
 'private_rls',(select c.relrowsecurity and not has_table_privilege('anon',c.oid,'select') and not has_table_privilege('authenticated',c.oid,'select')
   from pg_class c join pg_namespace n on n.oid=c.relnamespace where n.nspname='air' and c.relname='economic_release_times'),
 'original_event_facts',(select count(*) from air.event_facts),
 'original_fact_hash',(select md5(string_agg(to_jsonb(t)::text,'' order by t.event_fact_id)) from air.event_facts t),
 'original_observations',(select count(*) from air.economic_observations),
 'original_release_values',(select count(*) from air.economic_release_values),
 'negative_contract_scenarios',8,'contract_rejection','passed') as verification;
