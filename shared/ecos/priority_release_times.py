"""Evidence-backed release times for priority indicators; no assumed clock times."""
from collections import Counter,defaultdict
from datetime import date,datetime,timedelta,timezone
from pathlib import Path
from io import BytesIO
import hashlib
import json
import re
import xml.etree.ElementTree as ET
from urllib.parse import urljoin,parse_qs,urlparse
import uuid
from email.utils import parsedate_to_datetime
from zipfile import ZipFile,BadZipFile
from functools import lru_cache

import duckdb
from bs4 import BeautifulSoup
import requests

from collect_indicators import canonical,digest,sql_literal,periods
from official_release_archive import HERE,public_get,snapshot_file,detail_content
from air_paths import duckdb_path

ROOT=HERE/'data/release-times'
RULE='priority-release-times-v2'
LO,HI=date(2021,12,5),date(2026,12,4)
SERVICE_LO=date(2025,12,5)
KST=timezone(timedelta(hours=9))
DATE_RE=r'(?:(?P<year>20\d{2}|\d{2})(?:년|[./-]))?(?P<month>\d{1,2})(?:월|[./-])(?P<day>\d{1,2})(?:일|[.])?(?:\([^)]{0,12}\))?'
CLOCK_RE=r'(?P<hour>\d{1,2}):(?P<minute>[0-5]\d)'


def timestamp_matches(text,board_date):
    """Read labelled official release/embargo headers, never unlabeled clocks."""
    compact=re.sub(r'\s+','',text[:6000]).replace('：',':').replace('<','').replace('>','')
    patterns=[
      ('official_embargo',r'이자료는'+DATE_RE+CLOCK_RE+r'(?:이후|부터)'),
      ('official_release',r'(?:보도일시|보도시점):?'+DATE_RE+CLOCK_RE),
      ('distribution_immediate',r'(?:보도일시|보도시점):?배포즉시(?:보도해주시기바랍니다\.|보도가능)?(?:배포일시|배포시점|배포):?'+DATE_RE+CLOCK_RE),
      ('official_embargo',r'보도일시:?'+CLOCK_RE+r'시?부터보도하여주시기바랍니다\.(?:배포일시|배포):?'+DATE_RE),
    ]
    result=[]
    for kind,pattern in patterns:
        for m in re.finditer(pattern,compact):
            parts=m.groupdict();year=int(parts['year'] or board_date.year)
            if year<100:year+=2000
            try:dt=datetime(year,int(parts['month']),int(parts['day']),int(parts['hour']),int(parts['minute']),tzinfo=KST)
            except ValueError:continue
            # A much older table date or distant notice is not this release.
            limit=90 if parts['year'] else 10
            if abs((dt.date()-board_date).days)>limit:continue
            result.append({'release_at_kst':dt.isoformat(),'release_at_utc':dt.astimezone(timezone.utc).isoformat(),
              'time_kind':kind,'evidence_text':compact[max(0,m.start()-30):m.end()+45]})
    return list({(x['release_at_kst'],x['time_kind']):x for x in result}.values())


def hwpx_text(payload):
    with ZipFile(BytesIO(payload)) as z:
        names=sorted(n for n in z.namelist() if re.fullmatch(r'Contents/(?:section\d+|header\d*)\.xml',n))
        if not names:raise ValueError('HWPX has no content sections')
        parts=[]
        for name in names:
            if z.getinfo(name).file_size>20_000_000:raise ValueError('Oversized HWPX section')
            root=ET.fromstring(z.read(name))
            parts.extend(node.text for node in root.iter() if node.tag.endswith('}t') and node.text)
        return '\n'.join(parts)


def hwp_preview_text(payload):
    """Read the document-provided plaintext preview; no macros or OLE execution."""
    import olefile
    with olefile.OleFileIO(BytesIO(payload)) as ole:
        if not ole.exists('PrvText'):raise ValueError('HWP plaintext preview unavailable')
        return ole.openstream('PrvText').read().decode('utf-16le').rstrip('\0')


def attachments(payload,url):
    soup=BeautifulSoup(payload,'html.parser');found=[]
    for a in soup.select('a[href]'):
        name=a.get_text(' ',strip=True)
        match=re.search(r'\.(hwpx|hwp)\b',name,re.I)
        if match and not a['href'].startswith('javascript:'):
            found.append({'name':name,'url':urljoin(url,a['href']),'format':match[1].lower()})
    found.sort(key=lambda x:x['format']!='hwpx')
    return found


