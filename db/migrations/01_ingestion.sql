-- ============================================================================
-- 01. 수집·운영 테이블 (6개)
--
-- 원본: air-supabase-v2-ingestion.sql (작업 폴더 루트). 내용을 그대로 옮겼다.
-- 운영 DB에는 이미 적용되어 있다. 다시 실행하지 않는다.
--
-- 적용 순서: 00_air_schema_v1.sql 다음.
--   processing_queue 와 event_review_queue 가 source_documents, event_versions 를
--   참조하므로 00 이 먼저 적용되어 있어야 한다.
--
-- 눈여겨볼 것: collection_checkpoints.last_run_status 는 항상 'succeeded' 인 생성
--   컬럼이고, 이것이 collection_runs 를 가리키는 복합 외래키에 들어간다. 그래서
--   "체크포인트는 성공한 실행만 참조할 수 있다"를 DB가 강제한다. 실패한 실행으로는
--   체크포인트가 전진하지 못한다. 생성 컬럼이므로 INSERT/UPDATE 대상에 넣지 않는다.
-- ============================================================================

-- Apply after air-supabase-v1.sql as the migration owner.
begin;

create table air.source_registry (
    source_id uuid primary key default gen_random_uuid(),
    source_code text not null unique check (btrim(source_code) <> ''),
    source_kind text not null
        check (source_kind in ('disclosure', 'ir', 'news', 'official_release')),
    collection_method text not null
        check (collection_method in ('api', 'rss', 'http_html', 'http_file')),
    endpoint_url text not null check (endpoint_url like 'https://%'),
    enabled boolean not null default false,
    terms_url text,
    usage_notes text,
    created_at timestamptz not null default now()
);

create table air.collection_runs (
    run_id uuid primary key default gen_random_uuid(),
    source_id uuid not null references air.source_registry,
    stream_key text not null check (btrim(stream_key) <> ''),
    mode text not null check (mode in ('incremental', 'backfill')),
    status text not null default 'running'
        check (status in ('running', 'succeeded', 'partially_succeeded', 'failed')),
    started_at timestamptz not null default now(),
    finished_at timestamptz,
    items_seen integer not null default 0 check (items_seen >= 0),
    documents_written integer not null default 0
        check (documents_written between 0 and items_seen),
    unique (run_id, source_id, stream_key, mode, status),
    check ((status = 'running') = (finished_at is null)),
    check (finished_at >= started_at)
);

create index collection_runs_source_started_idx
    on air.collection_runs (source_id, started_at desc);

create table air.collection_checkpoints (
    source_id uuid not null references air.source_registry,
    stream_key text not null,
    mode text not null check (mode in ('incremental', 'backfill')),
    last_successful_run_id uuid not null,
    last_run_status text generated always as ('succeeded'::text) stored,
    cursor jsonb not null check (jsonb_typeof(cursor) = 'object'),
    updated_at timestamptz not null default now(),
    primary key (source_id, stream_key, mode),
    foreign key (last_successful_run_id, source_id, stream_key, mode, last_run_status)
        references air.collection_runs (run_id, source_id, stream_key, mode, status)
);

create table air.processing_queue (
    job_id uuid primary key default gen_random_uuid(),
    document_id uuid not null references air.source_documents,
    run_id uuid references air.collection_runs,
    stage text not null check (btrim(stage) <> ''),
    processor_version text not null check (btrim(processor_version) <> ''),
    status text not null default 'pending'
        check (status in ('pending', 'running', 'retry', 'succeeded', 'failed')),
    attempt_count integer not null default 0 check (attempt_count >= 0),
    available_at timestamptz not null default now(),
    lease_token uuid,
    lease_expires_at timestamptz,
    created_at timestamptz not null default now(),
    unique (document_id, stage, processor_version),
    check ((status = 'running' and lease_token is not null and lease_expires_at is not null)
        or (status <> 'running' and lease_token is null and lease_expires_at is null))
);

create index processing_queue_ready_idx on air.processing_queue (available_at, job_id)
    where status in ('pending', 'retry');

create index processing_queue_expired_idx on air.processing_queue (lease_expires_at, job_id)
    where status = 'running';

create table air.processing_errors (
    error_id uuid primary key default gen_random_uuid(),
    run_id uuid references air.collection_runs,
    job_id uuid references air.processing_queue,
    error_code text not null check (btrim(error_code) <> ''),
    error_message text not null,
    retryable boolean not null,
    occurred_at timestamptz not null default now(),
    check ((run_id is null) <> (job_id is null))
);

create index processing_errors_run_idx on air.processing_errors (run_id, occurred_at desc)
    where run_id is not null;

create index processing_errors_job_idx on air.processing_errors (job_id, occurred_at desc)
    where job_id is not null;

create table air.event_review_queue (
    review_id uuid primary key default gen_random_uuid(),
    document_id uuid not null references air.source_documents,
    event_version_id uuid references air.event_versions,
    candidate_key text not null check (btrim(candidate_key) <> ''),
    reason_code text not null check (btrim(reason_code) <> ''),
    status text not null default 'pending'
        check (status in ('pending', 'approved', 'rejected')),
    review_note text,
    created_at timestamptz not null default now(),
    resolved_at timestamptz,
    check ((status = 'pending') = (resolved_at is null)),
    check (resolved_at >= created_at)
);

create unique index event_review_queue_pending_idx
    on air.event_review_queue (document_id, candidate_key, reason_code)
    where status = 'pending';

alter table air.source_registry enable row level security;
alter table air.collection_runs enable row level security;
alter table air.collection_checkpoints enable row level security;
alter table air.processing_queue enable row level security;
alter table air.processing_errors enable row level security;
alter table air.event_review_queue enable row level security;

revoke all on air.source_registry, air.collection_runs, air.collection_checkpoints,
    air.processing_queue, air.processing_errors, air.event_review_queue
    from public, anon, authenticated;

grant select, insert, update, delete on air.source_registry, air.collection_runs,
    air.collection_checkpoints, air.processing_queue, air.processing_errors,
    air.event_review_queue to service_role;

commit;
