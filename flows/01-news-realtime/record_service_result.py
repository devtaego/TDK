"""Attach a connector/SQL result to a local run without touching source content."""
import argparse
import json
from pathlib import Path

from air_news_collect import open_store


def record(run_directory, result):
    manifest_path = run_directory / 'manifest.json'
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    if result.get('run_id') != manifest['run_id']:
        raise ValueError('Service result run ID does not match the local run.')
    if result.get('status') not in ('succeeded','partially_succeeded','failed','already_applied'):
        raise ValueError('Unknown service status.')
    manifest['service_status'] = 'failed' if result['status']=='failed' else 'applied'
    manifest['service_result'] = result
    serialized = json.dumps(manifest, ensure_ascii=False, indent=2) + '\n'
    manifest_path.write_text(serialized, encoding='utf-8')
    (run_directory / 'supabase-result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    with open_store(run_directory.parent.parent/'news.duckdb') as con:
        con.execute('UPDATE runs SET manifest=? WHERE run_id=?',[serialized,manifest['run_id']])


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run',required=True,type=Path)
    parser.add_argument('--result',required=True,type=Path)
    args=parser.parse_args()
    record(args.run,json.loads(args.result.read_text(encoding='utf-8')))


if __name__=='__main__':
    main()
