-- 25: 일정 동기화가 고용동향(LABOR)·산업활동동향(INDUSTRY)·연간 국민계정(NATIONAL_ACCOUNTS)을 받게 한다 (2026-12-08).
-- data_analysis db/migrations/04_schedule_cpi.sql 의 air.sync_bok_schedule 를 그대로 두고 허용 키·유형만 늘렸다.
--   KR:MODS:LABOR:<YYYY-MM>:release      MACRO_RELEASE.LABOR             (국가데이터처 보도계획)
--   KR:MODS:INDUSTRY:<YYYY-MM>:release   MACRO_RELEASE.PRODUCTION_TRADE  (국가데이터처 보도계획)
--   KR:BOK:NATIONAL_ACCOUNTS:<YYYY>:<단계> MACRO_RELEASE.GROWTH          (한국은행 공표일정)
-- 같이 고칠 것: schedule_family.py (INDICATOR_TO_FAMILY), instrument_impact.sql (ind CTE). 셋이 어긋나면 수집기가 멈춘다.
-- 사건 유형(event_types)은 이미 있다: MACRO_RELEASE.LABOR, MACRO_RELEASE.PRODUCTION_TRADE (운영 조회 12-08)
CREATE OR REPLACE FUNCTION air.sync_bok_schedule(batch jsonb)
 RETURNS jsonb
 LANGUAGE plpgsql
 SET search_path TO 'pg_catalog'
AS $function$
declare
    item record;
    prior air.event_versions%rowtype;
    target uuid;
    next_revision integer;
    original_case text;
    calendar_case text;
    created integer := 0;
    revised integer := 0;
    unchanged integer := 0;
    protected integer := 0;
