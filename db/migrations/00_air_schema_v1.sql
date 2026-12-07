begin;

create schema air;
revoke all on schema air from public, anon, authenticated;
grant usage on schema air to authenticated, service_role;

create table air.event_types (
    type_code text primary key,
    family_code text not null,
    label_ko text not null,
    check (split_part(type_code, '.', 1) = family_code)
);

create table air.entities (
    entity_id uuid primary key default gen_random_uuid(),
    entity_kind text not null check (entity_kind in ('issuer','sector','market','factor')),
    namespace text not null,
    canonical_code text not null,
    name text not null,
    unique (entity_kind, namespace, canonical_code),
    unique (entity_id, entity_kind)
);

create table air.instruments (
    instrument_id uuid primary key default gen_random_uuid(),
    issuer_entity_id uuid,
    issuer_kind text generated always as ('issuer') stored,
    symbol text not null,
    listing_venue text not null,
    currency char(3) not null,
    asset_type text not null check (asset_type in ('equity','etf','other')),
    active_from date not null,
    active_to date,
    unique (listing_venue, symbol, active_from),
    foreign key (issuer_entity_id, issuer_kind) references air.entities (entity_id, entity_kind),
    check (active_to is null or active_to > active_from)
);

create table air.instrument_classifications (
    classification_id uuid primary key default gen_random_uuid(),
    instrument_id uuid not null references air.instruments,
    entity_id uuid not null,
    entity_kind text not null check (entity_kind in ('sector','market')),
    scheme text not null,
    valid_from date not null,
    valid_to date,
    known_from timestamptz not null,
    known_to timestamptz,
    unique (instrument_id, entity_id, scheme, valid_from, known_from),
    foreign key (entity_id, entity_kind) references air.entities (entity_id, entity_kind),
    check (valid_to is null or valid_to > valid_from),
    check (known_to is null or known_to > known_from)
);

create table air.source_documents (
    document_id uuid primary key default gen_random_uuid(),
    provider text not null,
    source_kind text not null check (source_kind in ('disclosure','ir','news','official_release','research')),
    publisher text,
    external_id text not null,
    payload_hash text not null,
    canonical_url text not null,
    title text not null,
    published_at timestamptz,
    published_date date,
    time_precision text not null check (time_precision in ('second','minute','date','unknown')),
    source_timezone text,
    observed_at timestamptz not null,
    raw_ref text,
    unique (provider, external_id, payload_hash),
    check ((time_precision in ('second','minute') and published_at is not null)
        or (time_precision = 'date' and published_date is not null and published_at is null)
        or (time_precision = 'unknown' and published_at is null))
);

create table air.events (
    event_id uuid primary key default gen_random_uuid(),
    case_key text not null unique,
    parent_event_id uuid references air.events,
    merged_into_event_id uuid references air.events,
    created_at timestamptz not null default now(),
    check (event_id is distinct from parent_event_id and event_id is distinct from merged_into_event_id)
);

create table air.event_versions (
    event_version_id uuid primary key default gen_random_uuid(),
    event_id uuid not null references air.events,
    revision_no integer not null check (revision_no > 0),
    type_code text not null references air.event_types,
    stage text not null check (stage in ('scheduled','rumor','proposed','announced','confirmed','approved','implemented','withdrawn')),
    scope_kind text not null check (scope_kind in ('issuer','sector','market','unknown')),
    title text not null,
    summary text,
    scheduled_at timestamptz,
    announced_at timestamptz,
    announced_date date,
    time_precision text not null check (time_precision in ('second','minute','date','unknown')),
    known_from timestamptz not null,
    material_fingerprint text not null,
    rule_version text not null,
    unique (event_id, revision_no),
    unique (event_version_id, event_id),
    unique (event_version_id, type_code),
    check ((time_precision in ('second','minute') and announced_at is not null)
        or (time_precision = 'date' and announced_date is not null and announced_at is null)
        or (time_precision = 'unknown' and announced_at is null))
);