def target_records():
    with duckdb.connect(str(duckdb_path("ecos.duckdb", must_exist=True)),read_only=True) as con:
        rows=con.execute('''select d.document_id,d.family,d.external_url,d.title,d.published_date,
          d.payload_hash,d.page_ref,d.attachment_ref,d.body_text,r.release_key,r.period_key,r.release_stage
          from macro_documents d join macro_release_rounds r using(document_id)
          where d.extraction_status not in ('superseded_attachment_selection','excluded_source_scope')
          and (d.family in ('CPI','GDP') or (d.family='TRADE' and r.release_stage<>'final'))
          order by d.family,d.published_date''').fetchall()
    result=[]
    for did,fam,url,title,published,sha,page,pdf,text,key,period,stage in rows:
        result.append({'document_id':did,'family':fam,'canonical_url':url,'title':title,'board_date':str(published),
          'payload_hash':sha,'page_ref':page,'pdf_ref':pdf,'text':text,'release_key':key,'period_key':period,
          'release_stage':stage,'provider':'official_macro_'+fam.lower(),
          'external_id':next((v[0] for k,v in parse_qs(urlparse(url).query).items() if k in ('nttId','list_no','nttSn')),digest(url))})
    for row in json.loads((HERE/'data/official/verified-rate-decisions.json').read_text(encoding='utf-8'))['rows']:
        from pypdf import PdfReader
        day=row['date']
        if not LO<=date.fromisoformat(day)<=HI:continue
        text=PdfReader(row['raw_ref']).pages[0].extract_text() or ''
        result.append({'document_id':digest({'rate_pdf':row['content_hash']}),'family':'RATE','canonical_url':row['canonical_url'],
          'title':'통화정책방향 ('+day+')','board_date':day,'payload_hash':row['content_hash'],'page_ref':None,
          'pdf_ref':row['raw_ref'],'text':text,'release_key':'KR:BOK:RATE_DECISION:'+day,'period_key':day,
          'release_stage':'decision','provider':'bok_policy_decision_pdf','external_id':day})
    supplement=ROOT/'supplemental-documents.json'
    if supplement.exists():
        for r in json.loads(supplement.read_text(encoding='utf-8')):
            r.update(family='TRADE_DETAIL',release_stage='detailed_report')
            result.append(r)
    return sorted(result,key=lambda r:(r['family'],r['board_date'],r['release_key']))


def evidence_sources(record,cache):
    sources=[{'text':record['text'],'raw_ref':record['pdf_ref'] or record['page_ref'],
      'url':record['canonical_url'],'method':'official_pdf_header' if record['pdf_ref'] else 'official_html_header'}]
    if record['page_ref'] and record['pdf_ref']:
        page=Path(record['page_ref']).read_text(encoding='utf-8',errors='replace')
        if re.search('보도시점|보도일시|보도 일시',page):
            sources.append({'text':html_header_text(record['page_ref'],record['family']),
              'raw_ref':record['page_ref'],'url':record['canonical_url'],'method':'official_html_header'})
    for item in cache.values():
        if item['document_id']==record['document_id'] and Path(item['raw_ref']).exists():
            sources.append({'text':Path(item['text_ref']).read_text(encoding='utf-8'),'raw_ref':item['raw_ref'],
              'url':item['url'],'method':'official_'+item.get('format','hwpx')+'_header'})
    return sources


@lru_cache(maxsize=256)
def html_header_text(path,family):
    return detail_content(Path(path).read_bytes(),family)


@lru_cache(maxsize=512)
def source_sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


@lru_cache(maxsize=1)
def rate_feed_references():
    refs={}
    for path in sorted((ROOT/'probes').glob('*.xml'),key=lambda p:p.stat().st_mtime):
        root=ET.fromstring(path.read_bytes())
        for item in root.findall('.//item'):
            title=item.findtext('title') or ''
            match=re.fullmatch(r'통화정책방향\((20\d{2})\.(\d{1,2})\.(\d{1,2})\)',title)
            if not match:continue
            day=date(*map(int,match.groups())).isoformat()
            clock=parsedate_to_datetime(item.findtext('pubDate')).astimezone(KST)
            if clock.date().isoformat()!=day:continue
            refs[day]={'kind':'official_rss_pubDate_not_validated_as_decision_announcement',
              'published_at_kst':clock.isoformat(),'url':item.findtext('link'),
              'raw_ref':str(path),'raw_sha256':source_sha(str(path))}
    return refs


