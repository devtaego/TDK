"""Build a document-level calendar from every archived ECOS release family.

No time is inferred from a conventional release schedule. Date-only board
records remain proxies; both same-session and next-session exposure is kept.
"""
from collections import Counter
from datetime import datetime, timedelta
import hashlib
import json
from pathlib import Path
import re
import sys

import duckdb
import pandas as pd

from analyze_daily import HERE, KST, canonical, file_hash

sys.path.insert(0, str(HERE.parent/'air-ecos'))
from analyze_daily import HERE, resolve_path

# `priority_release_times` 는 shared/ecos 에 있다 (발표 시각 파싱을 공유한다).
import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0, str(_Path(__file__).resolve().parents[2] / "shared" / "ecos"))

from priority_release_times import timestamp_matches, DATE_RE, CLOCK_RE

NAMES = {'CPI':'CPI', 'GDP':'GDP 속보', 'TRADE':'수출입 최초',
    'TRADE_FINAL':'수출입 확정', 'RATE':'기준금리', 'BOP':'국제수지',
    'PPI':'PPI', 'LABOR':'고용동향', 'INDUSTRY':'산업활동동향',
    'HOUSING':'주택가격', 'GNI':'분기 국민소득 잠정',
    'NATIONAL_ACCOUNTS':'연간 국민계정', 'TRADE_DETAIL':'수출입 상세 후속'}


def internet_embargo(text, board_day):
    """PPI's explicitly labelled internet embargo, distinct from evening print."""
    compact = re.sub(r'\s+', '', text[:2500]).replace('：', ':')
    pattern = r'단,?통신/방송/인터넷매체는'+DATE_RE+CLOCK_RE+r'이후부터취급가능'
    found = []
    for match in re.finditer(pattern, compact):
        fields = match.groupdict()
        year = int(fields['year'] or board_day.year)
        if year < 100: year += 2000
        try:
            stamp = datetime(year,int(fields['month']),int(fields['day']),
                             int(fields['hour']),int(fields['minute']),tzinfo=KST)
        except ValueError:
            continue
        if abs((stamp.date()-board_day).days)>10: continue
        found.append({'release_at_kst':stamp.isoformat(), 'time_kind':'official_internet_embargo',
                      'evidence_text':compact[match.start():match.end()]})
    return found


def board_candidates(day, calendar):
    """A date is not converted to an invented midnight publication timestamp."""
    index = int(calendar.searchsorted(pd.Timestamp(day)))
    if index >= len(calendar): return []
    if calendar[index].date() != day:
        return [index]
    return [j for j in (index,index+1) if j < len(calendar)]


