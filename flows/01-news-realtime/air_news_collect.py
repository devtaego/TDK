"""AIR approved RSS/API ingestion, conservative rule extraction and replayable SQL.

No ECOS credential access. No article-page requests. Fixtures cannot be published.
"""
from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from email.utils import parsedate_to_datetime
import hashlib
import html
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import sys
import time
import uuid
import xml.etree.ElementTree as ET
import newstore_api
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import duckdb
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

ROOT = Path(__file__).resolve().parent
RULE = 'bok-rate-rules-v4'
TYPE = 'MONETARY_POLICY.RATE_DECISION'
KST = timezone(timedelta(hours=9))


class SourceRequestError(RuntimeError):
    """A useful source failure category without URLs, response bodies or secrets."""
    def __init__(self, code):
        self.error_code = code
        super().__init__(f'Source request failed ({code}); no response content or credentials logged.')


def source_request_error(exc):
    for kind, code in (
        (requests.exceptions.ProxyError, 'SOURCE_PROXY_ERROR'),
        (requests.exceptions.SSLError, 'SOURCE_TLS_ERROR'),
        (requests.Timeout, 'SOURCE_TIMEOUT'),
        (requests.ConnectionError, 'SOURCE_CONNECTION_ERROR'),
        (requests.HTTPError, 'SOURCE_HTTP_ERROR'),
    ):
        if isinstance(exc, kind):
            return SourceRequestError(code)
    return SourceRequestError('SOURCE_REQUEST_ERROR')


def retry_after_seconds(value, now=None):
    """Honor standard Retry-After without retaining an untrusted header value."""
    now = time.time() if now is None else now
    if value and re.fullmatch(r'\d{1,10}', value.strip()):
        return max(6, int(value.strip()))
    try:
        target = parsedate_to_datetime(value).timestamp()
        return max(6, int(target - now) + 1)
    except (TypeError, ValueError, OverflowError, AttributeError):
        return 60


def utcnow():
    return datetime.now(timezone.utc).isoformat()


def stable_hash(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(',', ':')).encode()).hexdigest()


def normalize_url(value):
    parts = urlsplit(html.unescape(value.strip()))
    if parts.scheme not in ('https', 'http') or not parts.hostname or parts.username or parts.password:
        raise ValueError('Invalid public article URL.')
    host = parts.hostname.lower()
    pairs = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
             if not k.lower().startswith('utm_') and k.lower() not in ('fbclid', 'gclid')]
    if host in ('bok.or.kr', 'www.bok.or.kr'):
        host = 'www.bok.or.kr'
        ids = [v for k, v in pairs if k == 'nttId']
        if ids:
            if len(ids) != 1 or not ids[0].isdigit():
                raise ValueError('Invalid BOK article ID.')
            # nttId is the identity; menu/search/pagination parameters are navigation.
            return f'https://{host}/portal/bbs/P0000559/view.do?nttId={ids[0]}'
    netloc = host + (f':{parts.port}' if parts.port else '')
    return urlunsplit((parts.scheme.lower(), netloc, parts.path or '/', urlencode(sorted(pairs)), ''))


def parse_xml(payload):
    if len(payload) > 8_000_000 or re.search(br'<!\s*(DOCTYPE|ENTITY)', payload, re.I):
        raise ValueError('Oversized or unsafe RSS XML.')
    # Accept UTF-8 and legacy CP949 feeds without replacement characters.
    for encoding in ('utf-8-sig', 'cp949'):
        try:
            return ET.fromstring(payload.decode(encoding)), encoding
        except UnicodeDecodeError:
            continue
    raise ValueError('RSS encoding is neither UTF-8 nor CP949.')


def rss_metadata(payload, policy, observed_at):
    root, encoding = parse_xml(payload)
    if root.tag != 'rss' or root.find('channel') is None:
        raise ValueError('Expected an RSS 2.0 channel.')
    documents, errors = [], []
    items = root.findall('./channel/item')
    for position, item in enumerate(items):
        try:
            title = html.unescape(item.findtext('title') or '').strip()
            url = normalize_url(item.findtext('link') or '')
            if not title:
                raise ValueError('RSS item has no title.')
            published = parsedate_to_datetime(item.findtext('pubDate') or '')
            if published.tzinfo is None:
                raise ValueError('RSS publication time needs a timezone.')
            published = published.astimezone(timezone.utc)
            if published > datetime.fromisoformat(observed_at) + timedelta(minutes=5):
                raise ValueError('RSS publication time is in the future.')
            if policy['source_code'] == 'bok_policy_rss':
                if urlsplit(url).hostname != 'www.bok.or.kr':
                    raise ValueError('Official RSS linked outside BOK.')
                external_id = dict(parse_qsl(urlsplit(url).query))['nttId']
                if not re.fullmatch(r'통화정책방향\s*\(\d{4}\.\s*\d{1,2}\.\s*\d{1,2}\.?\)', title):
                    continue  # Do not ingest minutes/speeches as rate decisions.
            else:
                external_id = url  # Preserve publisher-specific URLs, even for the same decision.
            doc = dict(provider=policy['provider'], publisher=policy['publisher'],
                       source_kind=policy['source_kind'], external_id=external_id,
                       canonical_url=url, title=title, published_at=published.isoformat(),
                       published_date=str(published.astimezone(KST).date()),
                       time_precision='second', observed_at=observed_at)
            doc['payload_hash'] = stable_hash({k: doc[k] for k in
                                               ('title', 'canonical_url', 'published_at')})
            documents.append(doc)
        except (ValueError, KeyError, TypeError, OverflowError):
            errors.append(dict(error_code='INVALID_RSS_ITEM',
                               error_message=f'Invalid RSS metadata at item {position + 1}.',
                               retryable=False))
    if not items:
        raise ValueError('RSS feed contains no items.')
    return documents, errors, dict(feed_items=len(items), encoding=encoding,
                                 response_sha256=hashlib.sha256(payload).hexdigest())