create table air.event_evidence (
    evidence_id uuid primary key default gen_random_uuid(),
    event_version_id uuid not null references air.event_versions,
    document_id uuid not null references air.source_documents,
    evidence_key text not null,
    novelty text not null check (novelty in ('first_report','material_update','correction','confirmation','repeat','context','uncertain')),
    baseline_event_version_id uuid references air.event_versions,
    delta_summary text,
    linked_at timestamptz not null default now(),
    match_confidence numeric check (match_confidence between 0 and 1),
    review_status text not null check (review_status in ('accepted','pending','rejected')),
    rule_version text not null,
    unique (event_version_id, document_id, evidence_key),
    check (novelty not in ('material_update','correction','confirmation','repeat') or baseline_event_version_id is not null)
);

create table air.event_targets (
    target_id uuid primary key default gen_random_uuid(),
    event_version_id uuid not null references air.event_versions,
    instrument_id uuid references air.instruments,
    entity_id uuid,
    entity_kind text,
    target_role text not null check (target_role in ('subject','direct_target','sector_scope','market_scope','related_candidate')),
    mapping_basis text not null check (mapping_basis in ('explicit_scope','classification_rule','policy_scope','inferred_candidate')),
    review_status text not null check (review_status in ('accepted','pending','rejected')),
    rationale text,
    foreign key (entity_id, entity_kind) references air.entities (entity_id, entity_kind) match full,
    check (num_nonnulls(instrument_id, entity_id) = 1),
    check (target_role <> 'sector_scope' or entity_kind is not distinct from 'sector'),
    check (target_role <> 'market_scope' or entity_kind is not distinct from 'market')
);

create unique index event_targets_entity_key on air.event_targets
    (event_version_id, entity_id, target_role) where entity_id is not null;
create unique index event_targets_instrument_key on air.event_targets
    (event_version_id, instrument_id, target_role) where instrument_id is not null;

create table air.event_facts (
    event_fact_id uuid primary key default gen_random_uuid(),
    event_version_id uuid not null references air.event_versions,
    document_id uuid references air.source_documents,
    fact_key text not null,
    metric_code text not null,
    value_role text not null check (value_role in ('actual','consensus','previous','revised','value')),
    value_number numeric,
    value_text text,
    unit text,
    currency char(3),
    period_key text,
    accounting_scope text,
    available_at timestamptz not null,
    unique (event_version_id, fact_key),
    check (num_nonnulls(value_number, value_text) = 1)
);

create table air.impact_model_runs (
    model_run_id uuid primary key default gen_random_uuid(),
    model_version text not null,
    dataset_version text not null,
    trained_from date not null,
    trained_through date not null,
    method jsonb not null check (jsonb_typeof(method) = 'object'),
    artifact_ref text not null,
    published_at timestamptz,
    unique (model_version, dataset_version),
    check (trained_from <= trained_through)
);

create table air.event_sector_impact_profiles (
    profile_id uuid primary key default gen_random_uuid(),
    model_run_id uuid not null references air.impact_model_runs,
    type_code text not null references air.event_types,
    sector_id uuid not null,
    sector_kind text generated always as ('sector') stored,
    variant_key text not null default 'all',
    reaction_scope text not null check (reaction_scope in ('sector_index','direct_issuer')),
    horizon text not null check (horizon in ('30m','close','1d','3d')),
    benchmark_code text not null,
    sample_count integer not null check (sample_count >= 0),
    median_abs_car_bps numeric check (median_abs_car_bps >= 0),
    mean_signed_car_bps numeric,
    relative_reaction numeric check (relative_reaction >= 0),
    importance_score numeric check (importance_score between 0 and 100),
    estimate_status text not null check (estimate_status in ('ready','low_sample','research_prior')),
    unique (model_run_id, type_code, sector_id, variant_key, reaction_scope, horizon, benchmark_code),
    unique (profile_id, type_code, horizon),
    foreign key (sector_id, sector_kind) references air.entities (entity_id, entity_kind),
    check (estimate_status <> 'ready' or (sample_count > 0 and importance_score is not null
        and median_abs_car_bps is not null and relative_reaction is not null))
);

