"""Independent SQL regressions and source-return checks for market adjustment."""
from datetime import datetime
import json
import duckdb
import pandas as pd
from analyze_daily import HERE,KST,file_hash,write_json
from reaction_paths import reaction_root


def verify():
    out=reaction_root()/'market-adjusted-v4'
    manifest=json.loads((out/'manifest.json').read_text(encoding='utf-8'));cfg=manifest['config']
    inputs={f['name']:f['path'] for f in manifest['input_files']}
    for source in manifest['input_files']:
        if file_hash(source['path'])!=source['sha256']:raise ValueError('Input snapshot changed')
    evidence=json.loads(open(inputs['name_evidence'],encoding='utf-8').read())
    parents={str(r['code']).strip().zfill(3):{'0':'001','1':'101'}[str(r['marketCode'])]
        for q in evidence['requests'] for r in q['rows'] if str(r['marketCode']) in ('0','1')}
    for code,info in cfg['indices'].items():
        if info['market_index_code']!=parents[code]:raise ValueError('Wrong parent market')
    with duckdb.connect() as c:
        for table,file in [('models','market_models'),('obs','exact_clock_reactions'),('controls','matched_controls'),('profiles','profiles'),('uncertain','date_only_sensitivity')]:
            c.execute(f'create table {table} as select * from read_parquet(?)',[str(out/(file+'.parquet'))])
        c.execute("create table sessions as select cast(date as date) date,row_number() over(order by date)-1 i from read_parquet(?) where index_code='001'",[inputs['market_prices']])
        c.execute('create table sector_returns as select index_code,cast(date as date) date,close/lag(close) over(partition by index_code order by date)-1 r from read_parquet(?)',[inputs['sector_prices']])
        c.execute('create table market_returns as select index_code,cast(date as date) date,close/lag(close) over(partition by index_code order by date)-1 r from read_parquet(?)',[inputs['market_prices']])
        c.register('parent_map',pd.DataFrame([{'index_code':code,'market_index_code':info['market_index_code']} for code,info in cfg['indices'].items()]))
        c.execute('create table pairs as select s.index_code,d.i,s.date,s.r sector_r,m.r market_r from sector_returns s join parent_map b using(index_code) join market_returns m on m.index_code=b.market_index_code and m.date=s.date join sessions d on d.date=s.date where s.r is not null and m.r is not null')
        checks={}
        def zero(name,sql):
            n=c.execute(sql).fetchone()[0];checks[name]={'violations':n,'passed':n==0}
            if n:raise ValueError(f'{name}: {n} violations')
        gap=cfg['estimation_gap_sessions'];lookback=cfg['estimation_sessions'];minimum=cfg['minimum_estimation_observations']
        c.execute(f'''create table sql_fits as select a.index_code,a.date,a.event_index,
            count(p.i) n,min(p.i) first_i,max(p.i) last_i,
            regr_slope(p.sector_r,p.market_r) beta,regr_intercept(p.sector_r,p.market_r) alpha
            from models a left join pairs p on p.index_code=a.index_code
            and p.i>=greatest(1,a.event_index-{gap}-{lookback}) and p.i<a.event_index-{gap}
            group by a.index_code,a.date,a.event_index''')
        zero('ols_matches_independent_sql_regression', '''select count(*) from models m join sql_fits f using(index_code,date,event_index)
            where m.nobs<>f.n or (m.beta is not null and (abs(m.beta-f.beta)>1e-9 or abs(m.alpha-f.alpha)>1e-11))
            or (m.beta is null and f.n>=120 and f.beta is not null)''')
        zero('fit_is_strictly_pre_window_with_gap',f'select count(*) from models where beta is not null and (nobs<{minimum} or last_index>=event_index-{gap})')
        zero('fit_first_last_positions_match_source', '''select count(*) from models m join sql_fits f using(index_code,date,event_index)
            where f.n>0 and (m.first_index<>f.first_i or m.last_index<>f.last_i)''')
        zero('observations_use_start_window_model', '''select count(*) from obs o join models m on m.index_code=o.index_code and m.date=o.event_date
            where abs(o.alpha-m.alpha)>1e-12 or abs(o.beta-m.beta)>1e-12 or o.estimation_observations<>m.nobs''')
        # Aggregate actual daily source returns independently for both horizons.
        c.execute('''create table windows as select distinct index_code,event_date,horizon,event_index from obs
            union select distinct index_code,control_start_date,horizon,control_event_index from controls''')
        c.execute('''create table expected_windows as select w.index_code,w.event_date,w.horizon,
            count(p.i) n,sum(p.sector_r) sector_sum,sum(p.market_r) market_sum
            from windows w left join pairs p on p.index_code=w.index_code and p.i between w.event_index and w.event_index+w.horizon-1
            group by w.index_code,w.event_date,w.horizon''')
        zero('target_car_from_source_daily_returns', '''select count(*) from obs o join expected_windows w using(index_code,event_date,horizon)
            join models m on m.index_code=o.index_code and m.date=o.event_date
            where o.car is not null and (w.n<>o.horizon or m.beta is null or
            abs(o.car-(w.sector_sum-o.horizon*m.alpha-m.beta*w.market_sum))>1e-11)''')
        zero('control_car_from_its_own_past_model', '''select count(*) from controls c
            join expected_windows w on w.index_code=c.index_code and w.event_date=c.control_start_date and w.horizon=c.horizon
            join models m on m.index_code=c.index_code and m.date=c.control_start_date
            where c.control_car is not null and (w.n<>c.horizon or m.beta is null or
            abs(c.control_car-(w.sector_sum-c.horizon*m.alpha-m.beta*w.market_sum))>1e-11)''')
        zero('frozen_two_day_coefficients', '''select count(*) from obs where car is not null and
            (abs(expected_daily_return_sum-(horizon*alpha+beta*market_daily_return_sum))>1e-12
            or abs(car-(sector_daily_return_sum-expected_daily_return_sum))>1e-12)''')
        zero('controls_before_target', 'select count(*) from controls where cast(control_end_date as date)>=cast(target_event_date as date)')
        c.execute('''create table baselines as select calendar_key,index_code,horizon,target_event_date,count(*) original_n,
            count(control_car) valid_n,median(abs(control_car)) baseline,
            median(case when control_car is not null then abs(return) end) raw_baseline
            from controls group by all''')
        zero('control_baselines_and_counts_match', '''select count(*) from obs o left join baselines b
            on b.calendar_key=o.calendar_key and b.index_code=o.index_code and b.horizon=o.horizon and b.target_event_date=o.event_date
            where o.original_control_count<>coalesce(b.original_n,0) or o.model_valid_control_count<>coalesce(b.valid_n,0)
            or abs(o.adjusted_control_absolute_car_median-b.baseline)>1e-12
            or abs(o.paired_control_absolute_raw_median-b.raw_baseline)>1e-12''')
        zero('ratios_reproduce_on_paired_controls', '''select count(*) from obs where adjusted_reaction_multiple is not null and
            (model_valid_control_count<20 or car is null or beta is null or adjusted_control_absolute_car_median<=1e-12 or
            abs(adjusted_reaction_multiple-abs(car)/adjusted_control_absolute_car_median)>1e-12 or
            abs(paired_raw_reaction_multiple-abs(return)/paired_control_absolute_raw_median)>1e-12)''')
        zero('date_only_not_used_for_point_estimates', 'select count(*) from uncertain where eligible_for_point_estimate')
        zero('no_stars_or_causal_claims_published','select count(*) from profiles where stars is not null or causal_effect_identified')
        actual=c.execute('select count(*) from obs').fetchone()[0]
        expected=458*manifest['index_count']*2
        if actual!=expected:raise ValueError('Observation coverage mismatch')
        checks['coverage']={'expected':expected,'actual':actual,'passed':True}
        checks['input_snapshot_hashes_and_official_parent_markets']={'passed':True}
        result={'status':'passed','generated_at':datetime.now(KST).isoformat(),'checks':checks}
        write_json(out/'verification.json',result);print(json.dumps(result,ensure_ascii=False))


if __name__=='__main__':verify()
