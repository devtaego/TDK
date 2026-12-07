-- Generated batch data is quoted as a SQL string, never executable SQL.
-- All service writes are atomic. Never INSERT/UPDATE events, versions or facts.
begin;
set local standard_conforming_strings = on;
do $air_ingest$
declare
    p jsonb := /*AIR_BATCH_JSON*/::jsonb;
    m jsonb; policy jsonb; d jsonb; a jsonb; err jsonb;
    sid uuid; rid uuid; did uuid; vid uuid; existing_vid uuid;
    event_day date; actual_rate numeric; previous_rate numeric; direction text;
    actual_count integer; previous_count integer; n integer; pos integer;
    written integer := 0; reused integer := 0; linked integer := 0;
    links_written integer := 0; reviews integer := 0; reviews_written integer := 0;
    why text; candidate text; basis text; run_status text; result jsonb;
    is_enabled boolean;
begin
    m := p->'manifest'; policy := p->'policy'; rid := (m->>'run_id')::uuid;
    if m->>'mode' not in ('live_rss','live_api') then raise exception 'Live RSS/API batches only'; end if;
    perform pg_advisory_xact_lock(hashtextextended('air:news:' || (policy->>'source_code'),0));
    -- Reapplying the same receipt is also idempotent, including run/error records.
    if exists(select 1 from air.collection_runs where run_id=rid) then
        perform set_config('air.news_result',jsonb_build_object('run_id',rid,'status','already_applied')::text,false);
        return;
    end if;
    insert into air.source_registry(source_code,source_kind,collection_method,endpoint_url,enabled,terms_url,usage_notes)
    values(policy->>'source_code',policy->>'source_kind',policy->>'collection_method',policy->>'endpoint_url',true,policy->>'terms_url',policy->>'usage_notes')
    on conflict(source_code) do nothing;
    select source_id,enabled into strict sid,is_enabled from air.source_registry where source_code=policy->>'source_code';
    insert into air.collection_runs(run_id,source_id,stream_key,mode,status,started_at)
    values(rid,sid,m->>'stream_key','backfill','running',(m->>'started_at')::timestamptz);
    begin
        if not is_enabled then raise exception 'SOURCE_DISABLED'; end if;
        if jsonb_array_length(p->'documents') <> jsonb_array_length(p->'analyses') then
            raise exception 'BATCH_CARDINALITY';
        end if;
        if jsonb_array_length(p->'documents') > 30 then raise exception 'BATCH_LIMIT'; end if;
        for pos in 0..jsonb_array_length(p->'documents')-1 loop
            d := p->'documents'->pos; a := p->'analyses'->pos;
            did := null; vid := null; existing_vid := null; why := null; basis := null;
            -- Reuse an existing unchanged official document even if its original
            -- payload hash included body data or had only date precision.
            select document_id into did from air.source_documents
            where provider=d->>'provider' and external_id=d->>'external_id'
              and (payload_hash=d->>'payload_hash' or
                   (title=d->>'title' and source_kind=d->>'source_kind' and
                    (policy->>'source_code')='bok_policy_rss'))
            order by observed_at desc limit 1;
            if did is null then
                insert into air.source_documents(provider,source_kind,publisher,external_id,payload_hash,
                    canonical_url,title,published_at,published_date,time_precision,source_timezone,observed_at,raw_ref)
                values(d->>'provider',d->>'source_kind',d->>'publisher',d->>'external_id',d->>'payload_hash',
                    d->>'canonical_url',d->>'title',(d->>'published_at')::timestamptz,
                    (d->>'published_date')::date,d->>'time_precision',coalesce(d->>'source_timezone',case when d->>'published_at' is not null then 'Asia/Seoul' end),
                    (d->>'observed_at')::timestamptz,d->>'raw_ref')
                returning document_id into did;
                written := written+1;
            else
                reused := reused+1;
            end if;
            candidate := 'KR:BOK:RATE_DECISION:' || coalesce(a->>'decision_date','unknown');
            if a->>'type_code' is distinct from 'MONETARY_POLICY.RATE_DECISION' then
                why := 'NOT_BOK_RATE_DECISION';
            elsif a->>'institution' is distinct from 'KR:BOK' then
                why := 'AMBIGUOUS_INSTITUTION';
            elsif a->>'report_phase' in ('pre_announcement_forecast','mixed') then
                why := 'FORECAST_OR_MIXED_REPORT';
            elsif d->>'published_date' is null then
                why := 'PUBLICATION_TIME_UNAVAILABLE';
            elsif a->>'decision_date' is null then
                why := 'AMBIGUOUS_DATE';
            else
                -- Resolve against CURRENT authoritative DB state, not the local snapshot.
                select v.event_version_id,
                       coalesce(v.announced_date,(v.announced_at at time zone 'Asia/Seoul')::date)
                into vid,event_day
                from air.events e
                cross join lateral (select * from air.event_versions x where x.event_id=e.event_id
                                    order by x.revision_no desc limit 1) v
                where e.case_key=candidate and e.merged_into_event_id is null
                  and v.type_code='MONETARY_POLICY.RATE_DECISION'
                  and v.stage in ('announced','confirmed','implemented');
                if vid is null or event_day is distinct from (a->>'decision_date')::date then
                    why := 'NO_UNIQUE_OFFICIAL_EVENT';
                else
                    select count(*) filter(where f.value_role='actual'),
                           count(*) filter(where f.value_role='previous'),
                           max(f.value_number) filter(where f.value_role='actual'),
                           max(f.value_number) filter(where f.value_role='previous')
                    into actual_count,previous_count,actual_rate,previous_rate
                    from air.event_facts f
                    join air.source_documents official on official.document_id=f.document_id
                    where f.event_version_id=vid and f.metric_code='BOK_BASE_RATE'
                      and official.source_kind='official_release'
                      and official.provider in ('bok_policy_release','bok_policy_calendar_reference');
                    if actual_count<>1 or previous_count<>1 or actual_rate is null or previous_rate is null then
                        why := 'MISSING_OFFICIAL_FACTS';
                    else
                        direction := case when actual_rate>previous_rate then 'hike'
                                          when actual_rate<previous_rate then 'cut' else 'hold' end;
                        -- Identity fallback is permitted ONLY for this BOK RSS and an
                        -- already accepted exact nttId/date/document match. Never infer
                        -- an external newspaper's decision from the official event.
                        select ee.event_version_id into existing_vid
                        from air.source_documents prior join air.event_evidence ee using(document_id)
                        where prior.provider='bok_policy_release' and prior.source_kind='official_release'
                          and prior.external_id=d->>'external_id'
                          and prior.canonical_url ~ ('[?&]nttId=' || (d->>'external_id') || '(&|$)')
                          and ee.event_version_id=vid and ee.review_status='accepted'
                          and policy->>'source_code'='bok_policy_rss'
                          and d->>'provider'='bok_policy_release'
                          and d->>'canonical_url'=('https://www.bok.or.kr/portal/bbs/P0000559/view.do?nttId=' || (d->>'external_id'))
                        limit 1;
                        if a->>'report_phase' not in ('decision_report','post_announcement_commentary') then
                            why := 'UNCERTAIN_REPORT_PHASE';
                        elsif a->>'direction_basis'='existing_official_evidence' and
                              (existing_vid is null or a->>'report_phase'<>'decision_report') then
                            why := 'OFFICIAL_IDENTITY_NOT_VERIFIED';
                        elsif a->>'direction' is null then
                            why := 'DIRECTION_NOT_IN_METADATA';
                        elsif a->>'direction' is distinct from direction then
                            why := 'OFFICIAL_DIRECTION_CONFLICT';
                        elsif a->>'rate_pct' is not null and (a->>'rate_pct')::numeric <> actual_rate then
                            why := 'OFFICIAL_RATE_CONFLICT';
                        elsif (d->>'published_date')::date < event_day or
                              (a->>'report_phase'='decision_report' and (d->>'published_date')::date<>event_day) then
                            why := 'PUBLICATION_DATE_CONFLICT';
                        else
                            basis := case when a->>'direction_basis'='existing_official_evidence'
                                     then 'accepted_official_document_identity' else 'date_direction_official_facts' end;
                        end if;
                    end if;
                end if;
            end if;
            if why is null then
                linked := linked+1;
                -- Reuse earlier accepted links irrespective of evidence_key/rule version.
                if not exists(select 1 from air.event_evidence where document_id=did
                              and event_version_id=vid and review_status='accepted') then
                    insert into air.event_evidence(event_version_id,document_id,evidence_key,novelty,
                        baseline_event_version_id,delta_summary,match_confidence,review_status,rule_version)
                    values(vid,did,'rate_decision',
                        case when a->>'report_phase'='post_announcement_commentary' then 'context' else 'confirmation' end,
                        vid,jsonb_build_object('phase',a->>'report_phase','decision_date',a->>'decision_date',
                            'direction',direction,'basis',basis,'official_values_unchanged',true,
                            'date_basis',a->>'date_basis','direction_basis',a->>'direction_basis',
                            'extraction_sentence_sha256',a->>'extraction_sentence_sha256')::text,
                        case when basis='accepted_official_document_identity' then 1 else .95 end,'accepted',m->>'rule_version')
                    on conflict(event_version_id,document_id,evidence_key) do nothing;
                    get diagnostics n=row_count; links_written := links_written+n;
                end if;
            elsif why<>'NOT_BOK_RATE_DECISION' then
                reviews := reviews+1;
                -- Closed reviews are not reopened by an identical replay.
                if not exists(select 1 from air.event_review_queue where document_id=did and candidate_key=candidate and reason_code=why) then
                    insert into air.event_review_queue(document_id,event_version_id,candidate_key,reason_code,review_note)
                    values(did,vid,candidate,why,jsonb_build_object('rule_version',m->>'rule_version',
                           'phase',a->>'report_phase','title_only',coalesce(a->>'direction_basis','title')<>'licensed_publisher_text',
                           'date_basis',a->>'date_basis','direction_basis',a->>'direction_basis',
                           'publication_time_basis',d->>'publication_time_basis','source_seen_at',d->>'source_seen_at')::text)
                    on conflict do nothing;
                    get diagnostics n=row_count; reviews_written := reviews_written+n;
                end if;
            end if;
            insert into air.processing_queue(document_id,run_id,stage,processor_version,status,attempt_count)
            values(did,rid,'classify_and_match',m->>'rule_version','succeeded',1)
            on conflict(document_id,stage,processor_version) do nothing;
        end loop;
        for err in select value from jsonb_array_elements(m->'errors') loop
            insert into air.processing_errors(run_id,error_code,error_message,retryable)
            values(rid,err->>'error_code',err->>'error_message',(err->>'retryable')::boolean);
        end loop;
        run_status := case when m->>'status'='failed' then 'failed'
                           when jsonb_array_length(m->'errors')>0 then 'partially_succeeded' else 'succeeded' end;
        update air.collection_runs set status=run_status,finished_at=clock_timestamp(),
            items_seen=coalesce((m->>'items_selected')::integer,0),documents_written=written where run_id=rid;
        if run_status='succeeded' then
            insert into air.collection_checkpoints(source_id,stream_key,mode,last_successful_run_id,cursor)
            values(sid,m->>'stream_key','backfill',rid,m->'cursor')
            on conflict(source_id,stream_key,mode) do update set
                last_successful_run_id=excluded.last_successful_run_id,
                cursor=excluded.cursor,updated_at=clock_timestamp();
        end if;
        result := jsonb_build_object('run_id',rid,'status',run_status,'items_selected',coalesce((m->>'items_selected')::integer,0),
                  'documents_written',written,'duplicate_documents',reused,'linked',linked,
                  'links_written',links_written,'review_pending',reviews,'reviews_written',reviews_written);
    exception when others then
        -- Inner subtransaction rolls all documents/links/reviews back; preserve run/error.
        update air.collection_runs set status='failed',finished_at=clock_timestamp(),
            items_seen=coalesce((m->>'items_selected')::integer,0),documents_written=0 where run_id=rid;
        insert into air.processing_errors(run_id,error_code,error_message,retryable)
        values(rid,'SERVICE_BATCH_SQL_' || SQLSTATE,'Atomic service batch rolled back. Check schema, permissions and source policy; sensitive exception text suppressed.',true);
        result := jsonb_build_object('run_id',rid,'status','failed','sqlstate',SQLSTATE);
    end;
    perform set_config('air.news_result',result::text,false);
end
$air_ingest$;
commit;
select current_setting('air.news_result')::jsonb as result;