create table air.event_instrument_impacts (
    instrument_impact_id uuid primary key default gen_random_uuid(),
    event_version_id uuid not null,
    type_code text not null,
    instrument_id uuid not null references air.instruments,
    profile_id uuid,
    horizon text not null check (horizon in ('30m','close','1d','3d')),
    rule_version text not null,
    impact_basis text not null check (impact_basis in ('direct_estimate','issuer_peer_profile','sector_profile','unscored')),
    impact_score numeric check (impact_score between 0 and 100),
    rationale text,
    computed_at timestamptz not null default now(),
    unique (event_version_id, instrument_id, horizon, rule_version),
    foreign key (event_version_id, type_code) references air.event_versions (event_version_id, type_code),
    foreign key (profile_id, type_code, horizon) references air.event_sector_impact_profiles (profile_id, type_code, horizon),
    check ((impact_basis = 'unscored') = (impact_score is null)),
    check (impact_basis not in ('issuer_peer_profile','sector_profile') or profile_id is not null)
);

create table air.portfolio_snapshots (
    snapshot_id uuid primary key default gen_random_uuid(),
    user_id uuid not null references auth.users on delete cascade,
    scope_key text not null,
    as_of timestamptz not null,
    base_currency char(3) not null,
    cash_value numeric not null check (cash_value >= 0),
    securities_value numeric not null check (securities_value >= 0),
    completeness text not null check (completeness in ('complete','partial')),
    unique (user_id, scope_key, as_of),
    unique (snapshot_id, user_id)
);

create table air.positions (
    snapshot_id uuid not null references air.portfolio_snapshots on delete cascade,
    position_key text not null,
    instrument_id uuid references air.instruments,
    quantity numeric,
    market_value numeric not null check (market_value >= 0),
    valuation_status text not null check (valuation_status in ('supported','unsupported','unmapped')),
    primary key (snapshot_id, position_key),
    check (valuation_status <> 'supported' or (instrument_id is not null and quantity is not null and quantity >= 0))
);

create table air.exposure_results (
    exposure_id uuid primary key default gen_random_uuid(),
    event_version_id uuid not null references air.event_versions,
    snapshot_id uuid not null references air.portfolio_snapshots on delete cascade,
    horizon text not null check (horizon in ('30m','close','1d','3d')),
    rule_version text not null,
    related_value numeric not null check (related_value >= 0),
    scored_related_value numeric not null check (scored_related_value between 0 and related_value),
    unresolved_scope_value numeric not null check (unresolved_scope_value >= 0),
    portfolio_value numeric not null check (portfolio_value >= related_value + unresolved_scope_value),
    weighted_score_sum numeric not null check (weighted_score_sum between 0 and 100 * scored_related_value),
    exposure_share numeric generated always as (related_value / nullif(portfolio_value, 0)) stored,
    affected_average numeric generated always as (weighted_score_sum / nullif(scored_related_value, 0)) stored,
    portfolio_priority numeric generated always as (
        case when scored_related_value > 0 or (related_value = 0 and unresolved_scope_value = 0)
            then weighted_score_sum / nullif(portfolio_value, 0) end
    ) stored,
    score_coverage numeric generated always as (scored_related_value / nullif(related_value, 0)) stored,
    computed_at timestamptz not null default now(),
    unique (event_version_id, snapshot_id, horizon, rule_version),
    unique (exposure_id, snapshot_id, event_version_id)
);

create table air.exposure_items (
    exposure_id uuid not null,
    snapshot_id uuid not null,
    event_version_id uuid not null,
    position_key text not null,
    allocation_key text not null default 'whole_position',
    instrument_id uuid references air.instruments,
    route text not null check (route in ('direct','sector','market','unresolved')),
    allocated_value numeric not null check (allocated_value >= 0),
    impact_score numeric check (impact_score between 0 and 100),
    primary key (exposure_id, position_key, allocation_key),
    foreign key (exposure_id, snapshot_id, event_version_id)
        references air.exposure_results (exposure_id, snapshot_id, event_version_id) on delete cascade,
    foreign key (snapshot_id, position_key) references air.positions on delete cascade,
    check (route <> 'unresolved' or impact_score is null)
);