def resolve(record,cache):
    candidates=[]
    for source in evidence_sources(record,cache):
        for finding in timestamp_matches(source['text'],date.fromisoformat(record['board_date'])):
            candidates.append({**finding,**{k:v for k,v in source.items() if k!='text'},
              'raw_sha256':source_sha(source['raw_ref'])})
    timestamps={x['release_at_kst'] for x in candidates}
    if len(timestamps)>1:status='conflicting_official_times';selected=None
    elif candidates:status='confirmed_official_minute';selected=candidates[0]
    else:status='explicit_time_not_found';selected=None
    if record['family']=='RATE':
        from yonhap_rate_times import verified_times
        news=verified_times().get(record['board_date'])
        candidates=[news] if news else []
        selected=news
        status='verified_yonhap_publication_proxy' if news else 'yonhap_bulletin_not_verified'
    result={k:v for k,v in record.items() if k not in ('text','pdf_ref','page_ref')}
    result.update(verification_status=status,time_precision=selected.get('time_precision','minute') if selected else 'date',
      release_at_kst=selected['release_at_kst'] if selected else None,
      release_at_utc=selected['release_at_utc'] if selected else None,
      time_kind=selected['time_kind'] if selected else 'date_only',
      evidence=candidates,rule_version=RULE,first_public_posting_proven=False)
    ref=record['pdf_ref'] or record['page_ref']
    result['date_evidence']={'raw_ref':ref,'raw_sha256':source_sha(ref),'header_excerpt':record['text'][:450]}
    result['metadata_reference']=rate_feed_references().get(record['board_date']) if record['family']=='RATE' else None
    if record['family']=='RATE':
        result['announcement_time_policy']='yonhap-rate-first-bulletin-v1'
        result['announcement_time_basis']='yonhap_first_bulletin_proxy'
    result['release_role']={'RATE':'policy_decision','CPI':'headline_release','GDP':'advance_release',
      'TRADE':'initial_monthly_release','TRADE_DETAIL':'followup_full_report'}[record['family']]
    result['eligible_for_primary_release_window']=bool(selected) and record['family']!='TRADE_DETAIL'
    release_date=date.fromisoformat(result['release_at_kst'][:10]) if selected else date.fromisoformat(record['board_date'])
    result['date_difference_days']=(release_date-date.fromisoformat(record['board_date'])).days if selected else None
    result['within_archive_window']=LO<=release_date<=HI
    result['within_service_window']=SERVICE_LO<=release_date<=HI
    result['record_hash']=digest(result)
    return result


def download_missing(records,cache):
    errors=[];network=0
    with requests.Session() as session:
        for i,record in enumerate(records,1):
            if record['family']=='RATE' or resolve(record,cache)['release_at_kst']:continue
            if not record['page_ref']:continue
            links=attachments(Path(record['page_ref']).read_bytes(),record['canonical_url'])
            if not links:continue
            # A Korean report's first HWPX is the editable original; do not select English copies.
            link=next((a for a in links if not re.search(r'영문|english',a['name'],re.I)),None)
            if not link or link['url'] in cache:continue
            try:
                response=public_get(session,link['url']);network+=1
                raw,sha=snapshot_file(ROOT/'raw',response.content,'.'+link['format'])
                text=hwpx_text(response.content) if link['format']=='hwpx' else hwp_preview_text(response.content)
                text_ref=ROOT/'text'/(sha+'.txt');text_ref.parent.mkdir(exist_ok=True)
                text_ref.write_text(text,encoding='utf-8')
                cache[link['url']]={'document_id':record['document_id'],'url':link['url'],'raw_ref':str(raw),
                  'text_ref':str(text_ref),'sha256':sha,'format':link['format'],'observed_at':datetime.now(timezone.utc).isoformat()}
                (ROOT/'attachment-cache.json').write_text(canonical(cache)+'\n',encoding='utf-8')
            except (requests.RequestException,ValueError,ET.ParseError,OSError,BadZipFile,UnicodeError) as e:
                errors.append({'document_id':record['document_id'],'family':record['family'],'error':type(e).__name__})
            if network%10==0:print(f'Priority time enrichment: downloads={network}',flush=True)
    return network,errors


