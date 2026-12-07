"""NAVER news API live lookup only: no archive, rule analysis, or Supabase writes.

--check reports connection/schema status without exposing article content.
Without --check, the untouched API JSON is shown in the user's terminal.
"""
import argparse
import json
import os
from pathlib import Path
import sys

import requests

ROOT=Path(__file__).resolve().parent
ENDPOINTS={
    'developers':'https://openapi.naver.com/v1/search/news.json',
    'hub':'https://naverapihub.apigw.ntruss.com/search/v1/news',
}


def configuration(path):
    allowed={'NAVER_CLIENT_ID','NAVER_CLIENT_SECRET','NAVER_NEWS_API'}
    values={}
    try:
        lines=path.read_text(encoding='utf-8-sig').splitlines()
    except FileNotFoundError:
        lines=[]
    except (OSError,UnicodeError):
        raise RuntimeError('Could not read air-news/.env.') from None
    for line in lines:
        name,separator,value=line.partition('=')
        name=name.strip()
        if separator and name in allowed:
            if name in values:
                raise RuntimeError('Duplicate NAVER configuration entry. Credential values are suppressed.')
            value=value.strip()
            if len(value)>=2 and value[0]==value[-1] and value[0] in ('\"',"'"):
                value=value[1:-1]
            values[name]=value
    for name in allowed:
        if not values.get(name):
            values[name]=os.environ.get(name,'').strip()
    values['NAVER_NEWS_API']=values.get('NAVER_NEWS_API') or 'hub'
    if values['NAVER_NEWS_API'] not in ENDPOINTS:
        raise RuntimeError('NAVER_NEWS_API must be hub or developers.')
    if not values.get('NAVER_CLIENT_ID') or not values.get('NAVER_CLIENT_SECRET'):
        raise RuntimeError('Set NAVER_CLIENT_ID and NAVER_CLIENT_SECRET in air-news/.env. No API request was sent.')
    return values


def lookup(session,config,query,limit=20):
    if not query.strip() or not 1<=limit<=30:
        raise ValueError('Provide a query and a limit between 1 and 30.')
    mode=config['NAVER_NEWS_API']
    if mode not in ENDPOINTS:
        raise ValueError('Unknown NAVER API mode.')
    if mode=='hub':
        headers={'X-NCP-APIGW-API-KEY-ID':config['NAVER_CLIENT_ID'],
                 'X-NCP-APIGW-API-KEY':config['NAVER_CLIENT_SECRET']}
    else:
        headers={'X-Naver-Client-Id':config['NAVER_CLIENT_ID'],
                 'X-Naver-Client-Secret':config['NAVER_CLIENT_SECRET']}
    params=dict(query=query,display=limit,start=1,sort='date')
    if mode=='hub':
        params['format']='json'
    try:
        response=session.get(ENDPOINTS[mode],headers=headers,params=params,
                             timeout=(8,25),allow_redirects=False)
    except requests.RequestException:
        raise RuntimeError('NAVER API network failure. Credential-bearing exception details were suppressed.') from None
    if response.status_code!=200:
        raise RuntimeError(f'NAVER API HTTP {response.status_code}. Check credentials, API subscription and quota. Response body was discarded.')
    if any(config[name].encode() in response.content for name in ('NAVER_CLIENT_ID','NAVER_CLIENT_SECRET')):
        raise RuntimeError('NAVER response echoed a credential and was discarded.')
    try:
        result=response.json()
        if not isinstance(result,dict) or not isinstance(result['items'],list):
            raise ValueError
    except (ValueError,KeyError,TypeError):
        raise RuntimeError('NAVER API response shape was unexpected. Response content was not logged.') from None
    return response.content


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--query',default='한국은행 기준금리')
    parser.add_argument('--limit',type=int,default=20)
    parser.add_argument('--check',action='store_true',help='Only report connection status; do not show article content.')
    args=parser.parse_args()
    config=configuration(ROOT/'.env')
    with requests.Session() as session:
        payload=lookup(session,config,args.query,1 if args.check else args.limit)
    if args.check:
        print(json.dumps(dict(connected=True,api=config['NAVER_NEWS_API'],response_shape_valid=True,
                              article_content_logged=False,archived=False,classified=False,supabase_written=False)))
    else:
        # Preserve provider order, titles, URLs and data. No file/DB persistence.
        sys.stdout.buffer.write(payload+b'\n')


if __name__=='__main__':
    try:
        main()
    except (RuntimeError,ValueError) as exc:
        raise SystemExit(str(exc)) from None