def build_calendar(config, calendar):
    # 근거 자료는 저장소에 없다. AIR_EVIDENCE_ROOT 아래 ecos/ 를 본다
    # (드라이브에서 받은 analysis-data/evidence). 옛 폴더 배치에 기대지 않는다.
    base = resolve_path('${AIR_EVIDENCE_ROOT}/ecos', HERE)
    paths = {'documents':base/'official-macro/macro_documents.parquet',
             'rounds':base/'official-macro/macro_release_rounds.parquet',
             'priority':base/'release-times/priority-release-times.json'}
    hashes = {name:file_hash(path) for name,path in paths.items()}
    priority = json.loads(paths['priority'].read_text(encoding='utf-8'))['rows']
    for row in priority:
        digest = hashlib.sha256(canonical({k:v for k,v in row.items() if k!='record_hash'}).encode()).hexdigest()
        if digest != row['record_hash']: raise ValueError('Priority source hash mismatch')
    overrides = {row['document_id']:row for row in priority}
    with duckdb.connect() as c:
        documents = c.execute('select * from read_parquet(?) where extraction_status not in '
            "('superseded_attachment_selection','excluded_source_scope') order by document_id",
            [str(paths['documents'])]).df().to_dict('records')
        rounds = c.execute('select * from read_parquet(?)',[str(paths['rounds'])]).df().to_dict('records')
    by_doc = {}
    for row in rounds: by_doc.setdefault(row['document_id'],[]).append(row)
    records = []

    def add(document, doc_rounds, override=None):
        family = document['family']
        if family == 'TRADE' and {r['release_stage'] for r in doc_rounds} == {'final'}:
            family = 'TRADE_FINAL'
        day = pd.Timestamp(document['published_date']).date()
        matches = []
        stamp = None
        precision = 'date'
        time_kind = 'official_board_date_proxy'
        clock_source = None
        if override and override.get('release_at_kst'):
            stamp = datetime.fromisoformat(override['release_at_kst'])
            precision,time_kind = override['time_precision'],override['time_kind']
            clock_source = 'priority_release_times_verified_record'
            matches = override['evidence']
        else:
            matches = timestamp_matches(document.get('body_text') or '',day)
            if family == 'PPI': matches += internet_embargo(document.get('body_text') or '',day)
            unique = {m['release_at_kst'] for m in matches}
            if len(unique)==1:
                stamp = datetime.fromisoformat(next(iter(unique)))
                precision,time_kind = 'minute',matches[0]['time_kind']
                clock_source = 'existing_official_document_header'
            elif len(unique)>1:
                time_kind = 'ambiguous_header_clocks'
        release_day = stamp.date() if stamp else day
        if not config['archive_start']<=release_day.isoformat()<=config['archive_end']:
            raise ValueError('Calendar date outside fixed archive')
        possible = board_candidates(release_day,calendar)
        # All confirmed header clocks observed in this archive precede 15:00.
        # An expansion to later times must supply actual per-day close times.
        if stamp and stamp.hour<15:
            candidates = possible[:1]
            certainty = 'known_pre_close_clock'
        else:
            candidates = possible
            certainty = 'date_only_or_close_time_unresolved'
        if not candidates: raise ValueError('No market calendar coverage')
        key = 'DOC:'+document['document_id']
        records.append({'calendar_key':key, 'document_id':document['document_id'],
            'analysis_family':family, 'family_name':NAMES[family],
            'source_family':document['family'],
            'source_release_keys':json.dumps(sorted(r['release_key'] for r in doc_rounds)),
            'source_rounds':json.dumps(sorted((r['period_key'],r['release_stage']) for r in doc_rounds)),
            'source_round_count':len(doc_rounds), 'board_date':day.isoformat(),
            'release_date':release_day.isoformat(),
            'release_at_kst':stamp.isoformat() if stamp else None,
            'time_precision':precision, 'time_kind':time_kind,
            'clock_source':clock_source, 'mapping_certainty':certainty,
            'candidate_indices':json.dumps(candidates),
            'candidate_event_dates':json.dumps([calendar[i].date().isoformat() for i in candidates]),
            'earliest_event_index':candidates[0], 'latest_event_index':candidates[-1],
            'first_public_posting_proven':False,
            'is_proxy_clock':time_kind=='yonhap_first_bulletin_proxy',
            'title':document['title'], 'source_url':document['external_url'],
            'payload_hash':document['payload_hash'],
            'header_evidence':json.dumps(matches,ensure_ascii=False,default=str),
            'is_initial_four_target':family in ('CPI','GDP','TRADE','RATE'),
            'is_analysis_target':family!='TRADE_DETAIL',
            'priority_release_key':override['release_key'] if override else None})

    for doc in documents:
        if not by_doc.get(doc['document_id']): raise ValueError('Document has no release round')
        add(doc,by_doc[doc['document_id']],overrides.get(doc['document_id']))
    existing = {r['document_id'] for r in records}
    for row in priority:
        if row['document_id'] in existing: continue
        if row['family'] not in ('RATE','TRADE_DETAIL'):
            raise ValueError('Unexpected unjoined priority document')
        add({'document_id':row['document_id'],'family':row['family'],
             'published_date':row['board_date'],'body_text':'','title':row['title'],
             'external_url':row['canonical_url'],'payload_hash':row['payload_hash']},
            [{'release_key':row['release_key'],'period_key':row['period_key'],
              'release_stage':row['release_stage']}],row)
    records.sort(key=lambda r:(r['release_date'],r['calendar_key']))
    if len({r['calendar_key'] for r in records})!=len(records):
        raise ValueError('Duplicate document calendar keys')
    if len(documents)!=522 or len(records)!=563:
        raise ValueError(f'Calendar scope changed: {len(documents)} documents, {len(records)} bundles')
    info = {'source_files':[{ 'name':name,'path':str(path),'sha256':hashes[name]} for name,path in paths.items()],
        'macro_documents':len(documents),'macro_rounds_collapsed':sum(r['source_round_count'] for r in records if r['source_family'] not in ('RATE','TRADE_DETAIL')),
        'calendar_bundles':len(records), 'analysis_target_bundles':sum(r['is_analysis_target'] for r in records),
        'counts':dict(Counter(r['analysis_family'] for r in records)),
        'mapping_certainty_counts':dict(Counter(r['mapping_certainty'] for r in records)),
        'clock_counts':dict(Counter((r['analysis_family']+':'+r['time_precision']) for r in records))}
    return records,info


if __name__=='__main__':
    config=json.loads((HERE/'config.json').read_text(encoding='utf-8'))
    with duckdb.connect() as c:
        frame=c.execute('select date from read_parquet(?) order by date',
            [str(resolve_path(config['index_directory'],HERE)/'001.parquet')]).df()
    records,info=build_calendar(config,pd.DatetimeIndex(frame['date']))
    print(json.dumps(info,ensure_ascii=False,indent=2))
    for family in sorted({r['analysis_family'] for r in records}):
        rows=[r for r in records if r['analysis_family']==family]
        print(family,Counter((r['mapping_certainty'],r['release_at_kst'][11:16] if r['release_at_kst'] else None) for r in rows))