def gdelt_metadata(payload, policy, observed_at):
    """The DOC API's seendate is discovery time, never publisher publication time."""
    if len(payload)>8_000_000:
        raise ValueError('Oversized GDELT metadata response.')
    try:
        data=json.loads(payload)
    except (ValueError,UnicodeError):
        raise RuntimeError('GDELT returned a non-JSON response. Check API query syntax or availability; no article content was saved.') from None
    if not isinstance(data,dict) or not isinstance(data.get('articles'),list):
        raise RuntimeError('GDELT did not return an articles list.')
    documents,errors=[],[]
    for position,item in enumerate(data['articles']):
        try:
            title=html.unescape(item['title']).strip()
            url=normalize_url(item['url'])
            domain=urlsplit(url).hostname
            if not title or domain.endswith('bok.or.kr'):
                continue
            seen=datetime.strptime(item['seendate'],'%Y%m%dT%H%M%SZ').replace(tzinfo=timezone.utc)
            if seen>datetime.fromisoformat(observed_at)+timedelta(minutes=5):
                raise ValueError('GDELT source observation time is in the future.')
            doc=dict(provider=policy['provider'],publisher=domain,source_kind='news',external_id=url,
                     canonical_url=url,title=title,published_at=None,published_date=None,
                     time_precision='unknown',source_timezone=None,observed_at=observed_at,
                     source_seen_at=seen.isoformat(),publication_time_basis='not_provided_by_api',
                     language=item.get('language'),source_country=item.get('sourcecountry'),
                     metadata_attribution=policy['attribution'])
            # Reindexing the same article later does not create a new content version.
            doc['payload_hash']=stable_hash(dict(title=title,canonical_url=url,published_at=None))
            documents.append(doc)
        except (ValueError,KeyError,TypeError,AttributeError):
            errors.append(dict(error_code='INVALID_GDELT_ITEM',error_message=f'Invalid GDELT metadata at item {position+1}.',retryable=False))
    return documents,errors,dict(feed_items=len(data['articles']),encoding='utf-8',
                                response_sha256=hashlib.sha256(payload).hexdigest())


def wordpress_metadata(payload, policy, observed_at):
    """Publisher API metadata; date_gmt is publication, modified_gmt is not."""
    if len(payload)>8_000_000:
        raise ValueError('Oversized publisher API metadata response.')
    try:
        rows=json.loads(payload)
    except (ValueError,UnicodeError):
        raise RuntimeError('Publisher API returned non-JSON data.') from None
    if not isinstance(rows,list):
        raise RuntimeError('Publisher API did not return a posts list.')
    documents,errors=[],[]
    for position,row in enumerate(rows):
        try:
            title=html.unescape(re.sub(r'<[^>]*>',' ',row['title']['rendered'])).strip()
            title=re.sub(r'\s+',' ',title)
            url=normalize_url(row['link'])
            if not title or urlsplit(url).hostname not in ('newscham.net','www.newscham.net'):
                raise ValueError('Publisher metadata identity mismatch.')
            external_id=str(row['id'])
            if not external_id.isdigit() or int(external_id)<=0:
                raise ValueError('Invalid publisher article ID.')
            published=datetime.fromisoformat(row['date_gmt'])
            if published.tzinfo is None:
                published=published.replace(tzinfo=timezone.utc)
            published=published.astimezone(timezone.utc)
            if published>datetime.fromisoformat(observed_at)+timedelta(minutes=5):
                raise ValueError('Publisher publication timestamp is in the future.')
            doc=dict(provider=policy['provider'],publisher=policy['publisher'],source_kind='news',external_id=external_id,
                     canonical_url=url,title=title,published_at=published.isoformat(),
                     published_date=str(published.astimezone(KST).date()),time_precision='second',
                     source_timezone='UTC',observed_at=observed_at,
                     publication_time_basis='publisher_api_date_gmt',source_modified_at=row.get('modified_gmt'),
                     metadata_attribution=policy['attribution'],license_name=policy.get('license_name'),
                     license_url=policy.get('license_url'),project_use_scope=policy.get('project_use_scope'))
            if policy.get('storage_scope')=='licensed_text_parquet':
                raw_text=row.get('content',{}).get('rendered','')
                if re.search(r'무단\s*(?:전재|복제)|재배포\s*금지|all rights reserved',raw_text,re.I):
                    doc['rights_review_required']=True
                else:
                    parser=ArticleTextParser()
                    parser.feed(raw_text)
                    doc['licensed_text']=parser.text()[:80000]
                    doc['author_id']=row.get('author')
            doc['payload_hash']=stable_hash({k:doc[k] for k in ('title','canonical_url','published_at')})
            if doc.get('licensed_text'):
                doc['payload_hash']=stable_hash(dict(metadata_hash=doc['payload_hash'],text_hash=hashlib.sha256(doc['licensed_text'].encode()).hexdigest()))
            documents.append(doc)
        except (ValueError,KeyError,TypeError,AttributeError):
            errors.append(dict(error_code='INVALID_PUBLISHER_API_ITEM',error_message=f'Invalid publisher API metadata at item {position+1}.',retryable=False))
    return documents,errors,dict(feed_items=len(rows),encoding='utf-8',response_sha256=hashlib.sha256(payload).hexdigest())


