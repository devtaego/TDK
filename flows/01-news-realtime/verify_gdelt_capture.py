"""Reprocess a prior REAL GDELT capture twice offline; never publishes to a service."""
import argparse
from collections import Counter
import json
from pathlib import Path
import tempfile
import uuid

import air_news_collect as news


def verify(run_directory):
    batch=json.loads((run_directory/'batch.json').read_text(encoding='utf-8'))
    manifest=json.loads((run_directory/'manifest.json').read_text(encoding='utf-8'))
    if (manifest['mode']!='live_api' or manifest['status']!='succeeded'
            or batch['policy'].get('api_format')!='gdelt_doc'):
        raise ValueError('A successful, real GDELT API capture is required.')
    documents=batch['documents']
    if not documents or any(d['provider']!='gdelt_doc' or 'licensed_text' in d for d in documents):
        raise ValueError('Only captured GDELT metadata may enter this offline check.')
    decisions,identities=news.read_snapshot(news.ROOT/'official-snapshot.json')
    analyses=[news.match(d,news.extract_document(d),decisions,identities) for d in documents]
    receipts=[]
    with tempfile.TemporaryDirectory(prefix='air-gdelt-replay-') as tmp:
        root=Path(tmp)
        con=news.open_store(root/'news.duckdb')
        try:
            for attempt in range(2):
                destination=root/str(attempt)
                destination.mkdir()
                receipt=dict(run_id=str(uuid.uuid4()),mode='offline_capture_replay',
                    stream_key='offline:'+manifest['run_id'],cursor={'capture_run_id':manifest['run_id']},
                    errors=[],in_batch_duplicates=0)
                con.execute('insert into runs values (?,?,?)',[receipt['run_id'],'running',json.dumps(receipt)])
                news.save_local(con,documents,analyses,receipt,destination)
                receipts.append({k:receipt[k] for k in ('local_documents_written','local_links_written',
                                                       'local_reviews_written','duplicates')})
            if receipts[1]!=dict(local_documents_written=0,local_links_written=0,
                                  local_reviews_written=0,duplicates=len(documents)):
                raise AssertionError('Offline replay introduced duplicate documents, links or reviews.')
        finally:
            con.close()
    return dict(capture_run_id=manifest['run_id'],input_origin='previous_live_api_capture',
        live_request_sent=False,supabase_written=False,documents=len(documents),
        publisher_domains=sorted({d['publisher'] for d in documents}),
        missing_publication_time=sum(d.get('published_at') is None for d in documents),
        phases=dict(Counter(a['report_phase'] for a in analyses)),
        dispositions=dict(Counter(a['disposition'] for a in analyses)),
        review_reasons=dict(Counter(a['reason'] for a in analyses if a['disposition']=='review')),
        passes=receipts)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run',required=True,type=Path)
    parser.add_argument('--output',type=Path)
    args=parser.parse_args()
    report=verify(args.run)
    serialized=json.dumps(report,ensure_ascii=False,indent=2)+'\n'
    if args.output:
        args.output.parent.mkdir(parents=True,exist_ok=True)
        args.output.write_text(serialized,encoding='utf-8')
    print(json.dumps(report,ensure_ascii=True))


if __name__=='__main__':
    main()
