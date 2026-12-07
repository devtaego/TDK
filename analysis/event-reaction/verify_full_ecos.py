"""Independent SQL verification of complete-calendar outputs and snapshots."""
from datetime import datetime
import hashlib
import json
from pathlib import Path

import duckdb
import pandas as pd

from analyze_daily import HERE, KST, write_json
from reaction_paths import reaction_root


def verify():
    out=reaction_root()/'full-ecos-v2'
    manifest=json.loads((out/'manifest.json').read_text(encoding='utf-8'))
    snapshot=out/'input_index_daily.parquet'
    if hashlib.sha256(snapshot.read_bytes()).hexdigest()!=manifest['input_price_snapshot_sha256']:
        raise ValueError('Price snapshot changed')
    with duckdb.connect() as c:
        for table,file in [('cal','full_release_calendar'),('obs','exact_clock_reactions'),
            ('uncertain','date_only_sensitivity'),('controls','matched_controls'),
            ('bundles','daily_bundle_observations'),('profiles','profiles')]:
            c.execute(f'create table {table} as select * from read_parquet(?)',[str(out/(file+'.parquet'))])
        c.execute('create table prices as select *,lag(close) over(partition by index_code order by date) previous_close, '
            'lag(cast(date as date)) over(partition by index_code order by date) previous_date from read_parquet(?)',[str(snapshot)])
        c.execute("create table sessions as select cast(date as date) date, row_number() over(order by date)-1 i from prices where index_code='001'")
        cal=c.execute('select * from cal').df().to_dict('records')
        exposures=[{'calendar_key':r['calendar_key'],'i':i,'known':r['mapping_certainty']=='known_pre_close_clock'}
                   for r in cal for i in json.loads(r['candidate_indices'])]
        c.register('exposures',pd.DataFrame(exposures))
        checks={}
        def zero(name,sql):
            count=c.execute(sql).fetchone()[0]
            checks[name]={'violations':count,'passed':count==0}
            if count: raise ValueError(f'{name}: {count} violations')
        zero('unique_calendar_documents', 'select count(*) from (select document_id,count(*) n from cal group by document_id having n<>1)')
        zero('date_only_not_given_clock', "select count(*) from cal where mapping_certainty<>'known_pre_close_clock' and release_at_kst is not null")
        zero('unique_daily_observations', 'select count(*) from (select index_code,event_date,horizon,count(*) n from bundles group by all having n<>1)')
        zero('uncertain_candidates_not_in_point_estimates', "select count(*) from obs join cal using(calendar_key) where cal.mapping_certainty<>'known_pre_close_clock'")
        zero('date_only_flagged_as_ineligible', 'select count(*) from uncertain where eligible_for_point_estimate')
        zero('returns_match_source_closes', '''select count(*) from obs o join prices p
            on p.index_code=o.index_code and cast(p.date as date)=cast(o.event_date as date)
            join prices q on q.index_code=o.index_code and cast(q.date as date)=cast(o.window_end_close_date as date)
            where abs(o.return-(q.close/p.previous_close-1))>1e-12''')
        zero('overlap_counts_from_all_calendar_exposures', '''select count(*) from obs o where
            o.definite_overlap_count<>(select count(distinct e.calendar_key) from exposures e
                where e.calendar_key<>o.calendar_key and e.known and e.i between o.event_index and o.event_index+o.horizon-1)
            or o.possible_overlap_count<>(select count(distinct e.calendar_key) from exposures e
                where e.calendar_key<>o.calendar_key and not e.known and e.i between o.event_index and o.event_index+o.horizon-1)''')
        zero('isolated_has_no_known_or_possible_overlap', 'select count(*) from obs where ecos_isolated<>(definite_overlap_count=0 and possible_overlap_count=0)')
        zero('controls_strictly_before_event', 'select count(*) from controls where cast(control_end_date as date)>=cast(target_event_date as date)')
        zero('controls_avoid_all_possible_release_sessions_and_spill', '''select count(*) from controls c
            join sessions a on a.date=cast(c.control_start_date as date)
            join sessions b on b.date=cast(c.control_end_date as date)
            where exists(select 1 from exposures e where e.i between a.i and b.i or e.i+1 between a.i and b.i)''')
        zero('controls_reproduce_source_returns', '''select count(*) from controls c join prices p
            on p.index_code=c.index_code and cast(p.date as date)=cast(c.control_start_date as date)
            join prices q on q.index_code=c.index_code and cast(q.date as date)=cast(c.control_end_date as date)
            where abs(c.return-(q.close/p.previous_close-1))>1e-12''')
        zero('baseline_and_control_counts_reproduce', '''select count(*) from obs o left join (
            select calendar_key,index_code,horizon,target_event_date,count(*) n,median(abs(return)) baseline
            from controls group by all) q on q.calendar_key=o.calendar_key and q.index_code=o.index_code
            and q.horizon=o.horizon and q.target_event_date=o.event_date
            where o.control_count<>coalesce(q.n,0) or abs(o.control_absolute_return_median-q.baseline)>1e-12''')
        zero('point_ratios_reproduce', '''select count(*) from obs where reaction_multiple is not null and
            (control_count<20 or control_absolute_return_median<=0 or abs(reaction_multiple-abs(return)/control_absolute_return_median)>1e-12)''')
        zero('no_stars_published', 'select count(*) from profiles where stars is not null')
        expected=sum(r['is_analysis_target'] and r['mapping_certainty']=='known_pre_close_clock' for r in cal)*2*2
        actual=c.execute('select count(*) from obs').fetchone()[0]
        if expected!=actual: raise ValueError('Observation coverage mismatch')
        checks['exact_observation_coverage']={'expected':expected,'actual':actual,'passed':True}
        for source in manifest['calendar']['source_files']:
            if hashlib.sha256(Path(source['path']).read_bytes()).hexdigest()!=source['sha256']:
                raise ValueError('Calendar source changed')
        checks['calendar_source_hashes']={'passed':True}
        checks['price_snapshot_hash']={'passed':True}
        result={'status':'passed','generated_at':datetime.now(KST).isoformat(),'checks':checks}
        write_json(out/'verification.json',result)
        print(json.dumps(result,ensure_ascii=False))


if __name__=='__main__': verify()