def collect(download=False):
    ROOT.mkdir(parents=True,exist_ok=True)
    cache_path=ROOT/'attachment-cache.json'
    cache=json.loads(cache_path.read_text(encoding='utf-8')) if cache_path.exists() else {}
    records=target_records()
    network,errors=download_missing(records,cache) if download else (0,[])
    rows=[resolve(r,cache) for r in records]
    run_id=str(uuid.uuid4());new=changed=duplicate=0
    with duckdb.connect(str(duckdb_path("ecos.duckdb"))) as con:
        con.execute('''create table if not exists priority_release_times(
          release_key varchar,document_id varchar,family varchar,period_key varchar,release_stage varchar,
          board_date date,release_at timestamptz,time_precision varchar,time_kind varchar,
          verification_status varchar,record_hash varchar,record_json varchar,
          primary key(release_key,document_id));
          create table if not exists priority_release_time_versions(
          release_key varchar,document_id varchar,record_hash varchar,record_json varchar,observed_at timestamptz,
          primary key(release_key,document_id,record_hash));''')
        con.execute('begin')
        for r in rows:
            prior=con.execute('select record_hash from priority_release_times where release_key=? and document_id=?',[r['release_key'],r['document_id']]).fetchone()
            if prior is None:new+=1
            elif prior[0]==r['record_hash']:duplicate+=1
            else:changed+=1
            con.execute('insert into priority_release_time_versions values(?,?,?,?,now()) on conflict do nothing',
              [r['release_key'],r['document_id'],r['record_hash'],canonical(r)])
            con.execute('''insert into priority_release_times values(?,?,?,?,?,?,?,?,?,?,?,?) on conflict(release_key,document_id)
              do update set release_at=excluded.release_at,time_precision=excluded.time_precision,time_kind=excluded.time_kind,
                verification_status=excluded.verification_status,record_hash=excluded.record_hash,record_json=excluded.record_json''',
              [r['release_key'],r['document_id'],r['family'],r['period_key'],r['release_stage'],r['board_date'],
               r['release_at_utc'],r['time_precision'],r['time_kind'],r['verification_status'],r['record_hash'],canonical(r)])
        con.execute('commit')
        con.execute('copy priority_release_times to ? (format parquet,compression zstd)',[str(ROOT/'priority-release-times.parquet')])
    report={'run_id':run_id,'rule_version':RULE,'archive_start':str(LO),'archive_end':str(HI),
      'generated_at':datetime.now(timezone.utc).isoformat(),'records':len(rows),'new':new,'changed':changed,'duplicate':duplicate,
      'network_downloads':network,'errors':errors,'coverage':[],
      'note':'RATE uses verified Yonhap first-bulletin publication metadata as the declared historical proxy. Other families use official document headers. Neither proves the earliest market-wide arrival.'}
    for family in ['RATE','CPI','GDP','TRADE','TRADE_DETAIL']:
        fs=[r for r in rows if r['family']==family]
        report['coverage'].append({'family':family,'records':len(fs),'confirmed_clock':sum(r['release_at_kst'] is not None for r in fs),
          'official_header_clock':sum(r['release_at_kst'] is not None and r['time_kind']!='yonhap_first_bulletin_proxy' for r in fs),
          'yonhap_proxy_clock':sum(r['time_kind']=='yonhap_first_bulletin_proxy' for r in fs),
          'date_only':sum(r['release_at_kst'] is None for r in fs),
          'metadata_reference_only':sum(r['metadata_reference'] is not None and r['release_at_kst'] is None for r in fs),
          'different_board_date':sum(r['date_difference_days'] not in (None,0) for r in fs)})
        if family in ('CPI','GDP','TRADE'):
            expected=periods(LO,HI,'Q' if family=='GDP' else 'M')
            report['coverage'][-1]['expected_periods']=len(expected)
            report['coverage'][-1]['missing_primary_periods']=sorted(set(expected)-{r['period_key'] for r in fs})
    (ROOT/'priority-release-times.json').write_text(json.dumps({'report':report,'rows':rows},ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    (ROOT/f'run-{run_id}.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False),flush=True)


def probe(family):
    ROOT.mkdir(parents=True,exist_ok=True)
    with requests.Session() as session:
        if family=='RATE':
            response=public_get(session,'https://www.bok.or.kr/portal/singl/newsData/listCont.do',
              {'menuNo':'201263','searchCnd':'2','searchKwd':'통화정책방향','pageIndex':1,'pageUnit':100,'sort':'1','syncMenuChekKey':'1'})
            snapshot_file(ROOT/'probes',response.content,'.html')
            soup=BeautifulSoup(response.content,'html.parser')
            links=[]
            for a in soup.select('a[href*="view.do"]'):
                title=a.get_text(' ',strip=True)
                if re.match(r'^통화정책방향\s*\(',title):links.append((title,urljoin(response.url,a['href'])))
            print(json.dumps({'official_rate_pages_found':len(links),'examples':links[:2]},ensure_ascii=False))
            for title,url in links[:1]+links[-1:]:
                page=public_get(session,url);path,_=snapshot_file(ROOT/'probes',page.content,'.html')
                html=page.text;s=BeautifulSoup(html,'html.parser')
                times=[html[max(0,m.start()-70):m.end()+60] for m in re.finditer(r'20\d{2}[-.]\d{2}[-.]\d{2}[ T]\d{2}:\d{2}|datePublished|published_time',html)]
                print(json.dumps({'title':title,'canonical_url':url,'raw_ref':str(path),'explicit_time_metadata':times[:8]},ensure_ascii=False))
            rss=public_get(session,'https://www.bok.or.kr/portal/bbs/P0000559/news.rss',{'menuNo':'200690'})
            path,_=snapshot_file(ROOT/'probes',rss.content,'.xml')
            root=ET.fromstring(rss.content)
            entries=[{'title':item.findtext('title'),'pubDate':item.findtext('pubDate'),'link':item.findtext('link')} for item in root.findall('.//item')]
            print(json.dumps({'rss_items':len(entries),'rate_rss':[x for x in entries if '통화정책방향' in (x['title'] or '')][:5]},ensure_ascii=False))
        elif family=='TRADE':
            from official_release_archive import parse_list,SEEDS
            response=public_get(session,SEEDS['TRADE'],{'searchType':'sj','searchValue':'2026년 7월 수출입','currPage':1,'listCo':50})
            snapshot_file(ROOT/'probes',response.content,'.html')
            rows=parse_list('TRADE','TRADE',response.content,response.url)
            (ROOT/'trade-gap-candidates.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
            print(json.dumps(rows,ensure_ascii=False))
        elif family=='MOTIR':
            url='https://www.motir.go.kr/kor/article/ATCL3f49a5a8c/172077/view'
            page=public_get(session,url);path,_=snapshot_file(ROOT/'probes',page.content,'.html')
            soup=BeautifulSoup(page.content,'html.parser')
            links=[{'name':a.get_text(' ',strip=True),'url':urljoin(page.url,a['href'])} for a in soup.select('a[href]') if '.pdf' in a.get_text().lower()]
            print(json.dumps({'canonical_url':url,'raw_ref':str(path),'links':links},ensure_ascii=False))
            link=next(a for a in links if '7월' in a['name'])
            response=public_get(session,link['url']);pdf,sha=snapshot_file(ROOT/'raw',response.content,'.pdf')
            from pypdf import PdfReader
            text=PdfReader(BytesIO(response.content)).pages[0].extract_text() or ''
            print(text[:900])
            (ROOT/'supplemental-documents.json').write_text(json.dumps([{
              'document_id':digest({'url':url,'pdf':sha}),'family':'TRADE','canonical_url':url,
              'title':'2026년 7월 수출입 동향','board_date':'2026-08-01','payload_hash':sha,
              'page_ref':str(path),'pdf_ref':str(pdf),'text':text,
              'release_key':digest({'url':url,'period':'202607','stage':'preliminary'}),
              'period_key':'202607','release_stage':'preliminary','provider':'official_priority_motir',
              'external_id':'172077'}],ensure_ascii=False,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':collect()
