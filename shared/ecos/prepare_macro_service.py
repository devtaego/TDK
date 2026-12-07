"""Export original release rounds published during the one-year service window."""
from datetime import date,datetime,timedelta,timezone
import json
from pathlib import Path
import re
import uuid
from urllib.parse import parse_qs,urlparse

import duckdb

from collect_indicators import canonical,digest,sql_literal
from official_release_archive import HERE,ROOT
from air_paths import duckdb_path


def publication_time(text,published):
    compact=re.sub(r'\s+','',text[:1500])
    year,month,day=published.year,published.month,published.day
    date_pattern=rf'(?:{year}(?:년|\.)?)?0?{month}(?:월|\.)0?{day}(?:일|\.)?'
    patterns=[r'이자료는'+date_pattern+r'(?:\([^)]*\))?([0-2]?\d):([0-5]\d)(?:이후|부터)',
              r'보도시점'+date_pattern+r'(?:\([^)]*\))?([0-2]?\d):([0-5]\d)',
              r'보도시점배포즉시배포'+date_pattern+r'(?:\([^)]*\))?([0-2]?\d):([0-5]\d)']
    for pattern in patterns:
        match=re.search(pattern,compact)
        if match and int(match[1])<24:
            return datetime(year,month,day,int(match[1]),int(match[2]),tzinfo=timezone(timedelta(hours=9))).isoformat()
    return None


def external_id(url):
    params=parse_qs(urlparse(url).query)
    return next((params[name][0] for name in ['nttId','list_no','nttSn'] if name in params),digest(url))


def main():
    lo,hi=date(2025,12,5),date(2026,12,4)
    documents=[]
    with duckdb.connect(str(duckdb_path("ecos.duckdb", must_exist=True)),read_only=True) as con:
        rows=con.execute('''select document_id,provider,family,external_url,title,published_date,observed_at,
          payload_hash,page_ref,attachment_ref,body_text from macro_documents
          where published_date between ? and ? and extraction_status not in ('superseded_attachment_selection','excluded_source_scope')
          order by family,published_date,document_id''',[lo,hi]).fetchall()
        for did,provider,family,url,title,published,observed,payload_hash,page_ref,attachment,text in rows:
            rounds=[]
            for release_key,period,cycle,stage in con.execute('select release_key,period_key,cycle,release_stage from macro_release_rounds where document_id=?',[did]).fetchall():
                facts=[]
                for r in con.execute('''select f.period_key,f.metric_code,cast(f.value as varchar),f.unit,f.comparison,
                  f.seasonal_adjustment,cast(f.rounding_tolerance as varchar),f.extraction_basis,c.status,
                  c.current_series_id,cast(c.current_value as varchar),c.current_content_hash
                  from macro_release_facts f join macro_reconciliations c using(document_id,release_key,period_key,metric_code)
                  where f.document_id=? and f.release_key=? order by f.period_key,f.metric_code''',[did,release_key]).fetchall():
                    facts.append(dict(zip(['period_key','metric_code','value','unit','comparison','seasonal_adjustment','rounding_tolerance',
                      'extraction_basis','comparison_status','current_series_id','current_value','current_content_hash'],r)))
                rounds.append({'release_key':release_key,'period_key':period,'cycle':cycle,'release_stage':stage,'facts':facts})
            published_at=publication_time(text,published)
            publisher='한국은행' if provider=='BOK' else '한국부동산원' if provider=='HOUSING' else '관세청' if provider=='TRADE' else '국가데이터처(구 통계청)'
            documents.append({'local_document_id':did,'provider':'official_macro_'+family.lower(),'publisher':publisher,
              'family':family,'external_id':external_id(url),'canonical_url':url,'title':title,'payload_hash':payload_hash,
              'published_date':str(published),'published_at':published_at,'time_precision':'minute' if published_at else 'date',
              'observed_at':observed.isoformat(),'raw_ref':attachment or page_ref,'rounds':rounds})
    now=datetime.now(timezone.utc).isoformat()
    batch={'run_id':str(uuid.uuid4()),'rule_version':'official-macro-values-v1','start':str(lo),'end':str(hi),'started_at':now,'documents':documents}
    path=ROOT/'service-batch.json'
    if path.exists():
        old=json.loads(path.read_text(encoding='utf-8'))
        if old['documents']==documents:batch=old
    path.write_text(canonical(batch)+'\n',encoding='utf-8')
    (ROOT/'service.sql').write_text('select air.sync_official_macro_releases('+sql_literal(canonical(batch))+'::jsonb);\n',encoding='utf-8')
    print(json.dumps({'documents':len(documents),'rounds':sum(len(d['rounds']) for d in documents),
      'values':sum(len(r['facts']) for d in documents for r in d['rounds']),
      'explicit_minute_publication_times':sum(d['published_at'] is not None for d in documents)}))


if __name__=='__main__':main()
