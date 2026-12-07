"""Verify archived originals and the one-year publication batch without network."""
from collections import Counter
from datetime import date,datetime,timezone
import hashlib
import json
from pathlib import Path

import duckdb
from official_release_archive import HERE,ROOT
from air_paths import duckdb_path


def verify():
    batch=json.loads((ROOT/'service-batch.json').read_text(encoding='utf-8'))
    lo,hi=date.fromisoformat(batch['start']),date.fromisoformat(batch['end'])
    with duckdb.connect(str(duckdb_path("ecos.duckdb", must_exist=True)),read_only=True) as con:
        rows=con.execute("""select document_id,family,external_url,published_date,page_ref,attachment_ref
          from macro_documents where extraction_status not in ('superseded_attachment_selection','excluded_source_scope')""").fetchall()
        assert len({r[2] for r in rows})==len(rows),'Multiple active copies of an official release'
        for _,_,_,published,page,pdf in rows:
            assert date(2021,12,5)<=published<=date(2026,12,4)
            for path in [page,pdf]:
                if path:
                    p=Path(path)
                    assert p.exists() and hashlib.sha256(p.read_bytes()).hexdigest()==p.stem
        assert all(lo<=date.fromisoformat(d['published_date'])<=hi for d in batch['documents'])
        active_ids={r[0] for r in rows}
        assert all(d['local_document_id'] in active_ids for d in batch['documents'])
        local_facts=con.execute('select count(*) from macro_release_facts').fetchone()[0]
        report={
          'generated_at':datetime.now(timezone.utc).isoformat(),'status':'passed',
          'active_documents':len(rows),'families':dict(Counter(r[1] for r in rows)),
          'pdf_documents':sum(r[5] is not None for r in rows),
          'local_release_values':local_facts,'service_documents':len(batch['documents']),
          'service_rounds':sum(len(d['rounds']) for d in batch['documents']),
          'service_values':sum(len(r['facts']) for d in batch['documents'] for r in d['rounds']),
          'service_start':str(lo),'service_end':str(hi),'source_hash_checks':'passed',
          'service_window_basis':'official publication date',
          'snapshot_window_basis':'reference period end',
          'limits':[
            'Release values are extracted headline measures, not every table cell of every archived report.',
            'Original documents are their current public copies; an overwritten initial edition cannot be inferred.',
            'The 2024 benchmark report points quarterly series to ECOS; its 2022 final quarterly vintage cannot be reconstructed from the current ECOS API.',
            'Unparsed source tables remain explicit review items.',
          ]}
    (ROOT/'archive-verification.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False))


if __name__=='__main__':verify()
