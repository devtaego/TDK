"""Original macro release archive, separate from current ECOS snapshots."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import urljoin, urlparse
from datetime import date
import time
import threading
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
import uuid
import sys
from io import BytesIO
from decimal import Decimal
import duckdb
from pypdf import PdfReader
from pypdf.errors import PdfReadError,LimitReachedError
from collect_indicators import canonical,digest,period_bounds

from bs4 import BeautifulSoup
import requests
from air_paths import duckdb_path

HERE = Path(__file__).resolve().parent
if (HERE/'.vendor').is_dir():sys.path.insert(0,str(HERE/'.vendor'))
try:
    import pymupdf
except ImportError:
    pymupdf=None
logging.getLogger('pypdf').setLevel(logging.ERROR)
ROOT = HERE / "data/official-macro"
ALLOW = {"www.bok.or.kr", "file-cdn.bok.or.kr", "mods.go.kr", "www.mods.go.kr", "www.reb.or.kr", "www.customs.go.kr", "www.motir.go.kr"}
SEEDS = {
    "BOK": "https://www.bok.or.kr/portal/singl/newsData/list.do?menuNo=201263",
    "CPI": "https://mods.go.kr/board.es?mid=b70203010000&bid=b702030100&ref_bid=213",
    "LABOR": "https://www.mods.go.kr/board.es?mid=a10301010000&bid=210",
    "INDUSTRY": "https://www.mods.go.kr/board.es?mid=a10301010000&bid=216",
    "HOUSING": "https://www.reb.or.kr/reb/na/ntt/selectNttList.do?mi=9565&bbsId=1154",
    "TRADE": "https://www.customs.go.kr/kcs/na/ntt/selectNttList.do?bbsId=1362&mi=2891",
}
JOBS = [
    ("GDP","BOK","국내총생산"),("GNI","BOK","국민소득"),("NATIONAL_ACCOUNTS","BOK","국민계정"),
    ("PPI","BOK","생산자물가지수"),("BOP","BOK","국제수지"),
    ("CPI","CPI",None),("LABOR","LABOR",None),("INDUSTRY","INDUSTRY",None),
    ("HOUSING","HOUSING","전국주택가격"),("TRADE","TRADE","수출입 현황"),
]


def normalized_title(title):
    text=re.sub(r'\s+','',title)
    text=re.sub(r'^\[[^]]+\]','',text)
    text=text.lstrip("「『'’\"")
    text=re.sub(r'^(\d{2})(?=년|\.)',r'20\1',text)
    text=re.sub(r'^(20\d{2})\.',r'\1년',text)
    return text


def source_title(title, family):
    if family=='HOUSING' and '[보도참고자료]' in title:return False
    text=normalized_title(title)
    if family=='NATIONAL_ACCOUNTS' and text.startswith('국민계정2020년기준년1차개편결과'):return True
    terms={'GDP':'국내총생산','GNI':'국민소득','NATIONAL_ACCOUNTS':'국민계정',
           'PPI':'생산자물가','BOP':'국제수지','CPI':'소비자물가동향',
           'LABOR':'고용동향','INDUSTRY':'산업활동동향','HOUSING':'전국주택가격','TRADE':'수출입현황'}
    if terms[family] not in text or not re.search(r"^[\[('’\s]*(20\d{2}|\d{2})[년.]",text):return False
    if family=='TRADE' and re.search(r'\d+일|~|∼',text):return False
    if family=='TRADE' and '기업규모별' in text:return False
    if family=='BOP' and '지역별' in text:return False
    if any(w in text for w in ['기자설명회','설명자료','분석','개편','해설','정정','설명회']):return False
    return True


def decode_js_href(href):
    if not href.startswith('javascript:'):return href
    match=re.search(r"addSearchParam\('([^']+)'\)",href)
    return match[1] if match else None


def parse_list(family, provider, payload, base):
    soup=BeautifulSoup(payload,'html.parser')
    result=[]
    if provider=='BOK':
        anchors=soup.select('a[href*="view.do"]')
    elif provider in ('HOUSING','TRADE'):
        anchors=soup.select('a.nttInfoBtn')
    else:
        anchors=soup.select('a.board_link')
    for a in anchors:
        title=a.get('title') or a.get_text(' ',strip=True)
        title=re.sub(r'^새글\s*','',title).strip()
        if not source_title(title,family):continue
        if provider in ('HOUSING','TRADE'):
            prefix='reb' if provider=='HOUSING' else 'kcs'
            from urllib.parse import urlencode
            fields={'bbsId':'1154' if provider=='HOUSING' else '1362','mi':'9565' if provider=='HOUSING' else '2891','nttSn':a['data-id']}
            if a.get('data-url'):fields['nttSnUrl']=a['data-url']
            # f-string 안에 같은 따옴표를 중첩하는 문법은 Python 3.12+ 전용이다.
            # 3.10에서도 돌도록 호스트를 먼저 변수로 뽑는다. 동작은 같다.
            host='reb.or.kr' if provider=='HOUSING' else 'customs.go.kr'
            href=f'https://www.{host}/{prefix}/na/ntt/selectNttInfo.do?'+urlencode(fields)
        else:
            href=decode_js_href(a.get('href',''))
            if not href:continue
            href=urljoin(base,href)
        ancestor=a.find_parent('tr') if provider in ('HOUSING','TRADE') else a.find_parent('li')
        if ancestor is None:ancestor=a.parent.parent
        text=ancestor.get_text(' ',strip=True)
        dates=re.findall(r'20\d{2}[.-]\d{2}[.-]\d{2}',text)
        if not dates:continue
        published=dates[-1].replace('.','-')
        attachments=[{'name':x.get_text(' ',strip=True),'url':urljoin(base,x['href'])} for x in ancestor.select('a[href]') if 'boardDownload.es' in x['href'] and 'pdf' in (x.get('class',[])+[x.get_text(' ',strip=True)])]
        # Attachment selection is completed from the detail page, not guessed from file sequence.
        result.append({'family':family,'provider':provider,'title':title,'canonical_url':href,
                       'published_date':published,'published_at':None,'time_precision':'date'})
    return result


def discover(families=None):
    ROOT.mkdir(parents=True,exist_ok=True)
    lo,hi=date(2021,12,5),date(2026,12,4)
    selected=[]; errors=[]
    with requests.Session() as session:
        for family,provider,query in JOBS:
            if families and family not in families:continue
            seen=set()
            for page in range(1,21):
                if provider=='BOK':
                    url='https://www.bok.or.kr/portal/singl/newsData/listCont.do'
                    params={'menuNo':'201263','searchCnd':'2','searchKwd':query,'pageIndex':page,'pageUnit':100,'sort':'1','syncMenuChekKey':'1'}
                elif provider in ('HOUSING','TRADE'):
                    url=SEEDS[provider]
                    params={'searchType':'sj','searchValue':query,'currPage':page,'listCo':50}
                else:
                    url=SEEDS[provider]
                    params={'nPage':page,'b_list':50}
                try:
                    response=public_get(session,url,params)
                    (ROOT/f'list-{family}-{page:03}.html').write_bytes(response.content)
                    rows=parse_list(family,provider,response.content,response.url)
                    fresh=[r for r in rows if r['canonical_url'] not in seen]
                    if not fresh:break
                    seen.update(r['canonical_url'] for r in fresh)
                    selected.extend(r for r in fresh if lo<=date.fromisoformat(r['published_date'])<=hi)
                    print(f'{family}: page={page}, matched={len(fresh)}',flush=True)
                    if all(date.fromisoformat(r['published_date'])<lo for r in fresh):break
                    time.sleep(0.15)
                except (requests.RequestException,ValueError):
                    errors.append({'family':family,'page':page,'code':'OFFICIAL_LIST_FAILED'});break
    output=ROOT/'catalog.json'
    if families and output.exists():
        prior=json.loads(output.read_text(encoding='utf-8'))
        selected.extend(r for r in prior['rows'] if r['family'] not in families)
    result={'observed_at':datetime.now(timezone.utc).isoformat(),'start':str(lo),'end':str(hi),
            'rows':sorted(selected,key=lambda r:(r['family'],r['published_date'],r['canonical_url'])),'errors':errors}
    output.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    from collections import Counter
    print(json.dumps({'release_counts':dict(Counter(r['family'] for r in selected)),'errors':errors},ensure_ascii=False))


def public_get(session, url, params=None):
    if urlparse(url).hostname not in ALLOW:
        raise ValueError("Source URL outside official provider allowlist.")
    response = session.get(url, params=params, timeout=(8,35))
    response.raise_for_status()
    if urlparse(response.url).hostname not in ALLOW:
        raise ValueError("Official page redirected outside provider allowlist.")
    return response


def classify_release(title,family,body=None):
    text=normalized_title(title)
    if family=='NATIONAL_ACCOUNTS' and '기준년' in text:
        explicit=re.findall(r'(20\d{2})년(?:국민계정)?\(?(확정|잠정)\)?',re.sub(r'\s+','',body or '')[:20000])
        explicit=list(dict.fromkeys(explicit))
        if explicit:return [{'period_key':y,'cycle':'A','release_stage':'final' if s=='확정' else 'preliminary'} for y,s in explicit]
        return [{'period_key':'BASE2020','cycle':'metadata','release_stage':'benchmark_revision'}]
    quarter=re.search(r'(20\d{2})년([1-4])(?:/4)?분기',text)
    month=re.search(r'(20\d{2})년(?:연간및)?(\d{1,2})월',text)
    annual=re.search(r'(20\d{2})년',text)
    stage='advance' if '속보' in text else 'final' if '확정' in text else 'preliminary' if '잠정' in text else 'release'
    if family=='TRADE' and stage=='release' and body:
        header=re.sub(r'\s+','',body[:1200])
        stage='preliminary' if '잠정치' in header else 'final' if '확정치' in header else 'release'
    if quarter:return [{'period_key':f'{quarter[1]}Q{quarter[2]}','cycle':'Q','release_stage':stage}]
    if month and 1<=int(month[2])<=12:return [{'period_key':f'{month[1]}{int(month[2]):02d}','cycle':'M','release_stage':stage}]
    if family=='NATIONAL_ACCOUNTS':
        pairs=re.findall(r'(20\d{2})년국민계정\((잠정|확정)\)',text)
        if pairs:return [{'period_key':y,'cycle':'A','release_stage':'final' if s=='확정' else 'preliminary'} for y,s in pairs]
    if annual:return [{'period_key':annual[1],'cycle':'A','release_stage':stage}]
    raise ValueError('Official title has no unambiguous reference period.')


def snapshot_file(directory,payload,suffix):
    sha=hashlib.sha256(payload).hexdigest()
    path=directory/(sha+suffix)
    directory.mkdir(parents=True,exist_ok=True)
    if not path.exists():path.write_bytes(payload)
    return path,sha


def detail_content(payload,provider):
    soup=BeautifulSoup(payload,'html.parser')
    selectors=['.bdView','.board-view','.board_view','.bbs_View','.BD_view','.bbsV_Content','.board_view_con','.view_cont','#content']
    body=next((soup.select_one(s) for s in selectors if soup.select_one(s)),soup)
    for node in body.select('script,style,nav,header,footer'):node.decompose()
    return body.get_text(' ',strip=True)


def pdf_links(payload,url,family=None,title=None):
    soup=BeautifulSoup(payload,'html.parser')
    links=[]
    for a in soup.select('a[href]'):
        name=a.get_text(' ',strip=True)
        href=a['href']
        if re.search(r'\.pdf\b',name,re.I) and not any(w in name for w in ['영문','English','eng_']):
            if href.startswith('javascript:'):continue
            links.append({'name':name,'url':urljoin(url,href)})
    # A full Korean release is preferred over a summary, data-only attachment or English copy.
    keywords={'GDP':['국내총생산','GDP'],'GNI':['국민소득'],'NATIONAL_ACCOUNTS':['국민계정'],
      'PPI':['생산자물가'],'BOP':['국제수지','BOP'],'CPI':['소비자물가'],
      'LABOR':['고용동향'],'INDUSTRY':['산업활동'],'HOUSING':['주택가격'],'TRADE':['수출입']}.get(family,[])
    def priority(item):
        compact=re.sub(r'\s+','',item['name'])
        relevance=sum(100 for word in keywords if word in compact)
        if title and '개편' in title and '개편' in compact:relevance+=100
        return (-relevance,'요약' in compact,'통계표' in compact,'보도' not in compact)
    links.sort(key=priority)
    return list({x['url']:x for x in links}.values())


def housing_preview_pdf(session,payload):
    """Follow REB's public StreamDocs viewer and its original-download route."""
    soup=BeautifulSoup(payload,'html.parser')
    candidates=[]
    for a in soup.select('[onclick]'):
        match=re.search(r"openDocView\('([0-9a-f]+)'\)",a['onclick'])
        if match and '.pdf' in a.parent.get_text().lower():candidates.append(match[1])
    if len(candidates)!=1:raise ValueError('Official housing PDF preview selection is ambiguous.')
    preview='https://www.reb.or.kr/reb/openDocView.do?fileKey='+candidates[0]
    public_get(session,preview)
    response=session.post('https://www.reb.or.kr/reb/docView.do',data={'fileKey':candidates[0]},timeout=(8,35))
    response.raise_for_status();metadata=response.json()
    if metadata.get('resultAt')!='Y':raise ValueError('Official preview unavailable.')
    endpoint='https://www.reb.or.kr/docview/v4/documents/'+metadata['docViewId']
    info=public_get(session,endpoint+'/info').json()
    if info.get('Security',{}).get('CopyingContents') is False:
        raise ValueError('Official preview prohibits copying content.')
    # This is the original-download route exposed by the public viewer SDK.
    pdf=public_get(session,endpoint+'/source').content
    if not pdf.startswith(b'%PDF-'):raise ValueError('Official preview returned no PDF.')
    return preview,pdf


