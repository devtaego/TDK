"""Independent sector snapshot, overlap, missing-history and return checks."""
from datetime import datetime
import json
import duckdb
import pandas as pd
from analyze_daily import HERE,KST,file_hash,write_json
from reaction_paths import reaction_root


def verify():
    out=reaction_root()/'sectors-v3';market=reaction_root()/'full-ecos-v2'
    m=json.loads((out/'manifest.json').read_text(encoding='utf-8'))
    if file_hash(out/'input_sector_indices.parquet')!=m['price_snapshot_sha256']:
        raise ValueError('Sector snapshot hash mismatch')
    with duckdb.connect() as c:
        for name,file in [('obs','exact_clock_reactions'),('controls','matched_controls'),('profiles','profiles'),('bundles','daily_bundle_observations')]:
            c.execute(f'create table {name} as select * from read_parquet(?)',[str(out/(file+'.parquet'))])
        c.execute('create table prices as select *,lag(close) over(partition by index_code order by date) previous_close from read_parquet(?)',[str(out/'input_sector_indices.parquet')])
        c.execute("create table sessions as select cast(date as date) date,row_number() over(order by date)-1 i from read_parquet(?) where index_code='001'",[str(market/'input_index_daily.parquet')])
        cal=c.execute('select * from read_parquet(?)',[str(market/'full_release_calendar.parquet')]).df().to_dict('records')
        exposure=[{'calendar_key':r['calendar_key'],'i':i,'known':r['mapping_certainty']=='known_pre_close_clock'} for r in cal for i in json.loads(r['candidate_indices'])]
        c.register('exposures',pd.DataFrame(exposure));checks={}
        def zero(name,sql):
            n=c.execute(sql).fetchone()[0];checks[name]={'violations':n,'passed':n==0}
            if n:raise ValueError(f'{name}: {n} violations')
        zero('unique_daily_observations','select count(*) from (select index_code,event_date,horizon,count(*) n from bundles group by all having n<>1)')
        zero('returns_match_source_closes', '''select count(*) from obs o left join prices p
            on p.index_code=o.index_code and cast(p.date as date)=cast(o.event_date as date)
            left join prices q on q.index_code=o.index_code and cast(q.date as date)=cast(o.window_end_close_date as date)
            where o.return is not null and (p.previous_close is null or q.close is null or abs(o.return-(q.close/p.previous_close-1))>1e-12)''')
        zero('missing_prices_never_scored', 'select count(*) from obs where return is null and reaction_multiple is not null')
        zero('full_calendar_overlap_counts', '''select count(*) from obs o where
            definite_overlap_count<>(select count(distinct e.calendar_key) from exposures e where e.known and e.calendar_key<>o.calendar_key and e.i between o.event_index and o.event_index+o.horizon-1)
            or possible_overlap_count<>(select count(distinct e.calendar_key) from exposures e where not e.known and e.calendar_key<>o.calendar_key and e.i between o.event_index and o.event_index+o.horizon-1)''')
        zero('controls_before_target','select count(*) from controls where cast(control_end_date as date)>=cast(target_event_date as date)')
        zero('controls_avoid_all_releases', '''select count(*) from (select distinct control_start_date,control_end_date from controls) c
            join sessions a on a.date=cast(c.control_start_date as date) join sessions b on b.date=cast(c.control_end_date as date)
            where exists(select 1 from exposures e where e.i between a.i and b.i or e.i+1 between a.i and b.i)''')
        zero('controls_reproduce_source_returns', '''select count(*) from controls c left join prices p
            on p.index_code=c.index_code and cast(p.date as date)=cast(c.control_start_date as date)
            left join prices q on q.index_code=c.index_code and cast(q.date as date)=cast(c.control_end_date as date)
            where p.previous_close is null or q.close is null or abs(c.return-(q.close/p.previous_close-1))>1e-12''')
        zero('ratio_baselines_reproduce', '''select count(*) from obs o left join (select calendar_key,index_code,horizon,target_event_date,count(*) n,median(abs(return)) b from controls group by all) x
            on x.calendar_key=o.calendar_key and x.index_code=o.index_code and x.horizon=o.horizon and x.target_event_date=o.event_date
            where control_count<>coalesce(x.n,0) or abs(control_absolute_return_median-x.b)>1e-12 or
            (reaction_multiple is not null and (control_count<20 or abs(reaction_multiple-abs(o.return)/x.b)>1e-12))''')
        zero('no_stars_published','select count(*) from profiles where stars is not null')
        names=json.loads((HERE/'sector_names.json').read_text(encoding='utf-8'))
        for source in m['sources']:
            if names.get(source['code'])!=source['name']:raise ValueError('Name mismatch')
            stored=c.execute('select count(*),min(cast(date as date)),max(cast(date as date)) from prices where index_code=?',[source['code']]).fetchone()
            if stored!=(source['rows'],pd.Timestamp(source['min_date']).date(),pd.Timestamp(source['max_date']).date()):
                raise ValueError('Snapshot history changed')
        checks['official_names_and_actual_history']={'passed':True,'index_count':len(m['sources'])}
        expected=sum(r['is_analysis_target'] and r['mapping_certainty']=='known_pre_close_clock' for r in cal)*len(m['sources'])*2
        actual=c.execute('select count(*) from obs').fetchone()[0]
        if expected!=actual:raise ValueError('Missing sector observation records')
        checks['observation_coverage']={'passed':True,'expected':expected,'actual':actual}
        result={'status':'passed','generated_at':datetime.now(KST).isoformat(),'checks':checks}
        write_json(out/'verification.json',result);print(json.dumps(result,ensure_ascii=False))


if __name__=='__main__':verify()
