-- 27_disclosure_schedule.sql
-- 운영 적용: 2026-12-09 (Supabase 마이그레이션 ledger 에는 'disclosure_schedule_sync' 로 기록됨).
-- 적용 직후 공시 예정일 452건이 들어갔다 (유상증자 229 · 주주총회 179 · 기업설명회 44,
-- 2026-12-08 ~ 2027-07-21, 종목 연결 429건).
--
-- 공시 본문 속 예정일(미래)을 air.events 에 넣는다.
--
-- 무엇
--   KIND 공시 본문에서 회사가 적어 둔 **앞으로의 날짜**만 옮긴다 (유상증자 납입일·신주 상장
--   예정일·신주권 교부 예정일, 기업설명회 행사일, 주주총회 날짜). 과거 날짜는 받지 않는다.
--
-- 왜 이 모양인가 (앱 백엔드 계약, origin/backend app/clients/supabase.py 2026-12-08 확인)
--   백엔드는 /event_versions 에서 event_id·revision_no·title·scheduled_date·stage 만 읽고,
--   event_id 별 **가장 큰 revision_no 한 줄**만 본 뒤 그게 stage='scheduled' 가 아니면 버린다.
--   그래서
--     - scheduled_at 이 아니라 **scheduled_date** 를 채워야 백엔드가 본다
--     - 날짜가 바뀌면 **옛 날짜에 withdrawn, 새 날짜에 scheduled** 두 리비전을 쓴다.
--       백엔드가 scheduled_date 를 [오늘, 오늘+N] 으로 먼저 걸러서 최신 리비전을 고르기 때문에,
--       새 날짜만 올리면 창 안에 남은 옛 리비전이 계속 읽힌다
--     - title 을 그대로 음성으로 읽는다 → 공시 원제목이 아니라 말이 되는 한국어로 넣는다
--       (백엔드는 제목 끝의 ' (YYYY-MM-DD)' 만 떼낸다)
--
-- 키
--   events.case_key = 'KR:KIND:<정정 사슬 첫 docNo>:<필드>'
--   사슬 첫 docNo 는 정정이 나도 안 바뀌므로, 정정 공시는 같은 사건의 새 리비전이 된다.

begin;

-- 기업설명회(IR) 유형이 없어서 추가한다. 유상증자·주주총회는 이미 있다
--   유상증자결정   → CAPITAL.EQUITY_ISSUE
--   주주총회소집결의 → GOVERNANCE.MEETING_VOTE

insert into air.event_types(type_code, family_code, label_ko)
values ('EARNINGS.IR_EVENT', 'EARNINGS', '기업설명회 개최')
on conflict (type_code) do nothing;

create or replace function air.sync_disclosure_schedule(batch jsonb)
returns jsonb
language plpgsql
security definer
set search_path = air, public
as $$
declare
    item record;
    prior air.event_versions%rowtype;
    target uuid;
    next_revision integer;
    new_version uuid;
    instrument uuid;
    created integer := 0;
    revised integer := 0;
    rescheduled integer := 0;
    unchanged integer := 0;
    protected integer := 0;
    past integer := 0;
    linked integer := 0;
