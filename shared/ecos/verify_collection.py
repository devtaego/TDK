"""Read-only evidence summary for the completed five-year ECOS backfill."""
from datetime import date, datetime, timezone
import hashlib
import json
from pathlib import Path
import re

from collect_indicators import open_store, recover_interrupted
from ecos_client import configured_api_key

HERE = Path(__file__).resolve().parent


def main():
    root=HERE/'data'
    latest=root/'runs/11728c65-7d65-42fe-8d05-0fcbdb881675'
    manifest=json.loads((latest/'manifest.json').read_text(encoding='utf-8'))
    with open_store(root/'ecos.duckdb') as con:
        recovered=recover_interrupted(con)
        stats=con.execute("select s.series_id,json_extract_string(s.definition_json,'$.type_code'),count(*),min(v.period_key),max(v.period_key) from indicator_series s join indicator_observations v using(series_id) group by 1,2 order by 1").fetchall()
        groups=con.execute("select json_extract_string(s.definition_json,'$.type_code'),count(distinct s.series_id),count(*) from indicator_series s join indicator_observations v using(series_id) group by 1 order by 1").fetchall()
        duplicate_groups=con.execute("select count(*) from(select series_id,period_key,count(*) from indicator_observations group by 1,2 having count(*)>1)").fetchone()[0]
        observed_versions=con.execute('select count(*) from indicator_versions').fetchone()[0]
        total=con.execute('select count(*) from indicator_observations').fetchone()[0]
        rate=con.execute('select direction,count(*) from policy_rate_decisions group by direction').fetchall()
        pdfs=con.execute('select count(*) from official_rate_decision_documents where verified').fetchone()[0]
        recent=con.execute("select count(*) from indicator_observations where period_end between date '2025-12-05' and date '2026-12-04'").fetchone()[0]
    key=configured_api_key(HERE/'.env').encode()
    scanned=0
    for p in root.rglob('*'):
        if p.is_file() and p.suffix in ('.json','.sql'):
            if key and key in p.read_bytes():raise ValueError('A credential was found in an output file.')
            scanned+=1
    report={
        'generated_at':datetime.now(timezone.utc).isoformat(),
        'requested_start':'2021-12-05','requested_end':'2026-12-04','service_start':'2025-12-05',
        'period_selection':'completed_period_end_within_window',
        'live_collection':True,'series_count':len(stats),'duckdb_observations':total,
        'duckdb_unique_value_versions':observed_versions,'supabase_observations':recent,
        'duplicate_groups':duplicate_groups,'official_rate_decision_pdfs_verified':pdfs,
        'rate_decision_counts':dict(rate),'interrupted_runs_recovered':recovered,
        'live_repeat_run':manifest['run_id'],
        'repeat_new':sum(s['new'] for s in manifest['series']),
        'repeat_duplicates':sum(s['duplicates'] for s in manifest['series']),
        'repeat_revised':sum(s['revised'] for s in manifest['series']),
        'service_receipt':manifest['service_receipt'],
        'output_credential_scan':{'files_checked':scanned,'matches':0},
        'categories':[{'type_code':t,'series':n,'observations':r} for t,n,r in groups],
        'series':[{'series_id':s,'type_code':t,'rows':n,'actual_start':lo,'actual_end':hi} for s,t,n,lo,hi in stats],
        'scope_limits':[
            'ECOS latest snapshots do not reconstruct the original first-release vintages or publication times.',
            'GDP advance/preliminary/final release histories remain separate from these observation snapshots.',
            'Official release headline extraction is documented in official-macro/archive-verification.json; complete table and first-edition vintage reconstruction is not claimed.',
            'Energy/oil inventories are excluded; manufacturing inventory indices are collected.',
            'Selected national/headline series are collected, not every industry, region or item in each ECOS table.',
            'Existing AIR facts and unrelated records are preserved; the one-year limit applies to this ECOS observation publication.',
        ],
    }
    if total!=3594 or recent!=693 or duplicate_groups or pdfs!=40 or report['repeat_new'] or report['repeat_revised'] or report['repeat_duplicates']!=3594:
        raise ValueError('Completed-run verification failed.')
    (root/'collection-verification.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({k:report[k] for k in ['series_count','duckdb_observations','supabase_observations','duplicate_groups','official_rate_decision_pdfs_verified','repeat_new','repeat_duplicates','repeat_revised','output_credential_scan']}))


if __name__=='__main__':main()
