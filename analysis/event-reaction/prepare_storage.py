"""Materialize the full local warehouse and prepare idempotent hosted batches.

Five-year samples/controls/models remain local; hosted observations use the
established one-year release-date window and hosted pooled profiles use all
five-year history. No credentials or network calls are needed here.
"""
from collections import Counter
from datetime import date,datetime
import hashlib
import json
import math
from pathlib import Path
import uuid

import duckdb
import pandas as pd

from analyze_daily import HERE,KST,file_hash,canonical,write_json
from air_paths import duckdb_path
from reaction_paths import reaction_root


def storage_root():
    return reaction_root()/'storage'


DB=duckdb_path("reactions.duckdb")
LO,HI='2025-12-05','2026-12-04'
DATASETS=[('market_raw','full-ecos-v2'),('sector_raw','sectors-v3'),('sector_market_adjusted','market-adjusted-v4')]
# 고정 검사 건수. 2026-12-07 재분석(섹터 공시 코호트 `without_macro_and_disclosure_in_window` 추가)으로
# 프로필이 19,872 → 26,496 (코호트 3종 → 4종). 운영 DB 의 코호트 제약은 db/migrations/19 로 넓혔다 (2026-12-07 적용).
EXPECTED_OBSERVATIONS,EXPECTED_PROFILES=122544,26496


def clean(value):
    if isinstance(value,dict):return {k:clean(v) for k,v in value.items()}
    if isinstance(value,(list,tuple)):return [clean(v) for v in value]
    if isinstance(value,float) and not math.isfinite(value):return None
    if isinstance(value,(datetime,date,pd.Timestamp)):return value.isoformat()
    return value


def hashed(row):
    row=clean(row)
    return {**row,'record_hash':hashlib.sha256(canonical(row).encode()).hexdigest()}


def literal(value):
    if value is None:return 'NULL'
    if isinstance(value,bool):return 'true' if value else 'false'
    if isinstance(value,(int,float)):return repr(value)
    if isinstance(value,(dict,list)):
        return "'"+canonical(value).replace("'","''")+"'::jsonb"
    return "'"+str(value).replace("'","''")+"'"


def observation(row,run_id,candidate):
    adjusted='adjustment_status' in row
    diagnostics={k:row.get(k) for k in ('other_definite_calendar_keys','other_possible_calendar_keys',
        'original_v3_raw_multiple','original_control_count','score_status','split','mapping_certainty') if k in row}
    for k in ('other_definite_calendar_keys','other_possible_calendar_keys'):
        if isinstance(diagnostics.get(k),str):diagnostics[k]=json.loads(diagnostics[k])
    return hashed({'model_run_id':run_id,'calendar_key':row['calendar_key'],'index_code':row['index_code'],
        'family':row['family'],'horizon_days':int(row['horizon']),'release_date':row['release_date'],
        'event_date':row['event_date'],'scenario':row.get('mapping_scenario','confirmed') if candidate else 'confirmed',
        'window_start_date':row['window_start_close_date'],'window_end_date':row['window_end_close_date'],
        'raw_return':row['return'],'market_return':row.get('market_compound_return'),'car':row.get('car'),
        'expected_return_sum':row.get('expected_daily_return_sum'),
        'reaction_multiple':row.get('adjusted_reaction_multiple') if adjusted else row.get('reaction_multiple'),
        'paired_raw_multiple':row.get('paired_raw_reaction_multiple'),
        'eligible_point_estimate':not candidate,'ecos_isolated':bool(row['ecos_isolated']),
        'definite_overlap_count':int(row['definite_overlap_count']),'possible_overlap_count':int(row['possible_overlap_count']),
        'baseline':row.get('adjusted_control_absolute_car_median') if adjusted else row.get('control_absolute_return_median'),
        'control_count':int(row.get('model_valid_control_count',0)) if adjusted else int(row['control_count']),
        'alpha':row.get('alpha'),'beta':row.get('beta'),'r_squared':row.get('r_squared'),
        'estimation_observations':row.get('estimation_observations'),
        'estimation_first_date':row.get('estimation_first_date'),'estimation_last_date':row.get('estimation_last_date'),
        'estimate_status':row['adjustment_status'] if adjusted else row['score_status'],'diagnostics':diagnostics})


