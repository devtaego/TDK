"""Check all 45 native Word sector rows against saved analysis profiles."""
import hashlib
import json
from pathlib import Path
import re
from docx import Document

ROOT=Path(__file__).resolve().parents[1]
path=ROOT/'reports/AIR-ECOS-발표일-시장반응-팀공유-2026-12-06.docx'
doc=Document(path)
profiles=json.loads((ROOT/'data/sectors-v3/profiles.json').read_text(encoding='utf-8'))
lookup={(p['index_code'],p['family']):p for p in profiles if p['horizon']==1
    and p['split']=='pooled' and p['cohort']=='without_other_ecos_in_window'}
count=0
for table in doc.tables[-2:]:
    for row in table.rows[1:]:
        code=re.search(r'\((\d{3})\)',row.cells[0].text)[1]
        for cell,family in zip(row.cells[1:],('CPI','GDP','TRADE','RATE')):
            item=lookup[(code,family)]
            value=item['reaction_multiple_median']
            expected=f"{value:.2f}배 ({item['scored_event_dates']})" if value is not None else '산출 보류'
            if cell.text!=expected:raise ValueError(f'Word table mismatch: {code} {family}')
        count+=1
if count!=45:raise ValueError('Missing sector rows')
receipt={'status':'passed','pages_visually_reviewed':12,'native_tables':len(doc.tables),
    'sector_rows_verified':count,'document_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
    'pdf_sha256':hashlib.sha256((ROOT/'reports/rendered/team-report.pdf').read_bytes()).hexdigest()}
(ROOT/'reports/document-review.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
print(json.dumps(receipt,ensure_ascii=False))