class ArticleTextParser(HTMLParser):
    """Plain publisher text; no scripts, images, captions or quoted third-party blocks."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts=[]
        self.skip=[]

    def handle_starttag(self,tag,attrs):
        excluded=('script','style','blockquote','figure','figcaption','aside')
        if self.skip:
            if tag not in ('img','br','hr','meta','link','input','source'):
                self.skip.append(tag)
        elif tag in excluded:
            self.skip.append(tag)
        elif tag in ('p','div','br','li','h1','h2','h3','h4'):
            self.parts.append('\n')

    def handle_endtag(self,tag):
        if self.skip:
            if tag==self.skip[-1]:
                self.skip.pop()
        elif tag in ('p','div','li','h1','h2','h3','h4'):
            self.parts.append('\n')

    def handle_data(self,data):
        if not self.skip:
            self.parts.append(data)

    def text(self):
        return '\n'.join(re.sub(r'\s+',' ',line).strip() for line in ''.join(self.parts).splitlines() if line.strip())


def classify(doc):
    # Some indexes tokenize decimals as "3 . 25 %". Normalize for analysis
    # while retaining the provider's original title unchanged in the document.
    title = re.sub(r'(?<=\d)\s*\.\s*(?=\d)', '.', doc['title'])
    result = dict(type_code=None, institution=None, decision_date=None,
                  direction=None, rate_pct=None, report_phase='unknown',
                  date_basis=None, direction_basis='title', rule_version=RULE)
    official = doc['provider'] == 'bok_policy_release' and doc['source_kind'] == 'official_release'
    subject = bool(re.search(r"한국은행|한은|금통위|금융통화위원회|Bank of Korea|\bBOK\b|South Korea(?:n)?(?:'s)? central bank|Korea's central bank", title, re.I))
    if not (subject or official) or not re.search(r'금리|통화정책방향|(?:base|interest|key|policy|benchmark) rates?|\brate\b', title, re.I):
        return result
    result.update(type_code=TYPE, institution='KR:BOK')
    if re.search(r'연준|\bFed\b|\bECB\b|일본은행|영란은행|중국인민은행', title, re.I):
        result.update(institution='ambiguous', report_phase='mixed')
        return result
    # Choose the report phase BEFORE extracting direction: a forecast is never a decision.
    actual = re.search(r'(?:기준금리|금리)[^!?]{0,35}(?:동결|인상|인하)(?:\s*(?:결정|했다|하기로|단행))?', title)
    forecast = re.search(r'전망|예상|가능성|관측|할까|할 듯|유력|내일|앞두|예정|forecast|expected|likely|may |could |set to |seen |\?', title, re.I)
    commentary = re.search(r'해설|분석|배경|의미|여파|영향|왜|이후|후폭풍|commentary|analysis', title, re.I)
    if official and re.fullmatch(r'통화정책방향\s*\(.*\)', title):
        phase = 'decision_report'
    elif forecast:
        phase = 'pre_announcement_forecast' if not actual or not re.search(r'결정|했다|단행', title) else 'mixed'
    elif commentary:
        phase = 'post_announcement_commentary'
    elif actual or re.search(r'\b(holds?|cuts?|raises?|hikes?|keeps?|leaves?|maintains?)\b', title, re.I):
        phase = 'decision_report'
    else:
        phase = 'unknown'
    result['report_phase'] = phase
    dates = set()
    for year, month, day in re.findall(r'(20\d{2})[.년/-]\s*(\d{1,2})[.월/-]\s*(\d{1,2})(?:일)?', title):
        try:
            dates.add(str(date(int(year), int(month), int(day))))
        except ValueError:
            result['date_basis'] = 'invalid_explicit_date'
            return result
    if len(dates) == 1:
        result['decision_date'] = dates.pop()
        result['date_basis'] = 'explicit_title_date'
    elif len(dates) > 1:
        result['date_basis'] = 'multiple_explicit_dates'
    # Only an explicit same-day marker may use publication day. No nearest-meeting inference.
    elif phase == 'decision_report' and re.search(r'오늘|금일|\btoday\b', title, re.I):
        if doc.get('published_date'):
            result['decision_date'] = doc['published_date']
            result['date_basis'] = 'explicit_today'
    if phase in ('decision_report', 'post_announcement_commentary'):
        directions = {direction for pattern, direction in
                      [(r'동결|유지|\bholds?\b|unchanged|steady|on hold', 'hold'), (r'인상|상향|\b(?:raises?|hikes?)\b', 'hike'),
                       (r'인하|하향|\bcuts?\b', 'cut')] if re.search(pattern, title, re.I)}
        if len(directions) == 1:
            result['direction'] = directions.pop()
        # A title mentioning a prior rate as well as a new rate needs review.
        rates = set(re.findall(r'(?<![\d.])(\d+(?:\.\d+)?)\s*%(?!\s*[pP포])', title))
        if len(rates) == 1:
            result['rate_pct'] = str(Decimal(rates.pop()))
    return result


def extract_document(doc):
    """Use licensed publisher text only when the source policy retained it.

    A body sentence can be context evidence even if the headline is about another
    topic. It never becomes a first report or changes the official rate facts.
    """
    headline=classify(doc)
    if not doc.get('licensed_text') or doc.get('rights_review_required'):
        return headline
    text=doc['licensed_text']
    if not re.search(r'한국은행|금융통화위원회|금통위',text) or not re.search(r'기준금리|정책금리',text):
        return headline
    if headline['type_code'] is None:
        headline.update(type_code=TYPE,institution='KR:BOK',report_phase='unknown')
    if headline['report_phase'] in ('pre_announcement_forecast','mixed'):
        return headline
    candidates=[]
    published_day=date.fromisoformat(doc['published_date'])
    sentences=re.split(r'(?<!\d)[.!?](?!\d)|\n+',text)
    for sentence in sentences:
        sentence=re.sub(r'(?<=\d)\s*\.\s*(?=\d)', '.', sentence.strip())
        anchor=re.search(r'(?:한국은행|금융통화위원회|금통위).{0,60}?(?:기준금리|정책금리)',sentence)
        if not anchor:
            continue
        evidence=sentence[max(0,anchor.start()-20):]
        if re.search(r'전망|예상|할 가능성|예정|해야 한다|할 것이다|만약|경우',evidence):
            continue
        directions={direction for pattern,direction in [
            (r'올렸다|올린 날|인상했다|인상하기로|상향 조정했다','hike'),
            (r'내렸다|낮췄다|인하했다|인하하기로','cut'),
            (r'묶었다|동결했다|동결하기로|유지하기로','hold')]
            if re.search(pattern,evidence)}
        if len(directions)!=1:
            continue
        explicit=set()
        for year,month,day in re.findall(r'(20\d{2})[.년/-]\s*(\d{1,2})[.월/-]\s*(\d{1,2})(?:일)?',evidence):
            try:
                explicit.add(date(int(year),int(month),int(day)))
            except ValueError:
                pass
        basis='explicit_body_date'
        if not explicit:
            # Day must be explicitly stated, within the publication month, and
            # not be preceded by "지난달" or a relative-week reference.
            if re.search(r'지난달|지난주',evidence):
                continue
            days=set(re.findall(r'(?<!\d)(\d{1,2})일',evidence))
            if len(days)==1:
                try:
                    candidate=date(published_day.year,published_day.month,int(days.pop()))
                except ValueError:
                    continue
                if not 0<=(published_day-candidate).days<=7:
                    continue
                explicit.add(candidate)
                basis='explicit_body_day_publication_month'
            elif re.search(r'오늘|금일',evidence):
                explicit.add(published_day)
                basis='explicit_body_today'
        if len(explicit)!=1:
            continue
        decision_day=explicit.pop()
        rates=set(re.findall(r'(?<![\d.])(\d+(?:\.\d+)?)\s*%\s*(?:로|에(?!서))',evidence))
        rate=str(Decimal(rates.pop())) if len(rates)==1 else None
        candidates.append(dict(day=str(decision_day),direction=directions.pop(),rate=rate,basis=basis,
                               sentence_hash=hashlib.sha256(sentence.encode()).hexdigest()))
    unique={(c['day'],c['direction'],c['rate']):c for c in candidates}
    if len(unique)==1:
        candidate=next(iter(unique.values()))
        headline.update(type_code=TYPE,institution='KR:BOK',decision_date=candidate['day'],direction=candidate['direction'],
                        rate_pct=candidate['rate'],report_phase='post_announcement_commentary',
                        date_basis=candidate['basis'],direction_basis='licensed_publisher_text',
                        extraction_sentence_sha256=candidate['sentence_hash'])
    elif len(unique)>1:
        headline.update(decision_date=None,direction=None,report_phase='mixed',date_basis='multiple_body_decisions')
    return headline


def match(doc, extraction, decisions, identities):
    result = dict(extraction, case_key=None, event_version_id=None, reason=None,
                  match_basis=None, disposition='review')
    day = extraction['decision_date']
    candidates = [d for d in decisions if d['decision_date'] == day]
    if extraction['type_code'] != TYPE:
        result.update(disposition='ignored', reason='NOT_BOK_RATE_DECISION')
        return result
    if extraction['report_phase'] in ('pre_announcement_forecast', 'mixed'):
        result['reason'] = 'FORECAST_OR_MIXED_REPORT'
        return result
    if doc.get('published_date') is None:
        result['reason'] = 'PUBLICATION_TIME_UNAVAILABLE'
        return result
    if not day or len(candidates) != 1:
        result['reason'] = 'AMBIGUOUS_DATE' if not day else 'NO_UNIQUE_OFFICIAL_EVENT'
        return result
    candidate = candidates[0]
    result.update(case_key=candidate['case_key'], event_version_id=candidate.get('event_version_id'))
    direction = extraction['direction']
    identity = [i for i in identities if i['provider'] == doc['provider'] and
                i['external_id'] == doc['external_id'] and i['case_key'] == candidate['case_key'] and
                normalize_url(i['canonical_url']) == doc['canonical_url']]
    if (direction is None and len(identity) == 1 and doc['source_kind'] == 'official_release'
            and extraction['report_phase'] == 'decision_report'):
        # Not a title extraction: an already accepted official-document identity.
        direction = candidate['direction']
        result.update(direction=direction, direction_basis='existing_official_evidence',
                      match_basis='accepted_official_document_identity')
    elif direction is None:
        result['reason'] = 'DIRECTION_NOT_IN_METADATA'
        return result
    if direction != candidate['direction']:
        result['reason'] = 'OFFICIAL_DIRECTION_CONFLICT'
        return result
    if extraction['rate_pct'] is not None and Decimal(extraction['rate_pct']) != Decimal(str(candidate['actual_rate_pct'])):
        result['reason'] = 'OFFICIAL_RATE_CONFLICT'
        return result
    published_day = date.fromisoformat(doc['published_date'])
    decision_day = date.fromisoformat(day)
    if (extraction['report_phase'] == 'decision_report' and published_day != decision_day) or published_day < decision_day:
        result['reason'] = 'PUBLICATION_DATE_CONFLICT'
        return result
    result.update(disposition='linked', match_basis=result['match_basis'] or 'date_direction_official_facts')
    return result


def read_snapshot(path):
    snapshot = json.loads(path.read_text(encoding='utf-8-sig'))
    return snapshot['decisions'], snapshot.get('official_identities', [])


def open_store(path):
    con = duckdb.connect(str(path))
    con.execute('''CREATE TABLE IF NOT EXISTS documents (
        provider VARCHAR, external_id VARCHAR, payload_hash VARCHAR, metadata JSON,
        PRIMARY KEY(provider, external_id, payload_hash));
        CREATE TABLE IF NOT EXISTS analyses (
        provider VARCHAR, external_id VARCHAR, payload_hash VARCHAR, rule_version VARCHAR, analysis JSON,
        PRIMARY KEY(provider, external_id, payload_hash, rule_version));
        CREATE TABLE IF NOT EXISTS runs (run_id VARCHAR PRIMARY KEY, status VARCHAR, manifest JSON);
        CREATE TABLE IF NOT EXISTS errors (run_id VARCHAR, error JSON);
        CREATE TABLE IF NOT EXISTS checkpoints (stream_key VARCHAR PRIMARY KEY, run_id VARCHAR, cursor JSON);
        CREATE TABLE IF NOT EXISTS request_limits (source_code VARCHAR PRIMARY KEY, last_requested_epoch DOUBLE);
        CREATE TABLE IF NOT EXISTS links (provider VARCHAR, external_id VARCHAR, payload_hash VARCHAR,
        case_key VARCHAR, PRIMARY KEY(provider, external_id, payload_hash, case_key));
        CREATE TABLE IF NOT EXISTS reviews (provider VARCHAR, external_id VARCHAR, payload_hash VARCHAR,
        candidate_key VARCHAR, reason VARCHAR,
        PRIMARY KEY(provider, external_id, payload_hash, candidate_key, reason));''')
    con.execute('ALTER TABLE request_limits ADD COLUMN IF NOT EXISTS blocked_until_epoch DOUBLE DEFAULT 0')
    return con


def save_local(con, documents, analyses, manifest, destination):
    before = dict(zip(('documents', 'links', 'reviews'),
                      [con.execute(f'SELECT count(*) FROM {t}').fetchone()[0]
                       for t in ('documents', 'links', 'reviews')]))
    con.execute('BEGIN')
    try:
        for doc, analysis in zip(documents, analyses):
            key = [doc[k] for k in ('provider', 'external_id', 'payload_hash')]
            con.execute('INSERT INTO documents VALUES (?, ?, ?, ?) ON CONFLICT DO NOTHING', key + [json.dumps(doc, ensure_ascii=False)])
            con.execute('INSERT INTO analyses VALUES (?, ?, ?, ?, ?) ON CONFLICT DO UPDATE SET analysis=excluded.analysis',
                        key + [RULE, json.dumps(analysis, ensure_ascii=False)])
            if analysis['disposition'] == 'linked':
                con.execute('INSERT INTO links VALUES (?, ?, ?, ?) ON CONFLICT DO NOTHING', key + [analysis['case_key']])
            elif analysis['disposition'] == 'review':
                con.execute('INSERT INTO reviews VALUES (?, ?, ?, ?, ?) ON CONFLICT DO NOTHING',
                            key + [analysis['case_key'] or 'KR:BOK:RATE_DECISION:unknown', analysis['reason']])
        counts = {t: con.execute(f'SELECT count(*) FROM {t}').fetchone()[0] - before[t] for t in before}
        manifest.update(local_documents_written=counts['documents'], local_links_written=counts['links'],
                        local_reviews_written=counts['reviews'],
                        duplicates=len(documents) - counts['documents'] + manifest.get('in_batch_duplicates', 0))
        for table, filename in [('documents', 'raw_metadata.parquet'), ('analyses', 'analysis.parquet')]:
            # Immutable run snapshots; a failed copy rolls back the local cursor.
            con.execute(f'COPY (SELECT * FROM {table}) TO ? (FORMAT PARQUET, COMPRESSION ZSTD)', [str(destination / filename)])
            if con.execute('SELECT count(*) FROM read_parquet(?)', [str(destination / filename)]).fetchone()[0] != con.execute(f'SELECT count(*) FROM {table}').fetchone()[0]:
                raise RuntimeError('Parquet read-back count mismatch.')
        manifest['status'] = 'partially_succeeded' if manifest['errors'] else 'succeeded'
        manifest['finished_at'] = utcnow()
        for error in manifest['errors']:
            con.execute('INSERT INTO errors VALUES (?, ?)', [manifest['run_id'], json.dumps(error)])
        con.execute('UPDATE runs SET status=?, manifest=? WHERE run_id=?',
                    [manifest['status'], json.dumps(manifest, ensure_ascii=False), manifest['run_id']])
        if manifest['status'] == 'succeeded':
            con.execute('INSERT INTO checkpoints VALUES (?, ?, ?) ON CONFLICT DO UPDATE SET run_id=excluded.run_id,cursor=excluded.cursor',
                        [manifest['stream_key'], manifest['run_id'], json.dumps(manifest['cursor'])])
        con.execute('COMMIT')
    except Exception:
        con.execute('ROLLBACK')
        raise


def sql_literal(value):
    return "'" + str(value).replace("'", "''") + "'"


def render_service_sql(batch):
    if batch['manifest']['mode'] == 'fixture':
        raise ValueError('Fixture data cannot be published to Supabase.')
    service_batch=dict(batch,documents=[{k:v for k,v in d.items() if k!='licensed_text'} for d in batch.get('documents',[])])
    payload = json.dumps(service_batch, ensure_ascii=False, separators=(',', ':'))
    template = (ROOT / 'service_batch.sql').read_text(encoding='utf-8')
    # PostgreSQL scans the outer dollar quote without interpreting inner string
    # literals. A title containing the block delimiter must not terminate the DO.
    delimiter = '$air_' + hashlib.sha256(payload.encode()).hexdigest() + '$'
    while delimiter in payload:
        delimiter = '$air_' + uuid.uuid4().hex + '$'
    template = template.replace('$air_ingest$', delimiter)
    return template.replace('/*AIR_BATCH_JSON*/', sql_literal(payload))


def apply_service_sql(sql, output):
    dsn = os.environ.get('AIR_DATABASE_URL', '').strip()
    if not dsn:
        raise RuntimeError('AIR_DATABASE_URL is not configured. Local Parquet and service.sql are ready; Supabase was not applied.')
    try:
        import psycopg
    except ImportError:
        raise RuntimeError('Install air-news/requirements.txt to enable direct PostgreSQL loading.') from None
    try:
        # The SQL itself owns its transaction and records SQL processing failures.
        with psycopg.connect(dsn, autocommit=True, connect_timeout=15) as con:
            with con.cursor() as cursor:
                cursor.execute(sql, prepare=False)
                while cursor.description is None and cursor.nextset():
                    pass
                columns = [item.name for item in cursor.description] if cursor.description else []
                result = [dict(zip(columns, row)) for row in cursor.fetchall()] if columns else []
                result = [row['result'] if set(row) == {'result'} else row for row in result]
        output.write_text(json.dumps(result, ensure_ascii=False, default=str, indent=2) + '\n', encoding='utf-8')
        if result and result[0].get('status') == 'failed':
            raise RuntimeError('Supabase processing failed; see processing_errors for the run ID.')
    except RuntimeError:
        raise
    except Exception:
        raise RuntimeError('Supabase connection/application failed. Credentials and server exception details were suppressed; check network, role grants and AIR_DATABASE_URL. Local artifacts remain available.') from None
    return result


def run(args):
    policy_path = args.source_policy or ROOT / 'source-policy.json'
    policy = json.loads(policy_path.read_text(encoding='utf-8-sig'))
    if policy.get('enabled') is False:
        raise RuntimeError('This source is disabled: purchases are outside the current task scope. No API request was sent.')
    if policy.get('storage_scope') not in ('metadata_only','licensed_text_parquet') or policy['collection_method'] not in ('rss','api'):
        raise ValueError('This collector accepts only approved metadata-only RSS/API policies.')
    if policy.get('storage_scope')=='licensed_text_parquet' and not (policy.get('text_analysis_permitted') and policy.get('noncommercial_only') and policy.get('project_use_scope')=='noncommercial'):
        raise ValueError('Licensed text analysis requires an explicit noncommercial source policy.')
    if policy['collection_method']=='api' and policy.get('api_format') not in ('gdelt_doc','wordpress_posts','newstore_news'):
        raise ValueError('Unsupported official API format.')
    if policy.get('noncommercial_only') and policy.get('project_use_scope')!='noncommercial':
        raise ValueError('This source policy permits only noncommercial use.')
    if policy['source_code'] != 'bok_policy_rss' and not (policy.get('metadata_analysis_permitted') is True and policy.get('terms_url')):
        raise ValueError('An external publisher policy must explicitly confirm metadata_analysis_permitted and link its terms.')
    if not 1 <= args.limit <= 30 or args.start > args.end:
        raise ValueError('Use a limit from 1 to 30 and a valid date range.')
    args.output.mkdir(parents=True, exist_ok=True)
    run_id = str(uuid.uuid4())
    destination = args.output / 'runs' / run_id
    destination.mkdir(parents=True)
    manifest = dict(run_id=run_id, started_at=utcnow(), status='running', source_code=policy['source_code'],
                    mode='fixture' if args.fixture else ('live_api' if policy['collection_method']=='api' else 'live_rss'),
                    stream_key=f"{policy['source_code']}:rate_decision:{args.start}:{args.end}:{args.limit}",
                    requested_start=str(args.start), requested_end=str(args.end), limit=args.limit,
                    service_status='not_applied', errors=[], rule_version=RULE)
    con = open_store(args.output / 'news.duckdb')
    con.execute('INSERT INTO runs VALUES (?, ?, ?)', [run_id, 'running', json.dumps(manifest)])
    documents, analyses = [], []
    try:
        if args.fixture:
            documents = json.loads(args.fixture.read_text(encoding='utf-8-sig'))
            receipt = dict(feed_items=len(documents), encoding='fixture', response_sha256=None)
        else:
            with requests.Session() as session:
                session.headers['User-Agent'] = 'AIR-news-pilot/1.0 (approved source API/RSS; bounded collection)'
                # DOC API asks for >=5 seconds between requests. Do not retry
                # a 429 immediately inside urllib3; preserve the failed run.
                api_request = policy['collection_method']=='api'
                session.mount('https://', HTTPAdapter(max_retries=Retry(total=1 if api_request else 2,
                              backoff_factor=3 if api_request else .5,
                              status_forcelist=(500,502,503,504) if api_request else (429,500,502,503,504),
                              respect_retry_after_header=not api_request,
                              allowed_methods=('GET',))))
                try:
                    params = None
                    if policy['collection_method']=='api':
                        minimum_interval=float(policy.get('minimum_request_interval_seconds',6))
                        if not 5<=minimum_interval<=60:
                            raise ValueError('API request interval must be between 5 and 60 seconds.')
                        previous=con.execute('SELECT last_requested_epoch,blocked_until_epoch FROM request_limits WHERE source_code=?',[policy['source_code']]).fetchone()
                        if previous and (previous[1] or 0)>time.time():
                            manifest['retry_after_seconds']=int(previous[1]-time.time())+1
                            raise SourceRequestError('SOURCE_RATE_LIMIT_COOLDOWN')
                        if previous:
                            time.sleep(max(0,minimum_interval-(time.time()-previous[0])))
                        con.execute('INSERT INTO request_limits(source_code,last_requested_epoch) VALUES (?, ?) ON CONFLICT DO UPDATE SET last_requested_epoch=excluded.last_requested_epoch',
                                    [policy['source_code'],time.time()])
                        if policy['api_format']=='gdelt_doc':
                            params = dict(query=policy['query'], mode='ArtList', format='json', maxrecords=max(args.limit,30),
                                          sort='DateDesc',startdatetime=f'{args.start:%Y%m%d}000000',
                                          enddatetime=f'{args.end:%Y%m%d}235959')
                        elif policy['api_format']=='wordpress_posts':
                            params = dict(search=policy['query'], per_page=max(args.limit,30),order='desc',orderby='date',
                                          after=f'{args.start}T00:00:00',before=f'{args.end}T23:59:59',
                                          _fields='id,date,date_gmt,modified_gmt,link,title')
                            if policy.get('storage_scope')=='licensed_text_parquet':
                                params['_fields']+=',content,author'
                    if policy.get('api_format')=='newstore_news':
                        payload,status=newstore_api.fetch_metadata(session,policy,args.start,args.end,args.limit,ROOT/'.env')
                        manifest['http_status']=status
                    else:
                        response = session.get(policy['endpoint_url'], params=params, timeout=(8, 35), allow_redirects=False)
                        manifest['http_status'] = response.status_code
                        if response.status_code==429:
                            cooldown=retry_after_seconds(response.headers.get('Retry-After'))
                            manifest['retry_after_seconds']=cooldown
                            if api_request:
                                con.execute('UPDATE request_limits SET blocked_until_epoch=? WHERE source_code=?',[time.time()+cooldown,policy['source_code']])
                            raise SourceRequestError('RATE_LIMIT_HTTP_429')
                        response.raise_for_status()
                        if response.status_code != 200:
                            raise ValueError('RSS redirected; source-policy review required.')
                        payload=response.content
                except requests.RequestException as exc:
                    raise source_request_error(exc) from None
            if policy.get('api_format')=='gdelt_doc':
                documents, errors, receipt = gdelt_metadata(payload, policy, utcnow())
            elif policy.get('api_format')=='wordpress_posts':
                documents, errors, receipt = wordpress_metadata(payload, policy, utcnow())
            elif policy.get('api_format')=='newstore_news':
                documents, errors, receipt = newstore_api.parse_metadata(payload,policy,utcnow(),normalize_url,stable_hash,KST)
            else:
                documents, errors, receipt = rss_metadata(payload, policy, utcnow())
            manifest['errors'].extend(errors)
        def selection_day(doc):
            if doc.get('published_date'):
                return date.fromisoformat(doc['published_date'])
            return datetime.fromisoformat(doc['source_seen_at']).date()
        selected = [doc for doc in documents if args.start <= selection_day(doc) <= args.end]
        manifest['items_before_topic_filter'] = len(selected)
        if policy.get('topic_filter') == 'bok_rate_decision':
            selected = [doc for doc in selected if extract_document(doc)['type_code']==TYPE]
        selected.sort(key=lambda doc: (doc.get('published_at') or doc.get('source_seen_at'), doc['external_id']), reverse=True)
        unique = {}
        for doc in selected:
            unique.setdefault((doc['provider'], doc['external_id'], doc['payload_hash']), doc)
        manifest['in_batch_duplicates'] = len(selected) - len(unique)
        documents = list(unique.values())[:args.limit]
        manifest.update(receipt, items_in_range=len(selected), items_selected=len(documents),
                        feed_selection_complete=len(unique) <= args.limit,
                        historical_coverage_complete=False,
                        publication_time_missing=sum(d.get('published_at') is None for d in documents),
                        selection_time_basis={'gdelt_doc':'source_seen_at_utc','wordpress_posts':'publisher_api_date_gmt','newstore_news':'newstore_published_at'}.get(policy.get('api_format'),'publisher_rss_time'),
                        attribution=policy.get('attribution'),
                        selection_note='Bounded source snapshot; no guarantee of complete historical coverage.')
        decisions, identities = read_snapshot(args.official_snapshot)
        analyses = [match(doc, extract_document(doc), decisions, identities) for doc in documents]
        manifest.update(linked=sum(a['disposition'] == 'linked' for a in analyses),
                        review_pending=sum(a['disposition'] == 'review' for a in analyses),
                        ignored=sum(a['disposition'] == 'ignored' for a in analyses),
                        cursor=dict(start=str(args.start), end=str(args.end), limit=args.limit,
                                    response_sha256=receipt['response_sha256'], bounded_snapshot=True,
                                    oldest_selected=min((d.get('published_at') or d.get('source_seen_at') for d in documents), default=None)))
        for doc in documents:
            doc['raw_ref'] = f'air-news:runs/{run_id}/raw_metadata.parquet'
        save_local(con, documents, analyses, manifest, destination)
    except Exception as exc:
        manifest.update(status='failed', finished_at=utcnow())
        # Avoid persisting arbitrary exceptions that may include secrets/URLs.
        error_code='RATE_LIMIT_HTTP_429' if manifest.get('http_status')==429 else getattr(exc,'error_code','COLLECTION_FAILED')
        error_message=str(exc) if isinstance(exc,SourceRequestError) else type(exc).__name__ + ': collection or local publication failed.'
        manifest['errors'].append(dict(error_code=error_code, error_message=error_message, retryable=True))
        con.execute('INSERT INTO errors VALUES (?, ?)', [run_id, json.dumps(manifest['errors'][-1])])
        con.execute('UPDATE runs SET status=?,manifest=? WHERE run_id=?', ['failed', json.dumps(manifest), run_id])
        failure = exc
    else:
        failure = None
    finally:
        con.close()
    batch_documents=[{k:v for k,v in d.items() if k!='licensed_text'} for d in documents]
    batch = dict(policy=policy, manifest=manifest, documents=batch_documents if not failure else [],
                 analyses=analyses if not failure else [])
    (destination / 'batch.json').write_text(json.dumps(batch, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    if not args.fixture:
        sql = render_service_sql(batch)
        (destination / 'service.sql').write_text(sql, encoding='utf-8')
        if args.apply_supabase:
            try:
                result = apply_service_sql(sql, destination / 'supabase-result.json')
                manifest['service_status'] = 'applied'
                manifest['service_result'] = result
            except RuntimeError as exc:
                manifest['service_status'] = 'failed_or_not_connected'
                failure = exc
    (destination / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2, default=str) + '\n', encoding='utf-8')
    print(json.dumps(dict(manifest, artifact_directory=str(destination.resolve())), ensure_ascii=True, default=str))
    if failure:
        raise RuntimeError(str(failure) if isinstance(failure, RuntimeError) else 'Collection failed; inspect local manifest and processing_errors.') from None
    return destination


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--start', type=date.fromisoformat, default=date(2024, 7, 1))
    parser.add_argument('--end', type=date.fromisoformat, default=datetime.now(KST).date())
    parser.add_argument('--limit', type=int, default=20)
    parser.add_argument('--output', type=Path, default=ROOT / 'data')
    parser.add_argument('--official-snapshot', type=Path, default=ROOT / 'official-snapshot.json')
    parser.add_argument('--source-policy', type=Path)
    parser.add_argument('--fixture', type=Path)
    parser.add_argument('--apply-supabase', action='store_true')
    args = parser.parse_args()
    if args.fixture and args.apply_supabase:
        parser.error('Fixture publication is prohibited.')
    run(args)


if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, ValueError) as exc:
        raise SystemExit(str(exc)) from None
