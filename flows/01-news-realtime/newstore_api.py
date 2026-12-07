"""Key-authenticated NewsStore metadata adapter. Never prints or persists keys.

Wire contract: publisher's current public newsList.json manual. Live validation
is still required with a key entitled to the selected analysis-data product.
"""
from datetime import datetime, timezone
import html
import json
import os
from pathlib import Path
import re
from urllib.parse import urlsplit

import requests

ENDPOINT='https://www.newstore.or.kr/api-newstore/v1/search/newsList.json'


def configured_api_key(env_file: Path, name='NEWSTORE_API_KEY'):
    """Read only the named key; no dotenv logging, interpolation or key copying."""
    try:
        lines=env_file.read_text(encoding='utf-8-sig').splitlines()
    except FileNotFoundError:
        lines=[]
    except (OSError,UnicodeError):
        raise RuntimeError('Could not read the news .env file.') from None
    values=[]
    for line in lines:
        field,separator,value=line.partition('=')
        if separator and field.strip()==name:
            value=value.strip()
            if len(value)>=2 and value[0]==value[-1] and value[0] in ('\"',"'"):
                value=value[1:-1]
            values.append(value.strip())
    if len(values)>1:
        raise RuntimeError('Define the news API credential only once in .env.')
    value=values[0] if values and values[0] else os.environ.get(name,'').strip()
    if not value:
        raise RuntimeError('NEWSTORE_API_KEY is missing. Add the approved NewsStore analysis-data API key to air-news/.env. No API request was sent.')
    return value


def request_parameters(policy,start,end,limit):
    if policy.get('endpoint_url')!=ENDPOINT:
        raise ValueError('News API credentials may only be sent to the documented NewsStore HTTPS endpoint.')
    names=policy.get('provider_names',[])
    codes=policy.get('provider_codes',[])
    if not names or not codes or not 1<=limit<=30:
        raise ValueError('Choose a licensed publisher and a sample limit from 1 to 30.')
    return dict(query=policy['query'], **{'from':str(start),'until':str(end)},
                provider=','.join(codes),sort=json.dumps({'date':'desc'},separators=(',',':')),
                return_from=0,return_size=limit,
                fields='news_id,title,published_at,dateline,enveloped_at,provider,provider_news_id,provider_link_page,byline')


def fetch_metadata(session,policy,start,end,limit,env_file):
    parameters=request_parameters(policy,start,end,limit)
    key=configured_api_key(env_file,policy['api_key_env'])
    # POST body avoids placing credentials in URLs, shell arguments or manifests.
    request_body=dict(parameters,apiKey=key)
    try:
        response=session.post(ENDPOINT,json=request_body,timeout=(8,35),allow_redirects=False)
    except requests.RequestException:
        raise RuntimeError('NewsStore HTTP/network failure. Credential-bearing exception details were suppressed.') from None
    if response.status_code==401:
        raise RuntimeError('NewsStore HTTP 401: authentication rejected. No response content was saved.')
    if response.status_code==403:
        raise RuntimeError('NewsStore HTTP 403: verify the key and selected publisher analysis-data entitlement. No response content was saved.')
    if response.status_code==429:
        raise RuntimeError('NewsStore HTTP 429: provider request quota exceeded. No automatic retry was made.')
    if response.status_code!=200:
        raise RuntimeError(f'NewsStore HTTP {response.status_code}. No credential-bearing response content was saved.')
    if key.encode() in response.content:
        raise RuntimeError('NewsStore response echoed the credential and was discarded.')
    return response.content,response.status_code


def parse_metadata(payload,policy,observed_at,normalize_url,stable_hash,kst):
    if len(payload)>8_000_000:
        raise ValueError('Oversized NewsStore API response.')
    try:
        data=json.loads(payload)
        result=data['return_object']
        rows=result['documents']
        total=int(result['total_hits'])
        if not isinstance(rows,list) or total<0:
            raise ValueError
    except (ValueError,KeyError,TypeError,UnicodeError):
        raise RuntimeError('NewsStore response does not match the documented return_object/documents contract. No raw error response was retained.') from None
    documents,errors=[],[]
    for position,row in enumerate(rows):
        try:
            publisher=row['provider']
            if publisher not in policy['provider_names']:
                raise ValueError('Unexpected publisher.')
            title=html.unescape(re.sub(r'<[^>]*>',' ',row['title'])).strip()
            article_id=str(row['news_id']).strip()
            if not title or not article_id:
                raise ValueError('Missing article identity.')
            published_text=row['published_at']
            published=datetime.fromisoformat(published_text.replace('Z','+00:00'))
            if published.tzinfo is None:
                # Documentation calls this UTC but example timestamps include
                # offsets. Do not guess if a live response omits its timezone.
                raise ValueError('Publication timezone missing.')
            published=published.astimezone(timezone.utc)
            if published>datetime.fromisoformat(observed_at):
                raise ValueError('Future publication time.')
            link=row.get('provider_link_page')
            if isinstance(link,list):
                if len(link)!=1:
                    raise ValueError('Ambiguous original article URL.')
                link=link[0]
            if not isinstance(link,str) or not link.strip():
                # The publisher documents that original links can be absent.
                # Never invent a publisher URL from the article ID.
                raise ValueError('Original publisher link unavailable.')
            url=normalize_url(link)
            host=urlsplit(url).hostname
            allowed=policy['provider_domains'][publisher]
            if host not in allowed:
                raise ValueError('Original URL publisher mismatch.')
            doc=dict(provider=policy['provider'],publisher=publisher,source_kind='news',external_id=article_id,
                     canonical_url=url,title=title,published_at=published.isoformat(),
                     published_date=str(published.astimezone(kst).date()),time_precision='second',
                     source_timezone=str(published_text[-6:]) if published_text[-1]!='Z' else 'UTC',
                     observed_at=observed_at,publication_time_basis='newstore_published_at',
                     source_enveloped_at=row.get('enveloped_at'),source_dateline=row.get('dateline'),
                     publisher_article_id=row.get('provider_news_id'),author=row.get('byline'),
                     metadata_attribution=policy['attribution'])
            doc['payload_hash']=stable_hash({k:doc[k] for k in ('title','canonical_url','published_at')})
            documents.append(doc)
        except (ValueError,KeyError,TypeError,AttributeError):
            errors.append(dict(error_code='INVALID_NEWSTORE_ITEM',error_message=f'Invalid or incomplete publisher metadata at item {position+1}.',retryable=False))
    import hashlib
    return documents,errors,dict(feed_items=len(rows),total_hits=total,encoding='utf-8',
                                response_sha256=hashlib.sha256(payload).hexdigest())
