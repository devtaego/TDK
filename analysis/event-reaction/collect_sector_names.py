"""Read official public sector metadata using the local collector's credentials.

No key, token, authentication response or account data is saved or printed.
"""
from datetime import datetime
import hashlib
import json
from pathlib import Path
import time

import os

import requests

from analyze_daily import HERE,KST,write_json


def collect():
    env_path=os.environ.get('AIR_KIWOOM_ENV')
    if not env_path:
        raise SystemExit('AIR_KIWOOM_ENV 에 키움 키가 든 .env 파일 경로를 지정하세요. '
                         '저장소에는 절대경로와 키를 두지 않습니다.')
    source_root=Path(env_path).expanduser().parent
    values={}
    for line in Path(env_path).expanduser().read_text(encoding='utf-8-sig').splitlines():
        if '=' not in line or line.lstrip().startswith('#'):continue
        key,value=line.split('=',1)
        if key.strip() in ('KIWOOM_APPKEY','KIWOOM_SECRETKEY','KIWOOM_BASE'):
            values[key.strip()]=value.strip().strip('"').strip("'")
    if not values.get('KIWOOM_APPKEY') or not values.get('KIWOOM_SECRETKEY'):
        raise ValueError('Local collector credentials unavailable')
    base=values.get('KIWOOM_BASE','https://api.kiwoom.com').rstrip('/')
    if base!='https://api.kiwoom.com':raise ValueError('Only the official real-data metadata endpoint is allowed')
    session=requests.Session()
    token_response=session.post(base+'/oauth2/token',json={'grant_type':'client_credentials',
        'appkey':values['KIWOOM_APPKEY'],'secretkey':values['KIWOOM_SECRETKEY']},timeout=(8,30))
    token_response.raise_for_status()
    token=token_response.json().get('token')
    if not token:raise ValueError('Local collector authentication failed; no credentials were printed')
    results=[];names={}
    for market in ('0','1'):
        continuation=None;next_key=None
        for page in range(10):
            headers={'Content-Type':'application/json;charset=UTF-8','authorization':'Bearer '+token,'api-id':'ka10101'}
            if continuation=='Y':headers.update({'cont-yn':'Y','next-key':next_key})
            r=session.post(base+'/api/dostk/stkinfo',headers=headers,json={'mrkt_tp':market},timeout=(8,30))
            r.raise_for_status();body=r.json()
            if str(body.get('return_code'))!='0':raise ValueError('Official sector metadata request failed')
            rows=body.get('list')
            if not isinstance(rows,list):raise ValueError('Unexpected sector metadata contract')
            public_rows=[]
            for row in rows:
                code=str(row['code']).strip().zfill(3);name=str(row['name']).strip()
                if not name:raise ValueError('Missing official sector name')
                if code in names and names[code]!=name:raise ValueError('Conflicting sector names')
                names[code]=name
                public_rows.append({k:row.get(k) for k in ('marketCode','code','name','group')})
            results.append({'market':market,'page':page+1,'rows':public_rows,'response_sha256':hashlib.sha256(r.content).hexdigest()})
            continuation,next_key=r.headers.get('cont-yn'),r.headers.get('next-key')
            if continuation!='Y':break
            time.sleep(.35)
        else:raise ValueError('Unfinished sector metadata pagination')
        time.sleep(.35)
    files=sorted((source_root/'data/raw/index_daily').glob('*.parquet'))
    missing=[p.stem for p in files if p.stem not in names]
    if missing:raise ValueError('Local index codes missing from official metadata: '+','.join(missing))
    receipt={'api_id':'ka10101','source_url':base+'/api/dostk/stkinfo',
        'observed_at':datetime.now(KST).isoformat(),'requests':results,
        'local_file_count':len(files),'local_codes_matched':len(files),'missing_codes':missing,
        'name_temporality':'current official labels; not historical classification membership'}
    write_json(HERE/'sector_names.json',names)
    write_json(HERE/'sector-name-evidence.json',receipt)
    print(json.dumps({'local_codes_matched':len(files),'metadata_names':len(names),'missing_codes':missing},ensure_ascii=False))


if __name__=='__main__':
    try:collect()
    except requests.RequestException as exc:
        raise SystemExit(type(exc).__name__+': sector metadata request failed; sensitive details suppressed')