def macro_store():
    con=duckdb.connect(str(duckdb_path("ecos.duckdb")))
    con.execute('''create table if not exists macro_documents(
      document_id varchar primary key,provider varchar,family varchar,external_url varchar,title varchar,
      published_date date,observed_at timestamptz,payload_hash varchar,page_ref varchar,
      attachment_ref varchar,attachment_url varchar,body_text varchar,extraction_status varchar);
      create table if not exists macro_release_rounds(
      release_key varchar,document_id varchar,period_key varchar,cycle varchar,release_stage varchar,
      primary key(release_key,document_id));
      create table if not exists macro_release_facts(
      document_id varchar,release_key varchar,period_key varchar,metric_code varchar,
      value decimal(38,12),unit varchar,comparison varchar,seasonal_adjustment varchar,
      extraction_basis varchar,primary key(document_id,release_key,period_key,metric_code));
      create table if not exists macro_archive_runs(
      run_id varchar primary key,started_at timestamptz,finished_at timestamptz,status varchar,
      documents_seen integer,new_documents integer,duplicate_documents integer,error_count integer);
    ''')
    return con


def stabilize_document_ids(con):
    """Keep PDF versions independent of changing website view counters."""
    con.execute('create table if not exists macro_document_id_aliases(old_id varchar primary key,new_id varchar)')
    rows=con.execute('select document_id,external_url,title,published_date,attachment_ref from macro_documents where attachment_ref is not null').fetchall()
    con.execute('begin')
    try:
        for old_id,url,title,published,path in rows:
            sha=hashlib.sha256(Path(path).read_bytes()).hexdigest()
            payload_hash=digest({'attachment':sha,'title':title,'published_date':str(published)})
            new_id=digest({'url':url,'hash':payload_hash})
            if new_id==old_id:continue
            if con.execute('select 1 from macro_documents where document_id=?',[new_id]).fetchone():
                con.execute('insert into macro_release_rounds select release_key,?,period_key,cycle,release_stage from macro_release_rounds where document_id=? on conflict do nothing',[new_id,old_id])
                con.execute('delete from macro_release_rounds where document_id=?',[old_id])
                # This migration runs before value extraction/publication; never discard existing parsed values.
                if con.execute('select 1 from macro_release_facts where document_id=?',[old_id]).fetchone():raise ValueError('Parsed document alias requires explicit reconciliation.')
                con.execute('delete from macro_documents where document_id=?',[old_id])
            else:
                con.execute('update macro_documents set document_id=?,payload_hash=? where document_id=?',[new_id,payload_hash,old_id])
                con.execute('update macro_release_rounds set document_id=? where document_id=?',[new_id,old_id])
                con.execute('update macro_release_facts set document_id=? where document_id=?',[new_id,old_id])
            con.execute('insert into macro_document_id_aliases values(?,?) on conflict do nothing',[old_id,new_id])
        con.execute('commit')
    except Exception:
        con.execute('rollback');raise


