-- Research reaction storage. Existing event facts and operational scores are untouched.
create table air.index_reaction_indices (
  index_code text primary key check(index_code ~ '^[0-9]{3}$'),
  name text not null,
  index_level text not null check(index_level in ('market','sector_or_group')),
  market_index_code text,
  first_observed_date date not null,
  last_observed_date date not null,
  observed_rows integer not null check(observed_rows>0),
  short_history boolean not null,
  metadata_asof timestamptz not null,
  record_hash text not null,
  check(first_observed_date<=last_observed_date),
  foreign key(market_index_code) references air.index_reaction_indices(index_code) deferrable initially deferred
);
create table air.index_reaction_releases (
  calendar_key text primary key,
  local_document_id text not null,
  family text not null,
  title text not null,
  release_date date not null,
  board_date date not null,
  release_at timestamptz,
  time_precision text not null,
  time_kind text not null,
  mapping_certainty text not null,
  is_analysis_target boolean not null,
  metadata jsonb not null check(jsonb_typeof(metadata)='object'),
  record_hash text not null
);
create table air.index_reaction_profiles (
  model_run_id uuid not null references air.impact_model_runs(model_run_id),
  index_code text not null references air.index_reaction_indices(index_code),
  family text not null,
  horizon_days smallint not null check(horizon_days in (1,2)),
  cohort text not null check(cohort in ('all_exact_clock','without_other_ecos_in_window','with_other_ecos_in_window')),
  split text not null check(split in ('pooled','training','validation')),
  sample_count integer not null check(sample_count>=0),
  reaction_multiple double precision check(reaction_multiple>=0),
  ci95_low double precision,
  ci95_high double precision,
  median_abs_raw_return double precision,
  median_abs_car double precision,
  median_signed_car double precision,
  paired_raw_multiple double precision,
  estimate_status text not null,
  stars smallint check(stars is null),
  diagnostics jsonb not null,
  record_hash text not null,
  primary key(model_run_id,index_code,family,horizon_days,cohort,split),
  check(ci95_low is null or ci95_high is null or ci95_low<=ci95_high)
);
create table air.index_reaction_observations (
  model_run_id uuid not null references air.impact_model_runs(model_run_id),
  calendar_key text not null references air.index_reaction_releases(calendar_key),
  index_code text not null references air.index_reaction_indices(index_code),
  family text not null,
  horizon_days smallint not null check(horizon_days in (1,2)),
  release_date date not null,
  event_date date not null,
  scenario text not null check(scenario in ('confirmed','earliest_candidate','latest_candidate')),
  window_start_date date,
  window_end_date date,
  raw_return double precision,
  market_return double precision,
  car double precision,
  expected_return_sum double precision,
  reaction_multiple double precision check(reaction_multiple>=0),
  paired_raw_multiple double precision,
  eligible_point_estimate boolean not null,
  ecos_isolated boolean not null,
  definite_overlap_count integer not null check(definite_overlap_count>=0),
  possible_overlap_count integer not null check(possible_overlap_count>=0),
  baseline double precision,
  control_count integer not null check(control_count>=0),
  alpha double precision,
  beta double precision,
  r_squared double precision,
  estimation_observations integer,
  estimation_first_date date,
  estimation_last_date date,
  estimate_status text not null,
  diagnostics jsonb not null,
  record_hash text not null,
  primary key(model_run_id,calendar_key,index_code,horizon_days,event_date,scenario),
  check(eligible_point_estimate=(scenario='confirmed')),
  check(window_start_date is null or window_end_date is null or window_start_date<window_end_date),
  check(not ecos_isolated or (definite_overlap_count=0 and possible_overlap_count=0)),
  check(estimation_last_date is null or estimation_last_date<event_date)
);
create table air.index_reaction_batches (
  batch_hash text primary key,
  import_kind text not null,
  expected_rows integer not null check(expected_rows>0),
  loaded_at timestamptz not null default now()
);
create index index_reaction_profiles_lookup on air.index_reaction_profiles(index_code,family,horizon_days,cohort);
create index index_reaction_releases_date on air.index_reaction_releases(release_date);
create index index_reaction_observations_lookup on air.index_reaction_observations(index_code,family,event_date);
create index index_reaction_observations_release on air.index_reaction_observations(calendar_key);

alter table air.index_reaction_indices enable row level security;
alter table air.index_reaction_releases enable row level security;
alter table air.index_reaction_profiles enable row level security;
alter table air.index_reaction_observations enable row level security;
alter table air.index_reaction_batches enable row level security;
revoke all on air.index_reaction_indices,air.index_reaction_releases,air.index_reaction_profiles,
  air.index_reaction_observations,air.index_reaction_batches from public,anon,authenticated;
grant select,insert,update on air.index_reaction_indices,air.index_reaction_releases,air.index_reaction_profiles,
  air.index_reaction_observations,air.index_reaction_batches to service_role;

create view air.index_reaction_summary with(security_invoker=true) as
select p.model_run_id,m.model_version,m.method->>'analysis_kind' analysis_kind,
 i.index_code,i.name,i.index_level,i.market_index_code,p.family,p.horizon_days,
 p.cohort,p.split,p.sample_count,p.reaction_multiple,p.ci95_low,p.ci95_high,
 p.median_abs_raw_return,p.median_abs_car,p.median_signed_car,p.paired_raw_multiple,
 p.estimate_status,p.stars,p.diagnostics
from air.index_reaction_profiles p join air.impact_model_runs m using(model_run_id)
join air.index_reaction_indices i using(index_code);

create view air.index_reaction_release_responses with(security_invoker=true) as
with latest_runs as (
 select distinct on(method->>'analysis_kind') model_run_id,method->>'analysis_kind' analysis_kind
 from air.impact_model_runs
 where method->>'analysis_kind' in ('market_raw','sector_raw','sector_market_adjusted')
 order by method->>'analysis_kind',trained_through desc,(method->>'analyzed_at')::timestamptz desc
), raw as (
 select o.* from air.index_reaction_observations o join latest_runs r using(model_run_id)
 where r.analysis_kind in ('market_raw','sector_raw')
), adjusted as (
 select o.* from air.index_reaction_observations o join latest_runs r using(model_run_id)
 where r.analysis_kind='sector_market_adjusted'
)
select i.index_code,i.name,i.index_level,i.market_index_code,b.calendar_key,b.title,b.family,
 b.release_at,b.time_precision,b.time_kind,r.release_date,r.event_date,r.horizon_days,r.scenario,
 r.eligible_point_estimate,r.ecos_isolated,r.definite_overlap_count,r.possible_overlap_count,
 r.raw_return,r.reaction_multiple raw_reaction_multiple,
 a.market_return,a.car market_adjusted_car,a.reaction_multiple market_adjusted_reaction_multiple,
 a.paired_raw_multiple,a.alpha,a.beta,r.estimate_status raw_status,a.estimate_status adjusted_status,
 r.model_run_id raw_model_run_id,a.model_run_id adjusted_model_run_id
from raw r join air.index_reaction_indices i using(index_code)
join air.index_reaction_releases b using(calendar_key)
left join adjusted a on a.calendar_key=r.calendar_key and a.index_code=r.index_code
 and a.horizon_days=r.horizon_days and a.event_date=r.event_date and a.scenario=r.scenario;
revoke all on air.index_reaction_summary,air.index_reaction_release_responses from public,anon,authenticated;
grant select on air.index_reaction_summary,air.index_reaction_release_responses to service_role;