def profile(row,run_id):
    adjusted='adjusted_reaction_multiple_median' in row
    chosen={'index_code','family','horizon','cohort','split','stars','estimate_status'}
    diagnostics={k:v for k,v in row.items() if k not in chosen and k not in (
        'reaction_multiple_median','reaction_multiple_ci95_low','reaction_multiple_ci95_high',
        'adjusted_reaction_multiple_median','adjusted_reaction_multiple_ci95_low','adjusted_reaction_multiple_ci95_high',
        'absolute_return_median','scored_absolute_car_median','scored_signed_car_median','paired_raw_reaction_multiple_median')}
    return hashed({'model_run_id':run_id,'index_code':row['index_code'],'family':row['family'],
        'horizon_days':int(row['horizon']),'cohort':row['cohort'],'split':row['split'],
        'sample_count':int(row['scored_event_dates']),
        'reaction_multiple':row.get('adjusted_reaction_multiple_median') if adjusted else row.get('reaction_multiple_median'),
        'ci95_low':row.get('adjusted_reaction_multiple_ci95_low') if adjusted else row.get('reaction_multiple_ci95_low'),
        'ci95_high':row.get('adjusted_reaction_multiple_ci95_high') if adjusted else row.get('reaction_multiple_ci95_high'),
        'median_abs_raw_return':row.get('absolute_return_median'),'median_abs_car':row.get('scored_absolute_car_median'),
        'median_signed_car':row.get('scored_signed_car_median'),'paired_raw_multiple':row.get('paired_raw_reaction_multiple_median'),
        'estimate_status':row['estimate_status'],'stars':None,'diagnostics':diagnostics})


def batches(table,rows,kind,files,max_chars=85000,max_rows=220):
    if not rows:return
    columns=list(rows[0]);chunks=[];chunk=[];size=0
    for row in rows:
        if list(row)!=columns:raise ValueError('Inconsistent projected columns')
        line='('+','.join(literal(row[k]) for k in columns)+')'
        if chunk and (size+len(line)>max_chars or len(chunk)>=max_rows):
            chunks.append(chunk);chunk=[];size=0
        chunk.append(line);size+=len(line)
    if chunk:chunks.append(chunk)
    for lines in chunks:
        body=','.join(lines)
        digest=hashlib.sha256((table+body).encode()).hexdigest()
        sql=f"with inserted as (insert into {table} ({','.join(columns)}) values {body} on conflict do nothing returning 1), receipt as (insert into air.index_reaction_batches(batch_hash,import_kind,expected_rows) values ('{digest}','{kind}',{len(lines)}) on conflict do nothing returning 1) select '{kind}' as import_kind,{len(lines)} as attempted,(select count(*) from inserted) as inserted,'{digest}' as batch_hash;\n"
        path=storage_root()/'batches'/f'{len(files):04d}-{kind}.sql'
        path.write_text(sql,encoding='utf-8')
        files.append({'path':str(path.resolve()),'kind':kind,'rows':len(lines),'sha256':file_hash(path),'batch_hash':digest,'characters':len(sql)})


def local_rows(c,name,rows):
    c.register('prepared',pd.DataFrame([{**r,'diagnostics':canonical(r['diagnostics'])} if 'diagnostics' in r else
        {**r,'metadata':canonical(r['metadata'])} if 'metadata' in r else
        {**r,'method':canonical(r['method'])} if 'method' in r else r for r in rows]))
    c.execute(f'create or replace table {name} as select * from prepared')
    c.unregister('prepared')


