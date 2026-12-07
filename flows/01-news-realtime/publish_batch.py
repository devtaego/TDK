"""Publish an existing live collection receipt using the CURRENT SQL template.

Requires AIR_DATABASE_URL in the process environment. Never prints the DSN.
"""
import argparse
import json
from pathlib import Path

from air_news_collect import apply_service_sql, render_service_sql
from record_service_result import record


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run',required=True,type=Path)
    parser.add_argument('--sql-only',action='store_true')
    args=parser.parse_args()
    batch=json.loads((args.run/'batch.json').read_text(encoding='utf-8'))
    sql=render_service_sql(batch)
    sql_path=args.run/'service.sql'
    sql_path.write_text(sql,encoding='utf-8')
    if args.sql_only:
        print(sql_path.resolve())
        return
    try:
        results=apply_service_sql(sql,args.run/'supabase-result.json')
    except RuntimeError:
        result_path=args.run/'supabase-result.json'
        if result_path.exists():
            stored=json.loads(result_path.read_text(encoding='utf-8'))
            if isinstance(stored,list) and len(stored)==1 and stored[0].get('status')=='failed':
                record(args.run,stored[0])
        raise
    if len(results)!=1:
        raise RuntimeError('Expected exactly one service receipt.')
    record(args.run,results[0])
    print(json.dumps(results[0],ensure_ascii=True))


if __name__=='__main__':
    try:
        main()
    except (RuntimeError,ValueError) as exc:
        raise SystemExit(str(exc)) from None