begin
    if jsonb_typeof(batch) is distinct from 'array' then
        raise exception 'Expected a BOK schedule array';
    end if;
    if jsonb_array_length(batch) > 100 then
        raise exception 'Expected at most 100 schedule rows';
    end if;

    perform pg_advisory_xact_lock(hashtextextended('air.sync_bok_schedule', 0));
    for item in
        select * from jsonb_to_recordset(batch) as r(
            schedule_key text, type_code text, title text, release_date date,
            release_at timestamptz, source_url text)
    loop
        if item.schedule_key is null or item.title is null or btrim(item.title) = ''
           or item.release_date is null or item.source_url is null
           or (item.schedule_key ~ '^KR:MODS:'
               and (item.schedule_key !~ '^KR:MODS:(CPI|LABOR|INDUSTRY):[0-9]{4}-(0[1-9]|1[0-2]):release$'
                   or (item.schedule_key ~ '^KR:MODS:CPI:' and item.type_code is distinct from 'MACRO_RELEASE.INFLATION')
                   or (item.schedule_key ~ '^KR:MODS:LABOR:' and item.type_code is distinct from 'MACRO_RELEASE.LABOR')
                   or (item.schedule_key ~ '^KR:MODS:INDUSTRY:' and item.type_code is distinct from 'MACRO_RELEASE.PRODUCTION_TRADE')
                   or item.source_url !~ '^https://(www[.])?mods[.]go[.]kr/newsPln[.]es([?]|$)'))
           or (item.schedule_key !~ '^KR:MODS:'
               and item.source_url !~ '^https://www[.]bok[.]or[.]kr/')
           or item.type_code is null or item.type_code not in
                ('MONETARY_POLICY.RATE_DECISION', 'MACRO_RELEASE.INFLATION', 'MACRO_RELEASE.GROWTH',
                 'MACRO_RELEASE.BALANCE_OF_PAYMENTS', 'MACRO_RELEASE.MONEY_SUPPLY',
                 'MACRO_RELEASE.LABOR', 'MACRO_RELEASE.PRODUCTION_TRADE')
           or (item.type_code = 'MONETARY_POLICY.RATE_DECISION'
               and item.schedule_key !~ '^KR:BOK:RATE_MEETING:[0-9]{4}:0[1-8]$')
           or (item.type_code = 'MACRO_RELEASE.INFLATION'
               and item.schedule_key !~ '^KR:BOK:PPI:[0-9]{4}-(0[1-9]|1[0-2]):(preliminary|final|release)$'
               and item.schedule_key !~ '^KR:MODS:CPI:[0-9]{4}-(0[1-9]|1[0-2]):release$')
           or (item.type_code = 'MACRO_RELEASE.GROWTH'
               and item.schedule_key !~ '^KR:BOK:(GDP|GNI):[0-9]{4}Q[1-4]:(advance|preliminary|final|release)$'
               and item.schedule_key !~ '^KR:BOK:NATIONAL_ACCOUNTS:[0-9]{4}:(preliminary|final|release)$')
           or (item.type_code = 'MACRO_RELEASE.BALANCE_OF_PAYMENTS'
               and item.schedule_key !~ '^KR:BOK:BOP:[0-9]{4}-(0[1-9]|1[0-2]):(preliminary|final|release)$')
           or (item.type_code = 'MACRO_RELEASE.MONEY_SUPPLY'
               and item.schedule_key !~ '^KR:BOK:M2:[0-9]{4}-(0[1-9]|1[0-2]):(preliminary|final|release)$')
           or (item.type_code = 'MACRO_RELEASE.LABOR'
               and item.schedule_key !~ '^KR:MODS:LABOR:[0-9]{4}-(0[1-9]|1[0-2]):release$')
           or (item.type_code = 'MACRO_RELEASE.PRODUCTION_TRADE'
               and item.schedule_key !~ '^KR:MODS:INDUSTRY:[0-9]{4}-(0[1-9]|1[0-2]):release$')
           or (item.release_at is not null
               and (item.release_at at time zone 'Asia/Seoul')::date <> item.release_date)
        then
            raise exception 'Invalid BOK schedule record';
        end if;

        calendar_case := case when item.type_code = 'MONETARY_POLICY.RATE_DECISION'
             then 'KR:BOK:RATE_DECISION:' || item.release_date::text else item.schedule_key end;
        select e.event_id, e.case_key into target, original_case from air.events e
        where e.bok_schedule_key = item.schedule_key and e.merged_into_event_id is null for update;
        if target is null then
            select e.event_id, e.case_key into target, original_case from air.events e
            where e.case_key = calendar_case and e.merged_into_event_id is null for update;
        end if;

        if target is not null then
            select * into prior from air.event_versions
            where event_id = target order by revision_no desc limit 1;
            if found then
                if prior.stage <> 'scheduled' then
                    protected := protected + 1;
                    continue;
                end if;
                if prior.type_code <> item.type_code then
                    raise exception 'Schedule type differs for %', item.schedule_key;
                end if;
                if prior.scheduled_date is not distinct from item.release_date
                   and prior.scheduled_at is not distinct from item.release_at
                   and prior.title is not distinct from item.title then
                    unchanged := unchanged + 1;
                    continue;
                end if;
                next_revision := prior.revision_no + 1;
            else
                next_revision := 1;
            end if;
            update air.events set bok_schedule_key = item.schedule_key,
                case_key = case when item.type_code = 'MONETARY_POLICY.RATE_DECISION'
                    then calendar_case else original_case end
              where event_id = target and (bok_schedule_key is null or bok_schedule_key = item.schedule_key);
            if not found then
                raise exception 'Event is bound to a different BOK schedule key';
            end if;
            revised := revised + 1;
        else
            insert into air.events(case_key,bok_schedule_key)
            values(calendar_case,item.schedule_key) returning event_id into target;
            next_revision := 1;
            created := created + 1;
        end if;
        insert into air.event_versions(event_id,revision_no,type_code,stage,scope_kind,title,
            scheduled_date,scheduled_at,schedule_source_url,time_precision,known_from,
            material_fingerprint,rule_version)
        values(target,next_revision,item.type_code,'scheduled','market',item.title,item.release_date,
            item.release_at,item.source_url,'unknown',clock_timestamp(),
            encode(sha256(convert_to(jsonb_build_array(item.type_code,item.title,item.release_date,item.release_at)::text,'UTF8')),'hex'),
            'bok-schedule-v1');
    end loop;
    return jsonb_build_object('created',created,'revised',revised,'unchanged',unchanged,'protected',protected);
end
$function$;
