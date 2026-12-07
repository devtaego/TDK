"""Yonhap decision bulletin metadata only; never archive news bodies."""
from datetime import datetime,timezone,timedelta
from pathlib import Path
import hashlib
import json
import re
from decimal import Decimal
from functools import lru_cache
from urllib.parse import urljoin,urlparse
import requests
from bs4 import BeautifulSoup

HERE=Path(__file__).resolve().parent
ROOT=HERE/'data/release-times/yonhap'
POLICY='yonhap-rate-first-bulletin-v1'
KST=timezone(timedelta(hours=9))


def canonical_url(url):
    match=re.fullmatch(r'https://www\.yna\.co\.kr/(?:amp/)?view/(AKR\d{17})(?:\?[^#]*)?',url)
    return 'https://www.yna.co.kr/view/'+match[1] if match else None


def decision_headline(title):
    return bool(re.match(r'^\[(?:1보|속보)\]',title) and '금리' in title
      and re.search(r'한은|한국은행|기준금리',title) and re.search(r'인상|인하|동결',title)
      and not re.search(r'예상|전망|가능성|종합|기자간담회|만장일치|소수의견|미국|연준|ECB|일본|영국|중국|유럽',title,re.I))


def parse_metadata(payload,url):
    soup=BeautifulSoup(payload,'html.parser')
    def meta(key):
        node=soup.find('meta',attrs={'property':key})
        return node.get('content') if node else None
    title=(meta('og:title') or '').removesuffix(' | 연합뉴스').strip()
    canon=canonical_url(meta('og:url') or '')
    if canon!=canonical_url(url):raise ValueError('Unexpected Yonhap canonical URL')
    visible=[x.get_text(' ',strip=True) for x in soup.select('.update-time')]
    return {'canonical_url':canon,'publisher':'연합뉴스','title':title,
      'decision_deck':' '.join(x.get_text(' ',strip=True) for x in soup.select('.tit-sub'))[:400],
      'datePublished':meta('article:published_time'),'dateModified':meta('article:modified_time'),
      'visible_publication_label':visible[0] if visible else None,
      'html_sha256':hashlib.sha256(payload).hexdigest()}


def validate(meta,decision):
    if meta.get('publisher')!='연합뉴스' or not canonical_url(meta.get('canonical_url','')):
        raise ValueError('Not a Yonhap original')
    if not decision_headline(meta['title']):raise ValueError('Not a decision flash/first bulletin')
    stamp=datetime.fromisoformat(meta['datePublished'])
    if stamp.tzinfo is None or stamp.utcoffset()!=KST.utcoffset(None):raise ValueError('Missing Korean timestamp offset')
    if stamp.date().isoformat()!=decision['date']:raise ValueError('Decision date mismatch')
    # The URL date is an independent guard against a later edition of an old story.
    if re.search(r'AKR(\d{8})',meta['canonical_url'])[1]!=stamp.strftime('%Y%m%d'):
        raise ValueError('Article identifier date mismatch')
    modified=meta.get('dateModified')
    if modified and datetime.fromisoformat(modified)<stamp:raise ValueError('Modification precedes publication')
    label=meta.get('visible_publication_label') or ''
    if label and stamp.strftime('%Y-%m-%d %H:%M') not in label:raise ValueError('Visible and machine publication clocks disagree')
    expected={'hike':'인상','cut':'인하','hold':'동결'}[decision['direction']]
    if expected not in meta['title']:raise ValueError('Decision direction mismatch')
    # Ignore percentage-point changes and select the destination of an arrow.
    pattern=r'(?<![\d.])(\d+(?:\.\d+)?)\s*%(?!\s*[pP포])'
    rates=re.findall(pattern,meta['title'])
    if not rates:
        rates=re.findall(r'(?:→|연\s*)(\d+(?:\.\d+)?)\s*%',meta.get('decision_deck',''))
    if not rates or Decimal(rates[-1])!=Decimal(decision['value']):raise ValueError('Decision rate missing or mismatched')
    return stamp


def read_cache():
    path=ROOT/'metadata-cache.json'
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else {'pages':{},'articles':{}}