create table air.alert_outbox (
    alert_id uuid primary key default gen_random_uuid(),
    user_id uuid not null references auth.users on delete cascade,
    event_id uuid not null,
    event_version_id uuid not null,
    snapshot_id uuid not null,
    exposure_id uuid not null,
    channel text not null,
    delivery_state text not null default 'pending'
        check (delivery_state in ('pending','sent','failed','suppressed')),
    created_at timestamptz not null default now(),
    sent_at timestamptz,
    foreign key (event_version_id, event_id) references air.event_versions (event_version_id, event_id),
    foreign key (snapshot_id, user_id) references air.portfolio_snapshots (snapshot_id, user_id) on delete cascade,
    foreign key (exposure_id, snapshot_id, event_version_id)
        references air.exposure_results (exposure_id, snapshot_id, event_version_id) on delete cascade,
    unique (user_id, event_version_id, channel),
    check ((delivery_state = 'sent') = (sent_at is not null))
);

create index event_versions_as_known on air.event_versions (event_id, known_from desc, revision_no desc);
create index event_versions_latest on air.event_versions (event_id, revision_no desc);
create index event_evidence_by_document on air.event_evidence (document_id);
create index event_targets_entity_lookup on air.event_targets (entity_id, event_version_id) where entity_id is not null;
create index event_targets_instrument_lookup on air.event_targets (instrument_id, event_version_id) where instrument_id is not null;
create index classifications_sector_lookup on air.instrument_classifications (entity_id, valid_from, instrument_id);
create index impact_profiles_lookup on air.event_sector_impact_profiles (type_code, sector_id, horizon, model_run_id);
create index exposure_results_by_snapshot on air.exposure_results (snapshot_id);
create index alert_queue_pending on air.alert_outbox (created_at) where delivery_state = 'pending';

revoke all on all tables in schema air from public, anon, authenticated;
grant select, insert, update, delete on all tables in schema air to service_role;
grant select on air.portfolio_snapshots, air.positions, air.exposure_results to authenticated;

do $$
declare
    table_name text;
begin
    for table_name in select tablename from pg_tables where schemaname = 'air' loop
        execute format('alter table air.%I enable row level security', table_name);
    end loop;
end
$$;

create policy read_own_snapshot on air.portfolio_snapshots for select to authenticated
    using (user_id = (select auth.uid()));
create policy read_own_positions on air.positions for select to authenticated using (
    exists (select 1 from air.portfolio_snapshots s
        where s.snapshot_id = positions.snapshot_id and s.user_id = (select auth.uid()))
);
create policy read_own_exposure on air.exposure_results for select to authenticated using (
    exists (select 1 from air.portfolio_snapshots s
        where s.snapshot_id = exposure_results.snapshot_id and s.user_id = (select auth.uid()))
);

