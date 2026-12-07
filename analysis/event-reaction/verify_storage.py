"""Verify the local warehouse and produce exact expected hosted checksums."""
import hashlib
import json
from pathlib import Path

import duckdb

from analyze_daily import HERE,file_hash,write_json
from reaction_paths import reaction_root


def digest(records):
    return hashlib.md5(''.join(records[key] for key in sorted(records)).encode()).hexdigest()


def verify():
    root=reaction_root()/'storage'
    m=json.loads((root/'load-manifest.json').read_text(encoding='utf-8'))
    expected=json.loads((root/'expected-record-hashes.json').read_text(encoding='utf-8'))
    checks={}
    with duckdb.connect(m['local_database'],read_only=True) as c:
        for table,count in m['local_counts'].items():
            actual=c.execute(f'select count(*) from {table}').fetchone()[0]
            if actual!=count:raise ValueError('Local table count mismatch: '+table)
            checks[table]={'rows':actual,'passed':True}
        actual_profiles={r[0]:r[1] for r in c.execute("select concat_ws('|',model_run_id,index_code,family,cast(horizon_days as varchar),cohort,split),record_hash from reaction_profiles where split='pooled'").fetchall()}
        actual_obs={r[0]:r[1] for r in c.execute("select concat_ws('|',model_run_id,calendar_key,index_code,cast(horizon_days as varchar),event_date,scenario),record_hash from reaction_observations where release_date between ? and ?",[m['service_start'],m['service_end']]).fetchall()}
        if actual_profiles!=expected['profiles'] or actual_obs!=expected['observations']:
            raise ValueError('Local projected records differ from prepared hosted records')
        duplicates=c.execute('''select count(*) from (
            select model_run_id,calendar_key,index_code,horizon_days,event_date,scenario,count(*) n
            from reaction_observations group by all having n<>1)''').fetchone()[0]
        if duplicates:raise ValueError('Duplicate local observation keys')
        if c.execute('select count(*) from reaction_profiles where stars is not null').fetchone()[0]:
            raise ValueError('Unexpected importance stars')
        wide=c.execute('select count(*) from reaction_release_responses').fetchone()[0]
        if wide!=62604:raise ValueError('Local raw/adjusted join duplicated or lost rows')
        methods=c.execute('select method,artifact_ref from model_runs').fetchall()
        for text,ref in methods:
            method=json.loads(text)
            # artifact_ref 는 'local:air-reaction/data/<버전 폴더>' (옛 배치 이름). 폴더 이름만 AIR_REACTION_ROOT 에서 찾는다.
            folder=reaction_root()/ref.removeprefix('local:').rstrip('/').split('/')[-1]
            for filename,sha in method['source_hashes'].items():
                if file_hash(folder/filename)!=sha:raise ValueError('Analysis source changed')
        checks['unique_keys_and_paired_view']={'passed':True,'paired_view_rows':wide}
        checks['prepared_record_hashes_match']={'passed':True}
        checks['original_analysis_source_hashes']={'passed':True}
    hosted={'profiles':{'rows':len(expected['profiles']),'md5':digest(expected['profiles'])},
            'observations':{'rows':len(expected['observations']),'md5':digest(expected['observations'])},
            'counts':m['service_counts'],'service_start':m['service_start'],'service_end':m['service_end'],
            'expected_batches':m['batch_count'],'expected_batch_rows':sum(b['rows'] for b in m['batches']),
            'expected_wide_view_rows':11656,'expected_core':m['existing_core_before']}
    write_json(root/'expected-server-verification.json',hosted)
    write_json(root/'local-verification.json',{'status':'passed','checks':checks,'expected_hosted':hosted})
    print(json.dumps(hosted,ensure_ascii=False))


if __name__=='__main__':verify()