def prepare():
    ROOT=storage_root();DATA=reaction_root()
    ROOT.mkdir(parents=True,exist_ok=True);(ROOT/'batches').mkdir(exist_ok=True)
    metadata=json.loads((HERE/'sector-name-evidence.json').read_text(encoding='utf-8'))
    names=json.loads((HERE/'sector_names.json').read_text(encoding='utf-8'))
    parents={str(r['code']).strip().zfill(3):{'0':'001','1':'101'}[str(r['marketCode'])]
        for request in metadata['requests'] for r in request['rows'] if str(r['marketCode']) in ('0','1')}
    files=[];runs=[];all_obs=[];all_profiles=[];dataset_info=[]
    sector_manifest=json.loads((DATA/'sectors-v3/manifest.json').read_text(encoding='utf-8'))
    market_manifest=json.loads((DATA/'full-ecos-v2/manifest.json').read_text(encoding='utf-8'))
    with duckdb.connect(str(DB)) as c:
        c.execute('begin transaction')
        for kind,folder in DATASETS:
            path=DATA/folder
            manifest=json.loads((path/'manifest.json').read_text(encoding='utf-8'))
            source_files=[path/name for name in ('profiles.parquet','exact_clock_reactions.parquet','date_only_sensitivity.parquet')]
            fingerprint=hashlib.sha256(canonical({p.name:file_hash(p) for p in source_files}).encode()).hexdigest()
            run_id=str(uuid.uuid5(uuid.NAMESPACE_URL,'AIR:'+manifest['rule_version']+':'+fingerprint))
            method={'analysis_kind':kind,'analysis_status':'exploratory','analyzed_at':manifest['generated_at'],
                'config':manifest['config'],'service_observation_start':LO,'service_observation_end':HI,
                'profile_training_start':'2021-12-05','profile_training_end':HI,'service_profile_split':'pooled',
                'stars_calibrated':False,'causal_effect_identified':False,'source_manifest_sha256':file_hash(path/'manifest.json'),
                'source_hashes':{p.name:file_hash(p) for p in source_files},'storage_status':'loading'}
            runs.append({'model_run_id':run_id,'model_version':manifest['rule_version'],'dataset_version':'sha256:'+fingerprint,
                'trained_from':'2021-12-05','trained_through':HI,'method':method,
                'artifact_ref':'local:air-reaction/data/'+folder,'published_at':None})
            for candidate,filename in ((False,'exact_clock_reactions'),(True,'date_only_sensitivity')):
                frame=c.execute('select * from read_parquet(?)',[str(path/(filename+'.parquet'))]).df()
                rows=frame.to_dict('records')
                for row in rows:all_obs.append(observation(row,run_id,candidate))
                # Preserve every original field in a separate native table too.
                native=kind+'_'+('date_only' if candidate else 'observations')
                c.execute(f'create or replace table {native} as select * from read_parquet(?)',[str(path/(filename+'.parquet'))])
            original=json.loads((path/'profiles.json').read_text(encoding='utf-8'))
            all_profiles.extend(profile(row,run_id) for row in original)
            c.execute(f'create or replace table {kind}_profiles as select * from read_parquet(?)',[str(path/'profiles.parquet')])
            c.execute(f'create or replace table {kind}_controls as select * from read_parquet(?)',[str(path/'matched_controls.parquet')])
            dataset_info.append({'analysis_kind':kind,'model_run_id':run_id,'model_version':manifest['rule_version'],
                'source_profiles':len(original),'artifact_ref':str(path.resolve())})
        local_rows(c,'model_runs',runs)
        local_rows(c,'reaction_observations',all_obs)
        local_rows(c,'reaction_profiles',all_profiles)
        prices=[str(DATA/'full-ecos-v2/input_index_daily.parquet'),str(DATA/'sectors-v3/input_sector_indices.parquet')]
        c.execute('create or replace table input_index_daily as select * from read_parquet(?)',[prices])
        c.execute('create or replace table market_models as select * from read_parquet(?)',[str(DATA/'market-adjusted-v4/market_models.parquet')])
        c.execute('create or replace table release_calendar_source as select * from read_parquet(?)',[str(DATA/'full-ecos-v2/full_release_calendar.parquet')])
        source_map={p['code']:p for p in sector_manifest['sources']+market_manifest['price_sources']}
        indices=[hashed({'index_code':code,'name':'코스피' if code=='001' else '코스닥' if code=='101' else names[code],
            'index_level':'market' if code in ('001','101') else 'sector_or_group',
            'market_index_code':None if code in ('001','101') else parents[code],
            'first_observed_date':p['min_date'],'last_observed_date':p['max_date'],'observed_rows':p['rows'],
            'short_history':bool(p.get('short_history',False)),'metadata_asof':metadata['observed_at']}) for code,p in sorted(source_map.items())]
        local_rows(c,'reaction_indices',indices)
        raw_calendar=c.execute('select * from release_calendar_source').df().to_dict('records')
        releases=[hashed({'calendar_key':r['calendar_key'],'local_document_id':r['document_id'],
            'family':r['analysis_family'],'title':r['title'],'release_date':r['release_date'],'board_date':r['board_date'],
            'release_at':r['release_at_kst'],'time_precision':r['time_precision'],'time_kind':r['time_kind'],
            'mapping_certainty':r['mapping_certainty'],'is_analysis_target':r['is_analysis_target'],
            'metadata':{'source_url':r['source_url'],'payload_hash':r['payload_hash'],
                'candidate_event_dates':json.loads(r['candidate_event_dates']),
                'source_release_keys':json.loads(r['source_release_keys']),
                'source_rounds':json.loads(r['source_rounds']),'source_round_count':r['source_round_count'],
                'first_public_posting_proven':False}}) for r in raw_calendar]
        local_rows(c,'reaction_releases',releases)
        c.execute('create index if not exists reaction_profile_lookup on reaction_profiles(index_code,family,horizon_days,cohort)')
        c.execute('create index if not exists reaction_observation_lookup on reaction_observations(index_code,family,event_date)')
        counts={table:c.execute(f'select count(*) from {table}').fetchone()[0] for table in (
            'model_runs','reaction_indices','reaction_releases','reaction_observations','reaction_profiles','market_models','input_index_daily')}
        if counts['reaction_observations']!=EXPECTED_OBSERVATIONS or counts['reaction_profiles']!=EXPECTED_PROFILES:
            raise ValueError('Unexpected local source coverage')
        if c.execute('select count(*) from reaction_profiles where stars is not null').fetchone()[0]:raise ValueError('Unexpected calibrated stars')
        c.execute('commit')
        # A common local join is available without parsing source JSON.
        c.execute("create or replace view reaction_release_responses as select r.*,a.car market_adjusted_car,a.reaction_multiple market_adjusted_multiple,a.paired_raw_multiple from reaction_observations r join model_runs m using(model_run_id) left join reaction_observations a on a.calendar_key=r.calendar_key and a.index_code=r.index_code and a.horizon_days=r.horizon_days and a.event_date=r.event_date and a.scenario=r.scenario and a.model_run_id=(select model_run_id from model_runs where json_extract_string(method,'$.analysis_kind')='sector_market_adjusted') where json_extract_string(m.method,'$.analysis_kind') in ('market_raw','sector_raw')")
    batches('air.impact_model_runs',runs,'runs',files)
    batches('air.index_reaction_indices',indices,'indices',files)
    service_releases=[r for r in releases if LO<=r['release_date']<=HI]
    batches('air.index_reaction_releases',service_releases,'releases',files)
    service_profiles=[r for r in all_profiles if r['split']=='pooled']
    batches('air.index_reaction_profiles',service_profiles,'profiles',files)
    service_observations=[r for r in all_obs if LO<=r['release_date']<=HI]
    release_keys={r['calendar_key'] for r in service_releases}
    if any(r['calendar_key'] not in release_keys for r in service_observations):raise ValueError('Missing hosted release dependency')
    batches('air.index_reaction_observations',service_observations,'observations',files)
    summary={'generated_at':datetime.now(KST).isoformat(),'local_database':str(DB.resolve()),'local_counts':counts,
        'service_start':LO,'service_end':HI,'service_profiles_use_five_year_history':True,
        'service_counts':{'runs':len(runs),'indices':len(indices),'releases':len(service_releases),
            'profiles':len(service_profiles),'observations':len(service_observations)},
        'datasets':dataset_info,'batches':files,'batch_count':len(files),
        'service_profile_counts_by_run':dict(Counter(r['model_run_id'] for r in service_profiles)),
        'service_observation_counts_by_run':dict(Counter(r['model_run_id'] for r in service_observations)),
        'existing_core_before':{'events':131,'facts':127,'source_documents':308,'facts_hash':'01629e7bf812fe5982e190d2f361a716'}}
    write_json(ROOT/'load-manifest.json',summary)
    write_json(ROOT/'expected-record-hashes.json',{'profiles':{('|'.join(str(r[k]) for k in ('model_run_id','index_code','family','horizon_days','cohort','split'))):r['record_hash'] for r in service_profiles},
        'observations':{('|'.join(str(r[k]) for k in ('model_run_id','calendar_key','index_code','horizon_days','event_date','scenario'))):r['record_hash'] for r in service_observations}})
    print(json.dumps({k:v for k,v in summary.items() if k not in ('batches','datasets','existing_core_before')},ensure_ascii=False))


if __name__=='__main__':prepare()