insert into air.event_types (type_code, family_code, label_ko) values
    ('EARNINGS.RESULTS', 'EARNINGS', '실적발표'),
    ('EARNINGS.GUIDANCE', 'EARNINGS', '전망 제시·변경'),
    ('CAPITAL.EQUITY_ISSUE', 'CAPITAL', '주식 발행'),
    ('CAPITAL.CAPITAL_REDUCTION', 'CAPITAL', '감자'),
    ('CAPITAL.DEBT_ISSUE', 'CAPITAL', '채권·전환사채 조달'),
    ('SHAREHOLDER.DIVIDEND', 'SHAREHOLDER', '배당'),
    ('SHAREHOLDER.BUYBACK', 'SHAREHOLDER', '자사주 취득'),
    ('SHAREHOLDER.TREASURY_DISPOSAL', 'SHAREHOLDER', '자사주 처분'),
    ('SHAREHOLDER.CANCELLATION', 'SHAREHOLDER', '주식 소각'),
    ('SHAREHOLDER.SPLIT_MERGE', 'SHAREHOLDER', '주식 분할·병합'),
    ('MNA.MERGER', 'MNA', '합병'),
    ('MNA.ACQUISITION', 'MNA', '인수'),
    ('MNA.SPINOFF', 'MNA', '기업 분할'),
    ('MNA.ASSET_TRANSFER', 'MNA', '영업·자산 양수도'),
    ('OPERATIONS.CONTRACT', 'OPERATIONS', '계약·수주'),
    ('OPERATIONS.PRODUCTION', 'OPERATIONS', '생산·설비 변화'),
    ('OPERATIONS.SUPPLY_DISRUPTION', 'OPERATIONS', '공급 차질'),
    ('OPERATIONS.PRODUCT_APPROVAL', 'OPERATIONS', '제품·인허가'),
    ('GOVERNANCE.MANAGEMENT', 'GOVERNANCE', '경영진 변경'),
    ('GOVERNANCE.MEETING_VOTE', 'GOVERNANCE', '주총 의안·결과'),
    ('GOVERNANCE.OWNERSHIP', 'GOVERNANCE', '주요 지분 변화'),
    ('GOVERNANCE.AUDIT', 'GOVERNANCE', '감사의견'),
    ('LEGAL_CREDIT.LITIGATION', 'LEGAL_CREDIT', '소송'),
    ('LEGAL_CREDIT.SANCTION', 'LEGAL_CREDIT', '제재'),
    ('LEGAL_CREDIT.DEFAULT', 'LEGAL_CREDIT', '채무불이행'),
    ('LEGAL_CREDIT.RESTRUCTURING', 'LEGAL_CREDIT', '회생·채권관리'),
    ('LEGAL_CREDIT.RATING_CHANGE', 'LEGAL_CREDIT', '신용등급 변화'),
    ('LISTING_TRADING.LISTING', 'LISTING_TRADING', 'IPO·상장'),
    ('LISTING_TRADING.HALT_RESUME', 'LISTING_TRADING', '거래정지·재개'),
    ('LISTING_TRADING.DELISTING', 'LISTING_TRADING', '상장폐지'),
    ('LISTING_TRADING.MARKET_WARNING', 'LISTING_TRADING', '시장경보'),
    ('MACRO_RELEASE.INFLATION', 'MACRO_RELEASE', '물가 통계'),
    ('MACRO_RELEASE.LABOR', 'MACRO_RELEASE', '고용 통계'),
    ('MACRO_RELEASE.GROWTH', 'MACRO_RELEASE', '성장 통계'),
    ('MACRO_RELEASE.CONSUMPTION', 'MACRO_RELEASE', '소비 통계'),
    ('MACRO_RELEASE.PRODUCTION_TRADE', 'MACRO_RELEASE', '생산·교역 통계'),
    ('MACRO_RELEASE.HOUSING', 'MACRO_RELEASE', '주택 통계'),
    ('MACRO_RELEASE.INVENTORIES', 'MACRO_RELEASE', '에너지·재고 통계'),
    ('MONETARY_POLICY.RATE_DECISION', 'MONETARY_POLICY', '정책금리 결정'),
    ('MONETARY_POLICY.BALANCE_SHEET', 'MONETARY_POLICY', '유동성·자산매입 정책'),
    ('MONETARY_POLICY.MINUTES', 'MONETARY_POLICY', '통화정책 회의록'),
    ('MONETARY_POLICY.SPEECH', 'MONETARY_POLICY', '정책 발언'),
    ('POLICY_REGULATION.FISCAL_TAX', 'POLICY_REGULATION', '재정·세제'),
    ('POLICY_REGULATION.TRADE_RESTRICTION', 'POLICY_REGULATION', '관세·수출입 규제'),
    ('POLICY_REGULATION.INDUSTRY_RULE', 'POLICY_REGULATION', '산업·시장 규제'),
    ('EXTERNAL_SHOCK.DISASTER_ACCIDENT', 'EXTERNAL_SHOCK', '재해·사고'),
    ('EXTERNAL_SHOCK.GEOPOLITICAL', 'EXTERNAL_SHOCK', '분쟁·지정학 사건'),
    ('MARKET_STRUCTURE.SESSION_CALENDAR', 'MARKET_STRUCTURE', '휴장·세션 변경'),
    ('MARKET_STRUCTURE.INDEX_REBALANCE', 'MARKET_STRUCTURE', '지수 편입·리밸런싱'),
    ('MARKET_OBSERVATION.PRICE_ANOMALY', 'MARKET_OBSERVATION', '가격 이상 신호'),
    ('MARKET_OBSERVATION.ACTIVITY_ANOMALY', 'MARKET_OBSERVATION', '거래활동 이상 신호');

commit;

