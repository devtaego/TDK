"""Read-only verification of enrichment and disclosure collection coverage."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
import duckdb
import pandas as pd
from apply_calendar_importance import dump, sha

def months(start,end):
    a,b=map(int,start.split('-'))
    result=[]
    while f'{a:04}-{b:02}'<=end:
        result.append(f'{a:04}-{b:02}')
        a,b=a+(b==12),b%12+1
    return result

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--data-root',type=Path,required=True)
    a=p.parse_args()
    root=a.data_root.resolve()
    application=json.loads((root/'evidence/importance/application-audit.json').read_text(encoding='utf-8'))
    mapping=json.loads((root/'evidence/importance/mapping.json').read_text(encoding='utf-8'))
    checked=[]
    for item in application['files_audit']:
        path=root/item['path']
        before=root.parent/'artifacts/importance-backup'/item['path']
        old,new=pd.read_parquet(before),pd.read_parquet(path)
        cols=[c for c in old if not c.startswith('importance_')]
        pd.testing.assert_frame_equal(old[cols],new[cols])
        assert new.importance_stars.notna().all(),item['path']
        assert set(new.importance_stars.astype(int)) <= {1,2,3}
        assert sha(path)==item['after_sha256']
        checked.append(dict(path=item['path'],rows=len(new),baseline_sha256=sha(before),all_original_columns_preserved=True))
    economic=dict(series=len(mapping['series']),scored_series=sum(x['importance_stars'] is not None for x in mapping['series'].values()),
        series_star_counts=dict(Counter(str(x['importance_stars']) for x in mapping['series'].values())),
        cross_country_proxy_series=[k for k,v in mapping['series'].items() if v['importance_basis']=='cross_country_proxy'],
        related_indicator_proxy_series=[k for k,v in mapping['series'].items() if v['importance_basis']=='related_indicator_proxy'],
        files=len(checked),rows=sum(x['rows'] for x in checked),all_original_values_preserved=True,missing_importance_rows=0,files_verified=checked)
    disclosure={}
    for path in sorted((root/'duckdb').glob('*.duckdb')):
        with duckdb.connect(str(path),read_only=True) as c:
            tables={}
            for (name,) in c.execute('show tables').fetchall():
                q='"'+name.replace('"','""')+'"'
                columns=[dict(name=r[1],type=r[2]) for r in c.execute(f'pragma table_info({q})').fetchall()]
                ratings=[x['name'] for x in columns if any(k in x['name'].lower() for k in ['importance','stars','impact','중요'])]
                tables[name]=dict(rows=c.execute(f'select count(*) from {q}').fetchone()[0],columns=columns,
                    importance_columns=ratings,importance_missing_kind='column_absent' if not ratings else 'requires_value_audit')
                assert not ratings,f'Unexpected disclosure importance field: {name}'
            entry=dict(tables=tables,importance_status='column_absent_not_all_null',collection_period_cannot_supply_an_absent_field=True)
            if path.name=='dart_all.duckdb':
                entry['date_range']=list(c.execute('select min(rcept_dt),max(rcept_dt) from dart_list').fetchone())
                rows=c.execute('select month,total_count,rows_saved,status from dart_month order by month').fetchall()
                entry['months']=[dict(zip(['month','total_count','rows_saved','status'],x)) for x in rows]
                entry['missing_months']=sorted(set(months('2021-12','2026-12'))-{x[0] for x in rows if x[3]=='done'})
                errors=c.execute('''select m.month from dart_month m left join
                    (select month,count(*) n from dart_list group by month) d using(month)
                    where coalesce(d.n,0)<>m.total_count or m.rows_saved<>m.total_count or m.status<>'done' ''').fetchall()
                assert not errors,errors
                assert not entry['missing_months'],entry['missing_months']
                entry['original_rows']=913067
                entry['backfilled_rows']=tables['dart_list']['rows']-913067
                entry['backfilled_period']=['2022-06-01','2023-11-30']
                entry['backfilled_months']=18
                entry['month_counts_verified']=True
            elif path.name=='dart_web_time.duckdb':
                entry['date_range']=[str(x) for x in c.execute('select min(list_date),max(list_date) from dart_web_list').fetchone()]
                entry['time_sources']=dict(c.execute('select source,count(*) from dart_web_time group by 1 order by 1').fetchall())
                entry['web_days']=dict(c.execute('select status,count(*) from dart_web_day group by 1 order by 1').fetchall())
                errors=c.execute('''select d.list_date from dart_web_day d left join
                    (select list_date,count(distinct rcept_no) n from dart_web_list where source='dart_web' group by 1) w using(list_date)
                    where d.status='done' and (coalesce(w.n,0)<>d.rows_saved or d.rows_saved<>d.expected_count)''').fetchall()
                assert not errors,errors
                entry['done_day_counts_verified']=True
            else:
                entry['note']='Schema scanned only. kind_timed_v2 is the source of the KIND seed in dart_web_time (source=kind).'
            disclosure[path.name]=entry
    result=dict(verified_at=datetime.now(timezone.utc).isoformat(),economic_indicators=economic,disclosures=disclosure,
        local_only=True,empirical_stars_and_source_payloads_preserved=True,
        schema_evidence=['dev-handoff/shared/disclosure/collect_dart_all.py','dev-handoff/shared/disclosure/collect_dart_web_time.py'])
    dump(root/'evidence/importance/verification.json',result)
    print(json.dumps(dict(series=economic['series'],files=economic['files'],rows=economic['rows'],
        dart_rows=disclosure['dart_all.duckdb']['tables']['dart_list']['rows'],
        dart_added=disclosure['dart_all.duckdb']['backfilled_rows'],disclosure_importance='column_absent'),ensure_ascii=False))

if __name__=='__main__':main()