def save_cache(cache):
    ROOT.mkdir(parents=True,exist_ok=True)
    (ROOT/'metadata-cache.json').write_text(json.dumps(cache,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')


def collect(limit=None,refresh=False):
    """Discover observed links on daily public sitemaps; store metadata, no bodies."""
    ROOT.mkdir(parents=True,exist_ok=True)
    decisions=json.loads((HERE/'data/official/verified-rate-decisions.json').read_text(encoding='utf-8'))['rows']
    cache=read_cache();network=0;errors=[]
    # Explicit public sitemap path was verified in probe.json. /search/ is disallowed.
    def fetch(url):
        response=requests.get(url,timeout=(8,25))
        response.raise_for_status()
        if urlparse(response.url).hostname!='www.yna.co.kr':raise ValueError('Unexpected publisher redirect')
        return response.content
    for decision in decisions[:limit]:
        day=decision['date'];prefix='https://www.yna.co.kr/sitemap/articles/'+day.replace('-','/')
        for part in (1,2):
            url=f'{prefix}-{part}.htm'
            if url in cache['pages'] and cache['pages'][url].get('parser_version')==2 and not refresh:continue
            if url in cache.get('failures',{}) and not refresh:continue
            try:
                network+=1;payload=fetch(url);soup=BeautifulSoup(payload,'html.parser')
                links={canonical_url(urljoin(url,a['href'])):a.get_text(' ',strip=True)
                  for a in soup.select('a[href]') if '금리' in a.get_text()}
                cache['pages'][url]={'url':url,'html_sha256':hashlib.sha256(payload).hexdigest(),
                  'observed_at':datetime.now(timezone.utc).isoformat(),'parser_version':2,
                  'links':[{'url':u,'title':t} for u,t in links.items() if u]}
                save_cache(cache)
            except (requests.RequestException,ValueError) as e:
                error={'date':day,'url':url,'error':type(e).__name__}
                errors.append(error);cache.setdefault('failures',{})[url]=error;save_cache(cache)
        links=[link for page in cache['pages'].values() for link in page['links'] if day.replace('-','') in link['url']]
        candidates={link['url'] for link in links if decision_headline(link['title'])}
        # The daily sitemap often omits bodyless first bulletins. Test at most four
        # predecessor identifiers of a discovered decision 2보; every HTTP result
        # must independently pass original canonical/date/headline/rate checks.
        for link in links:
            if not link['title'].startswith('[2보]') or not re.search('동결|인상|인하',link['title']):continue
            m=re.search(r'AKR(\d{8})(\d{4})(00002)$',link['url'])
            if m:
                for delta in (1,2,3,4):
                    candidates.add(f'https://www.yna.co.kr/view/AKR{m[1]}{int(m[2])-delta:04d}{m[3]}')
        seed_path=ROOT/'discovered-links.json'
        if seed_path.exists():
            candidates.update(x['url'] for x in json.loads(seed_path.read_text(encoding='utf-8'))
              if day.replace('-','') in x['url'])
        for url in sorted(candidates):
            if url in cache['articles'] and 'decision_deck' in cache['articles'][url] and not refresh:continue
            if url in cache.get('failures',{}) and not refresh:continue
            try:
                network+=1;payload=fetch(url);meta=parse_metadata(payload,url)
                meta['observed_at']=datetime.now(timezone.utc).isoformat()
                cache['articles'][url]=meta;save_cache(cache)
            except (requests.RequestException,ValueError) as e:
                error={'date':day,'url':url,'error':type(e).__name__}
                errors.append(error);cache.setdefault('failures',{})[url]=error;save_cache(cache)
        print(f'Yonhap {day}: {len(candidates)} flash/first-bulletin candidates',flush=True)
    result=select(decisions,cache)
    result['report'].update(network_requests=network,errors=errors)
    (ROOT/'rate-times.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(result['report'],ensure_ascii=False),flush=True)


def select(decisions,cache):
    rows=[];rejected=[];missing=[]
    for d in decisions:
        matches=[]
        for meta in cache['articles'].values():
            if d['date'].replace('-','') not in meta['canonical_url']:continue
            try:stamp=validate(meta,d)
            except (ValueError,TypeError,KeyError) as e:
                rejected.append({'date':d['date'],'url':meta['canonical_url'],'reason':str(e)});continue
            matches.append((stamp,meta))
        if not matches:missing.append(d['date']);continue
        stamp,meta=min(matches,key=lambda x:(x[0],x[1]['canonical_url']))
        # A small independent evidence capsule is retained, rather than the news HTML.
        capsule={'policy':POLICY,'metadata':meta,'decision_date':d['date'],'expected_rate':d['value'],
          'expected_direction':d['direction'],'selection':'earliest_verified_yonhap_bulletin_found',
          'candidate_count':len(matches),'official_decision_sha256':d['content_hash']}
        raw=json.dumps(capsule,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()
        sha=hashlib.sha256(raw).hexdigest();path=ROOT/'evidence'/f'{sha}.json';path.parent.mkdir(exist_ok=True)
        path.write_bytes(raw)
        rows.append({'date':d['date'],'release_at_kst':stamp.isoformat(),
          'release_at_utc':stamp.astimezone(timezone.utc).isoformat(),'time_precision':'second',
          'time_kind':'yonhap_first_bulletin_proxy','method':'yonhap_original_publication_metadata',
          'source_url':meta['canonical_url'],'publisher':'연합뉴스','headline':meta['title'],
          'publisher_date_published':meta['datePublished'],'publisher_date_modified':meta['dateModified'],
          'expected_rate':d['value'],'expected_direction':d['direction'],
          'raw_ref':str(path),'raw_sha256':sha,'html_sha256':meta['html_sha256'],
          'selection':capsule['selection'],'candidate_count':len(matches),'policy':POLICY})
    return {'report':{'policy':POLICY,'decisions':len(decisions),'verified':len(rows),'missing':missing,
      'direction_counts':{direction:sum(r['expected_direction']==direction for r in rows) for direction in ('hold','hike','cut')},
      'rejected':rejected,'storage_scope':'publication metadata only; news bodies are not archived',
      'first_public_posting_proven':False},'rows':rows}


@lru_cache(maxsize=1)
def verified_times():
    path=ROOT/'rate-times.json'
    if not path.exists():return {}
    result={}
    decisions={d['date']:d for d in json.loads((HERE/'data/official/verified-rate-decisions.json').read_text(encoding='utf-8'))['rows']}
    for row in json.loads(path.read_text(encoding='utf-8'))['rows']:
        raw=Path(row['raw_ref']).read_bytes()
        if hashlib.sha256(raw).hexdigest()!=row['raw_sha256']:raise ValueError('Yonhap evidence hash mismatch')
        capsule=json.loads(raw);stamp=validate(capsule['metadata'],decisions[row['date']])
        if stamp.isoformat()!=row['release_at_kst']:raise ValueError('Yonhap timestamp does not match evidence')
        expected=decisions[row['date']]
        if capsule['official_decision_sha256']!=expected['content_hash'] or any([
          row['policy']!=POLICY,row['publisher']!='연합뉴스',row['method']!='yonhap_original_publication_metadata',
          row['time_kind']!='yonhap_first_bulletin_proxy',row['time_precision']!='second',
          row['source_url']!=capsule['metadata']['canonical_url'],row['headline']!=capsule['metadata']['title'],
          row['publisher_date_published']!=capsule['metadata']['datePublished'],
          row['publisher_date_modified']!=capsule['metadata'].get('dateModified'),
          row['release_at_utc']!=stamp.astimezone(timezone.utc).isoformat(),
          row['expected_rate']!=expected['value'],row['expected_direction']!=expected['direction']]):
            raise ValueError('Yonhap evidence fields or official decision reference mismatch')
        result[row['date']]=row
    return result


def probe():
    ROOT.mkdir(parents=True,exist_ok=True)
    rows=[]
    with requests.Session() as session:
        for url in ['https://www.yna.co.kr/robots.txt',
                    'https://www.yna.co.kr/sitemap/articles/2022/01/14-1.htm',
                    'https://www.yna.co.kr/view/AKR20220414049400002']:
            response=session.get(url,timeout=(8,25))
            item={'url':url,'status':response.status_code,'size':len(response.content)}
            if response.ok:
                soup=BeautifulSoup(response.content,'html.parser')
                if url.endswith('robots.txt'):item['rules']=response.text[:12000]
                elif '/sitemap/' in url:
                    item['candidates']=[{'title':a.get_text(' ',strip=True),'url':urljoin(url,a['href'])}
                      for a in soup.select('a[href]') if '기준금리' in a.get_text()]
                else:
                    item['metadata']=[str(x) for x in soup.select('meta[property],meta[name]')
                      if re.search('title|date|time|url',str(x),re.I)]
                    item['clocks']=[x.get_text(' ',strip=True) for x in soup.select('time,.update-time')]
            rows.append(item)
    (ROOT/'probe.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(rows,ensure_ascii=False))