begin
    if jsonb_typeof(batch) is distinct from 'array' then
        raise exception 'Expected a disclosure schedule array';
    end if;
    if jsonb_array_length(batch) > 1000 then
        raise exception 'Expected at most 1000 schedule rows';
    end if;

    perform pg_advisory_xact_lock(hashtextextended('air.sync_disclosure_schedule', 0));

    for item in
        select * from jsonb_to_recordset(batch) as r(
            schedule_key text, type_code text, title text, scheduled_date date,
            symbol text, source_url text)
    loop
        -- 들어오는 값을 믿지 않는다. 하나라도 어긋나면 이 배치 전체를 되돌린다
        if item.schedule_key is null
           or item.schedule_key !~ '^KR:KIND:[0-9]{14}:(payment_date|listing_date|share_delivery_date|event_date|meeting_date)$'
           or item.title is null or btrim(item.title) = '' or length(item.title) > 200
           or item.scheduled_date is null
           or item.source_url is null
           or item.source_url !~ '^https://kind[.]krx[.]co[.]kr/'
           or item.type_code is null
           or item.type_code not in ('CAPITAL.EQUITY_ISSUE', 'GOVERNANCE.MEETING_VOTE', 'EARNINGS.IR_EVENT')
           or (item.symbol is not null and item.symbol !~ '^[0-9A-Z]{6}$')
        then
            raise exception 'Invalid disclosure schedule record: %', item.schedule_key;
        end if;

        -- 예정일 적재다. 지난 날짜는 넣지 않는다 (지나간 일정은 prune 이 치운다)
        if item.scheduled_date < current_date then
            past := past + 1;
            continue;
        end if;

        select e.event_id into target from air.events e
        where e.case_key = item.schedule_key and e.merged_into_event_id is null for update;

        if target is not null then
            select * into prior from air.event_versions
            where event_id = target order by revision_no desc limit 1;

            if found then
                -- 사람이 손을 댔거나 이미 발표된 사건은 건드리지 않는다
                if prior.stage not in ('scheduled', 'withdrawn') then
                    protected := protected + 1;
                    continue;
                end if;
                if prior.type_code <> item.type_code then
                    raise exception 'Schedule type differs for %', item.schedule_key;
                end if;
                if prior.stage = 'scheduled'
                   and prior.scheduled_date is not distinct from item.scheduled_date
                   and prior.title is not distinct from item.title then
                    unchanged := unchanged + 1;
                    continue;
                end if;

                -- 날짜가 바뀌었으면 옛 날짜를 먼저 withdrawn 으로 덮는다.
                -- 백엔드가 기간으로 먼저 거르기 때문에, 이 줄이 없으면 옛 날짜가 계속 읽힌다
                if prior.stage = 'scheduled'
                   and prior.scheduled_date is distinct from item.scheduled_date then
                    insert into air.event_versions(event_id, revision_no, type_code, stage, scope_kind,
                        title, scheduled_date, schedule_source_url, time_precision, known_from,
                        material_fingerprint, rule_version)
                    values (target, prior.revision_no + 1, item.type_code, 'withdrawn', 'issuer',
                        prior.title, prior.scheduled_date, item.source_url, 'unknown', clock_timestamp(),
                        encode(sha256(convert_to(jsonb_build_array(item.type_code, prior.title,
                            prior.scheduled_date, 'withdrawn')::text, 'UTF8')), 'hex'),
                        'disclosure-dates-v1');
                    next_revision := prior.revision_no + 2;
                    rescheduled := rescheduled + 1;
                else
                    next_revision := prior.revision_no + 1;
                    revised := revised + 1;
                end if;
            else
                next_revision := 1;
                revised := revised + 1;
            end if;
        else
            insert into air.events(case_key) values (item.schedule_key) returning event_id into target;
            next_revision := 1;
            created := created + 1;
        end if;

        insert into air.event_versions(event_id, revision_no, type_code, stage, scope_kind, title,
            scheduled_date, schedule_source_url, time_precision, known_from,
            material_fingerprint, rule_version)
        values (target, next_revision, item.type_code, 'scheduled', 'issuer', item.title,
            item.scheduled_date, item.source_url, 'unknown', clock_timestamp(),
            encode(sha256(convert_to(jsonb_build_array(item.type_code, item.title,
                item.scheduled_date)::text, 'UTF8')), 'hex'),
            'disclosure-dates-v1')
        returning event_version_id into new_version;

        -- 종목 연결. KIND 회사코드 + '0' = 종목코드 (2026-12-08 280종목 전수 확인, 외국기업만 예외).
        -- 코넥스·상장폐지·외국기업은 air.instruments 에 없어 연결을 건너뛴다 (일정 자체는 남는다)
        if item.symbol is not null then
            select i.instrument_id into instrument from air.instruments i
            where i.symbol = item.symbol and i.active_to is null limit 1;
            if instrument is not null then
                insert into air.event_targets(event_version_id, instrument_id, target_role,
                    mapping_basis, review_status, rationale)
                values (new_version, instrument, 'subject', 'explicit_scope', 'accepted',
                    'KIND 공시 제출 회사');
                linked := linked + 1;
            end if;
        end if;
    end loop;

    return jsonb_build_object('created', created, 'revised', revised, 'rescheduled', rescheduled,
        'unchanged', unchanged, 'protected', protected, 'past_skipped', past, 'linked', linked);
