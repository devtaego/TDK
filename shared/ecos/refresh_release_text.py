"""Read complete archived PDFs with the local native PDF engine."""
from pathlib import Path
import sys
import json
import hashlib

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE/'.vendor'))
import pymupdf

from official_release_archive import ROOT,macro_store


def main():
    text_root=ROOT/'text';text_root.mkdir(exist_ok=True)
    with macro_store() as con:
        con.execute('''create table if not exists macro_text_extractions(
          document_id varchar primary key,engine varchar,engine_version varchar,text_ref varchar,pages integer)''')
        rows=con.execute("select document_id,attachment_ref from macro_documents where attachment_ref is not null and extraction_status<>'superseded_attachment_selection'").fetchall()
        con.execute('begin')
        for i,(did,path) in enumerate(rows,1):
            cache=text_root/(Path(path).stem+'-mupdf.txt')
            with pymupdf.open(path) as doc:
                page_count=len(doc)
                text=cache.read_text(encoding='utf-8') if cache.exists() else '\n\f\n'.join(page.get_text(sort=True) for page in doc)
            text=''.join('\ufffd' if 0xD800<=ord(c)<=0xDFFF else c for c in text)
            cache.write_text(text,encoding='utf-8')
            con.execute('update macro_documents set body_text=?,extraction_status=? where document_id=?',
              [text,'pdf_text',did])
            con.execute('insert into macro_text_extractions values(?,?,?,?,?) on conflict(document_id) do update set text_ref=excluded.text_ref,pages=excluded.pages',
              [did,'PyMuPDF',pymupdf.__version__,str(cache),page_count])
            if i%40==0:print(f'Complete PDF text: {i}/{len(rows)}',flush=True)
        con.execute('commit')
    print(json.dumps({'full_pdf_texts':len(rows),'engine':'PyMuPDF','version':pymupdf.__version__}))


if __name__=='__main__':main()
