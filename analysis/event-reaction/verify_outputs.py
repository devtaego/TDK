"""Independent SQL checks against actual source closes and saved controls."""
import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path

import duckdb

HERE = Path(__file__).resolve().parent


def verify(out):
    out = Path(out).resolve()
    manifest = json.loads((out/'manifest.json').read_text(encoding='utf-8'))
    c = duckdb.connect()
    for table, filename in [('events', 'release_inputs'), ('obs', 'event_daily_reactions'),
                            ('controls', 'matched_controls'), ('profiles', 'profiles')]:
        c.execute(f'CREATE TABLE {table} AS SELECT * FROM read_parquet(?)', [str(out/(filename+'.parquet'))])
    sources = manifest['price_sources']
    c.execute('CREATE TABLE prices AS SELECT index_code, cast(date as date) date, close, '
              'lag(close) over(partition by index_code order by date) previous_close, '
              'lag(cast(date as date)) over(partition by index_code order by date) previous_date '
              'FROM read_parquet(?)', [[s['path'] for s in sources]])
    checks = {}

    def zero(name, sql):
        n = c.execute(sql).fetchone()[0]
        checks[name] = {'violations': n, 'passed': n == 0}
        if n:
            raise ValueError(f'{name}: {n} violations')

    zero('unique_observations', '''select count(*) from (
        select release_key,index_code,horizon,count(*) n from obs group by all having n<>1)''')
    zero('correct_return_from_source_closes', '''select count(*) from obs o
        join prices p on p.index_code=o.index_code and p.date=cast(o.event_date as date)
        join prices q on q.index_code=o.index_code and q.date=cast(o.window_end_close_date as date)
        where abs(o.return - (q.close/p.previous_close-1))>1e-12
        or cast(o.window_start_close_date as date)<>p.previous_date''')
    zero('no_future_controls', '''select count(*) from controls c join obs o using(release_key,index_code,horizon)
        where cast(c.control_end_date as date)>=cast(o.event_date as date)''')
    zero('controls_same_weekday_and_calendar_span', '''select count(*) from controls c
        join obs o using(release_key,index_code,horizon)
        join prices p on p.index_code=c.index_code and p.date=cast(c.control_start_date as date)
        where dayofweek(cast(c.control_start_date as date))<>dayofweek(cast(o.event_date as date))
        or date_diff('day',p.previous_date,cast(c.control_start_date as date))<>o.previous_close_gap_calendar_days
        or date_diff('day',p.previous_date,cast(c.control_end_date as date))<>
           date_diff('day',cast(o.window_start_close_date as date),cast(o.window_end_close_date as date))''')
    zero('controls_match_source_returns', '''select count(*) from controls c
        join prices p on p.index_code=c.index_code and p.date=cast(c.control_start_date as date)
        join prices q on q.index_code=c.index_code and q.date=cast(c.control_end_date as date)
        where abs(c.return-(q.close/p.previous_close-1))>1e-12''')
    zero('controls_avoid_priority_windows', '''select count(*) from controls c join prices p
        on p.index_code=c.index_code and p.date between cast(c.control_start_date as date) and cast(c.control_end_date as date)
        where exists(select 1 from events e where cast(e.event_date as date)=p.date or
            (select min(z.date) from prices z where z.index_code=c.index_code and z.date>cast(e.event_date as date))=p.date)''')
    zero('baseline_and_counts_match_saved_controls', '''select count(*) from obs o left join (
        select release_key,index_code,horizon,count(*) n,median(abs(return)) baseline
        from controls group by all) c using(release_key,index_code,horizon)
        where o.control_count<>coalesce(c.n,0) or abs(o.control_absolute_return_median-c.baseline)>1e-12''')
    zero('measured_ratio_matches_controls', '''select count(*) from obs where reaction_multiple is not null and (
        control_count<20 or control_absolute_return_median<=0 or
        abs(reaction_multiple-abs(return)/control_absolute_return_median)>1e-12)''')
    zero('no_stars_published', 'select count(*) from profiles where stars is not null')
    zero('release_date_mapping', '''select count(*) from events e where cast(e.event_date as date)<>
        (select min(p.date) from prices p where p.index_code='001' and p.date>=cast(e.release_date as date))''')
    expected = manifest['release_count']*len(sources)*len(manifest['config']['horizons'])
    actual = c.execute('select count(*) from obs').fetchone()[0]
    if expected != actual:
        raise ValueError('Observation coverage mismatch')
    checks['observation_coverage'] = {'expected': expected, 'actual': actual, 'passed': True}
    for source in sources + [{'path': manifest['release_source_path'], 'sha256': manifest['release_source_sha256']}]:
        if hashlib.sha256(Path(source['path']).read_bytes()).hexdigest() != source['sha256']:
            raise ValueError('Source changed: '+source['path'])
    checks['source_hashes_unchanged'] = {'passed': True}
    result = {'status': 'passed', 'generated_at': datetime.now().astimezone().isoformat(),
              'observation_count': actual, 'checks': checks}
    (out/'verification.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False))


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', default=None, help='기본값: $AIR_REACTION_ROOT/pilot-v1')
    args=parser.parse_args()
    if args.output is None:
        from reaction_paths import reaction_root
        args.output=str(reaction_root()/'pilot-v1')
    verify(args.output)