end
$$;

revoke all on function air.sync_disclosure_schedule(jsonb) from public;
grant execute on function air.sync_disclosure_schedule(jsonb) to service_role;

-- 지나간 예정일 치우기. 날짜가 지난 KIND 일정은 브리핑에 쓰이지 않는다.
-- 사건을 통째로 지우지 않고, **다른 표가 참조하지 않는 것만** 지운다 (반응 측정이 붙은 건 남긴다)
create or replace function air.prune_disclosure_schedule(p_days integer default 30)
returns jsonb
language plpgsql
security definer
set search_path = air, public
as $$
declare
    cutoff date := current_date - greatest(p_days, 1);
    gone_targets integer;
    gone_versions integer;
    gone_events integer;
begin
    create temp table _old_ev on commit drop as
    with mine as (
        select v.event_id, max(v.scheduled_date) as last_date
          from air.event_versions v
          join air.events e on e.event_id = v.event_id
         where e.case_key like 'KR:KIND:%'
           and v.rule_version = 'disclosure-dates-v1'
         group by v.event_id
    )
    select m.event_id from mine m
     where m.last_date is not null and m.last_date < cutoff
       -- 측정·근거·영향이 붙은 사건은 분석 자산이라 남긴다
       and not exists (select 1 from air.event_versions v2
                        join air.event_facts f on f.event_version_id = v2.event_version_id
                       where v2.event_id = m.event_id)
       and not exists (select 1 from air.event_versions v3
                        join air.event_evidence g on g.event_version_id = v3.event_version_id
                       where v3.event_id = m.event_id)
       and not exists (select 1 from air.event_versions v4
                        join air.event_instrument_impacts x on x.event_version_id = v4.event_version_id
                       where v4.event_id = m.event_id);

    delete from air.event_targets t using air.event_versions v
     where v.event_version_id = t.event_version_id
       and v.event_id in (select event_id from _old_ev);
    get diagnostics gone_targets = row_count;

    delete from air.event_versions v where v.event_id in (select event_id from _old_ev);
    get diagnostics gone_versions = row_count;

    delete from air.events e where e.event_id in (select event_id from _old_ev);
    get diagnostics gone_events = row_count;

    return jsonb_build_object('cutoff', cutoff, 'events', gone_events,
        'versions', gone_versions, 'targets', gone_targets);
end
$$;

revoke all on function air.prune_disclosure_schedule(integer) from public;
grant execute on function air.prune_disclosure_schedule(integer) to service_role;

-- pg_cron 의 cron.timezone 은 GMT 다 (2026-12-08 확인). 그래서 KST 시각에서 9를 뺀다.
-- 매일 18:40 KST = 09:40 UTC
select cron.unschedule('air-disclosure-schedule-prune')
 where exists (select 1 from cron.job where jobname = 'air-disclosure-schedule-prune');
select cron.schedule('air-disclosure-schedule-prune', '40 9 * * *',
    $cron$select air.prune_disclosure_schedule(30)$cron$);

-- 마이그레이션 26 바로잡기: '30 18 * * *' 는 18:30 KST 를 노린 것이었지만 cron.timezone 이
-- GMT 라서 03:30 KST 에 돌고 있었다. 18:30 KST = 09:30 UTC 로 고친다
select cron.unschedule('air-briefing-prune')
 where exists (select 1 from cron.job where jobname = 'air-briefing-prune');
select cron.schedule('air-briefing-prune', '30 9 * * *',
    $cron$select air.prune_briefing_data()$cron$);

commit;