def download(families=None,limit=None,refresh=False):
    rows=json.loads((ROOT/'catalog.json').read_text(encoding='utf-8'))['rows']
    rows=[r for r in rows if source_title(r['title'],r['family'])]
    if families:rows=[r for r in rows if r['family'] in families]
    if limit:rows=rows[-limit:]
    cache_path=ROOT/'resource-cache.json'
    cache=json.loads(cache_path.read_text(encoding='utf-8')) if cache_path.exists() else {}
    run_id=str(uuid.uuid4());started=datetime.now(timezone.utc).isoformat()
    new=duplicate=network=0;errors=[]
    known_documents={};known_urls={}
    cache_lock=threading.Lock()
    pdf_lock=threading.Lock()
    def get_resource(session,url,suffix):
        nonlocal network
        with cache_lock:
            cached=cache.get(url)
        if not refresh and cached and Path(cached['path']).exists():
            return Path(cached['path']).read_bytes(),cached['path'],cached['hash']
        response=public_get(session,url)
        payload=response.content
        path,sha=snapshot_file(ROOT/'raw',payload,suffix)
        with cache_lock:
            network+=1
            cache[url]={'path':str(path),'hash':sha,'observed_at':datetime.now(timezone.utc).isoformat()}
            cache_path.write_text(canonical(cache)+'\n',encoding='utf-8')
        return payload,str(path),sha
    def prepare(row):
        nonlocal network
        known=known_urls.get(row['canonical_url'])
        cached=cache.get(row['canonical_url'])
        if not refresh and known and cached and row['family']!='NATIONAL_ACCOUNTS' and (row['family']!='HOUSING' or known[3]):
            did,sha,page_ref,attachment_ref,attachment_url,text=known
            if Path(page_ref).stem==cached['hash']:
                return did,sha,page_ref,attachment_ref,attachment_url,text,classify_release(row['title'],row['family'],text)
        with requests.Session() as session:
            payload,page_ref,page_hash=get_resource(session,row['canonical_url'],'.html')
            text=detail_content(payload,row['provider'])
            attachments=pdf_links(payload,row['canonical_url'],row['family'],row['title'])
            attachment_ref=attachment_url=None;attachment_hash=None
            if attachments:
                attachment_url=attachments[0]['url']
                pdf,attachment_ref,attachment_hash=get_resource(session,attachment_url,'.pdf')
                if not pdf.startswith(b'%PDF-'):raise ValueError('Official attachment is not a PDF.')
            elif row['family']=='HOUSING':
                attachment_url,pdf=housing_preview_pdf(session,payload)
                attachment_path,attachment_hash=snapshot_file(ROOT/'raw',pdf,'.pdf')
                attachment_ref=str(attachment_path)
                with cache_lock:
                    network+=4
                    cache[attachment_url]={'path':attachment_ref,'hash':attachment_hash,'observed_at':datetime.now(timezone.utc).isoformat()}
                    cache_path.write_text(canonical(cache)+'\n',encoding='utf-8')
            document_hash=digest({'attachment':attachment_hash,'title':row['title'],'published_date':row['published_date']}) if attachment_hash else digest({'page':page_hash})
            document_id=digest({'url':row['canonical_url'],'hash':document_hash})
            if document_id in known_documents:
                text=known_documents[document_id]
            elif attachment_ref:
                if pymupdf is not None:
                    with pdf_lock:
                        with pymupdf.open(stream=pdf,filetype='pdf') as reader:
                            text='\n\f\n'.join(p.get_text(sort=True) for p in reader)
                else:
                    reader=PdfReader(BytesIO(pdf))
                    text='\n'.join(p.extract_text() or '' for p in reader.pages)
            # Some historical PDFs contain malformed UTF-16 character mappings.
            # Preserve the original PDF and mark damaged text for numeric review.
            text=''.join('\ufffd' if 0xD800<=ord(character)<=0xDFFF else character for character in text)
            return (document_id,document_hash,page_ref,attachment_ref,attachment_url,text,classify_release(row['title'],row['family'],text))
    with macro_store() as con, ThreadPoolExecutor(max_workers=3) as executor:
        stabilize_document_ids(con)
        known_documents.update(con.execute('select document_id,body_text from macro_documents').fetchall())
        for did,url,sha,page_ref,attachment_ref,attachment_url,text in con.execute("select document_id,external_url,payload_hash,page_ref,attachment_ref,attachment_url,body_text from macro_documents where extraction_status<>'superseded_attachment_selection' order by observed_at").fetchall():
            known_urls[url]=(did,sha,page_ref,attachment_ref,attachment_url,text)
        futures={executor.submit(prepare,row):row for row in rows}
        con.execute('begin')
        for i,future in enumerate(as_completed(futures),1):
            row=futures[future]
            try:
                document_id,document_hash,page_ref,attachment_ref,attachment_url,text,rounds=future.result()
                exists=con.execute('select 1 from macro_documents where document_id=?',[document_id]).fetchone()
                stamp=datetime.now(timezone.utc).isoformat()
                con.execute('insert into macro_documents values(?,?,?,?,?,?,?,?,?,?,?,?,?) on conflict do nothing',
                  [document_id,row['provider'],row['family'],row['canonical_url'],row['title'],row['published_date'],stamp,
                   document_hash,page_ref,attachment_ref,attachment_url,text,'pdf_text_with_replacement' if '\ufffd' in text else 'pdf_text' if attachment_ref else 'html_text'])
                con.execute("update macro_documents set extraction_status='superseded_attachment_selection' where external_url=? and document_id<>? and attachment_url is distinct from ?",[row['canonical_url'],document_id,attachment_url])
                valid_keys={digest({'url':row['canonical_url'],'period':r['period_key'],'stage':r['release_stage']}) for r in rounds}
                for old_key, in con.execute('select release_key from macro_release_rounds where document_id=?',[document_id]).fetchall():
                    if old_key not in valid_keys:
                        if con.execute('select 1 from macro_release_facts where document_id=? and release_key=?',[document_id,old_key]).fetchone():raise ValueError('Parsed release stage requires explicit reconciliation.')
                        con.execute('delete from macro_release_rounds where document_id=? and release_key=?',[document_id,old_key])
                for r in rounds:
                    key=digest({'url':row['canonical_url'],'period':r['period_key'],'stage':r['release_stage']})
                    con.execute('insert into macro_release_rounds values(?,?,?,?,?) on conflict do nothing',
                      [key,document_id,r['period_key'],r['cycle'],r['release_stage']])
                if exists:duplicate+=1
                else:new+=1
            except (requests.RequestException,ValueError,KeyError,TypeError,PdfReadError,LimitReachedError,OSError) as error:
                errors.append({'family':row['family'],'url':row['canonical_url'],'code':type(error).__name__})
                print(f"Official archive: family={row['family']}, failed={type(error).__name__}",flush=True)
            if i%10==0 or i==len(rows):print(f'Official archive: processed={i}/{len(rows)}, new={new}, duplicate={duplicate}, network={network}',flush=True)
            if i%20==0:
                con.execute('commit');con.execute('begin')
        con.execute('commit')
        finished=datetime.now(timezone.utc).isoformat()
        status='succeeded' if not errors else 'partially_succeeded' if new or duplicate else 'failed'
        con.execute('insert into macro_archive_runs values(?,?,?,?,?,?,?,?)',[run_id,started,finished,status,len(rows),new,duplicate,len(errors)])
        for table in ['macro_documents','macro_release_rounds','macro_release_facts']:
            con.execute(f'copy {table} to ? (format parquet,compression zstd)',[str(ROOT/(table+'.parquet'))])
    manifest={'run_id':run_id,'status':status,'started_at':started,'finished_at':finished,
      'documents_requested':len(rows),'new_documents':new,'duplicate_documents':duplicate,
      'network_requests':network,'cache_replay':not refresh,'errors':errors,
      'pdf_text_pages_limit':'all pages; full PDF preserved','publication_time_precision':'date',
      'note':'Current copies of original publication documents; overwritten originals cannot be inferred.'}
    (ROOT/f'run-{run_id}.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(manifest,ensure_ascii=False),flush=True)


def probe():
    ROOT.mkdir(parents=True,exist_ok=True)
    with requests.Session() as session:
        for family,url in SEEDS.items():
            if family in ('CPI','LABOR','INDUSTRY'):continue
            try:
                response=public_get(session,url)
                (ROOT/f"probe-{family}.html").write_bytes(response.content)
                soup=BeautifulSoup(response.content,'html.parser')
                forms=[{'action':f.get('action'),'fields':[(e.get('name'),e.get('value')) for e in f.select('input[name],select[name]')]} for f in soup.select('form')]
                links=[{'title':a.get_text(' ',strip=True),'href':urljoin(response.url,a.get('href',''))} for a in soup.select('a[href]') if re.search('국민소득|국내총생산|생산자물가|국제수지|고용동향|소비자물가동향|산업활동동향|보도자료|보도/해명',a.get_text(' ',strip=True))]
                print(json.dumps({'family':family,'forms':forms,'links':links[-22:]},ensure_ascii=False),flush=True)
            except requests.RequestException:
                print(f"{family}: official source probe failed",flush=True)


def inspect_annual(benchmark=False):
    rows=json.loads((ROOT/'catalog.json').read_text(encoding='utf-8'))['rows']
    row=next(r for r in reversed(rows) if r['family']=='NATIONAL_ACCOUNTS' and (not benchmark or '기준년' in r['title']))
    with requests.Session() as session:
        response=public_get(session,row['canonical_url'])
        links=pdf_links(response.content,row['canonical_url'],row['family'],row['title'])
        if not links:raise ValueError('No annual report PDF found.')
        pdf=public_get(session,links[0]['url']).content
        path,_=snapshot_file(ROOT/'raw',pdf,'.pdf')
        reader=PdfReader(BytesIO(pdf))
        print(json.dumps({'title':row['title'],'path':str(path),'pages':len(reader.pages)},ensure_ascii=False))
        for i,page in enumerate(reader.pages[:15]):
            text=page.extract_text(extraction_mode='layout') or ''
            if benchmark:
                if i<2 or ('종전' in text and '수정' in text and '전기대비' in text):print(f'PAGE {i+1}\n'+text[:6500])
                continue
            if '경제성장률' in text or '경제활동별' in text or '국민소득' in text:
                print(f'PAGE {i+1}\n'+text[:8500])


def inspect_housing_preview():
    rows=json.loads((ROOT/'catalog.json').read_text(encoding='utf-8'))['rows']
    row=next(r for r in reversed(rows) if r['family']=='HOUSING')
    cache=json.loads((ROOT/'resource-cache.json').read_text(encoding='utf-8'))
    html=Path(cache[row['canonical_url']]['path']).read_text(encoding='utf-8')
    match=re.search(r"openDocView\('([0-9a-f]+)'\)",html)
    if not match:raise ValueError('Official preview key missing.')
    with requests.Session() as session:
        response=public_get(session,'https://www.reb.or.kr/reb/openDocView.do',{'fileKey':match[1]})
        path,_=snapshot_file(ROOT/'raw',response.content,'.html')
        soup=BeautifulSoup(response.content,'html.parser')
        print(json.dumps({'title':row['title'],'preview_response':str(path),
          'scripts':[s.get('src') for s in soup.select('script[src]')],
          'text':soup.get_text(' ',strip=True)[:120]},ensure_ascii=False))
        info=session.post('https://www.reb.or.kr/reb/docView.do',data={'fileKey':match[1]},timeout=(8,35))
        info.raise_for_status()
        metadata=info.json()
        snapshot_file(ROOT/'raw',info.content,'.json')
        print(json.dumps({'preview_metadata_keys':list(metadata.keys()),'result':metadata.get('resultAt')},ensure_ascii=False))
        if metadata.get('resultAt')=='Y':
            document_info=public_get(session,'https://www.reb.or.kr/docview/v4/documents/'+metadata['docViewId']+'/info')
            snapshot_file(ROOT/'raw',document_info.content,'.json')
            details=document_info.json()
            print(json.dumps({'document_info_keys':list(details.keys()),
              'permissions':{k:v for k,v in details.items() if any(w in k.lower() for w in ['author','permis','download'])}},ensure_ascii=False))
        adapter=public_get(session,'https://www.reb.or.kr/docview/adapter.js')
        (ROOT/'reb-viewer-adapter.js').write_bytes(adapter.content)
        viewer=public_get(session,'https://www.reb.or.kr/docview/view/sd')
        (ROOT/'reb-viewer.html').write_bytes(viewer.content)
        viewer_soup=BeautifulSoup(viewer.content,'html.parser')
        print(json.dumps({'viewer_scripts':[x['src'] for x in viewer_soup.select('script[src]')]},ensure_ascii=False))
        base=viewer_soup.select_one('base[href]')
        script_base=urljoin(viewer.url,base['href']) if base else viewer.url
        for x in viewer_soup.select('script[src]'):
            if not x['src'].startswith('main-es2015'):continue
            script_url=urljoin(script_base,x['src'])
            if urlparse(script_url).hostname not in ALLOW:continue
            script=public_get(session,script_url)
            snapshot_file(ROOT/'viewer-js',script.content,'.js')
