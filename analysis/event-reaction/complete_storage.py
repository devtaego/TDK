"""Record successful hosted verification in the local model registry."""
from datetime import datetime
import json
import duckdb
from analyze_daily import HERE,KST,file_hash,write_json
from reaction_paths import reaction_root


def complete():
    root=reaction_root()/'storage'
    m=json.loads((root/'load-manifest.json').read_text(encoding='utf-8'))
    server=json.loads((root/'supabase-verification.json').read_text(encoding='utf-8'))
    runs=json.loads((root/'verified-model-runs.json').read_text(encoding='utf-8'))
    if server['status']!='passed' or len(runs)!=3:raise ValueError('Missing hosted verification')
    with duckdb.connect(m['local_database']) as c:
        c.execute('begin transaction')
        for r in runs:
            row=c.execute('select method from model_runs where model_run_id=?',[r['model_run_id']]).fetchone()
            method=json.loads(row[0]);method.update(storage_status='loaded_verified',storage_verified_at=r['storage_verified_at'])
            method['study_window_semantics']='Release-study window; earlier prices are used for pre-event OLS warmup'
            c.execute('update model_runs set method=? where model_run_id=?',[json.dumps(method,ensure_ascii=False),r['model_run_id']])
        c.execute('commit')
        if c.execute("select count(*) from model_runs where json_extract_string(method,'$.storage_status')='loaded_verified'").fetchone()[0]!=3:
            raise ValueError('Local completion state mismatch')
    result={'status':'loaded_verified','completed_at':datetime.now(KST).isoformat(),
        'local_database':m['local_database'],'local_counts':m['local_counts'],
        'supabase_project':'aoltrwcziuyhdhdsztbq','service_counts':m['service_counts'],
        'service_start':m['service_start'],'service_end':m['service_end'],
        'profile_basis':'five-year pooled history; all/isolated/overlapping cohorts retained separately',
        'published_operational_scores':False,'source_analysis_status':'exploratory',
        'server_verification_sha256':file_hash(root/'supabase-verification.json'),
        'local_verification_sha256':file_hash(root/'local-verification.json')}
    write_json(root/'completion.json',result)
    print(json.dumps(result,ensure_ascii=False))


if __name__=='__main__':complete()
