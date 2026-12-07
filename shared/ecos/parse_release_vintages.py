"""Extract explicitly stated release values; never substitute an ECOS current value."""
from datetime import date,datetime,timezone
from decimal import Decimal,ROUND_HALF_UP
import json
from pathlib import Path
import re
from pypdf import PdfReader

from collect_indicators import canonical,digest
from official_release_archive import ROOT,macro_store,detail_content,source_title

RULE='official-macro-values-v1'
NUMBER=r'([△−–－-]?\d[\d,]*(?:\.\d+)?)'


def numeric(text):
    return Decimal(text.replace(',','').replace('△','-').replace('−','-').replace('–','-').replace('－','-'))


def fact(metric,value,unit,comparison='level',adjustment='NSA',tolerance='0',basis='explicit_original_release'):
    return {'metric_code':metric,'value':str(value),'unit':unit,'comparison':comparison,
            'seasonal_adjustment':adjustment,'rounding_tolerance':str(tolerance),'extraction_basis':basis}


def delta_after(text,label,relation,metric,comparison,adjustment):
    """Match a named variable followed by an explicit comparison and signed rate."""
    for occurrence in re.finditer(label,text):
        window=text[occurrence.end():occurrence.end()+180]
        paragraph=re.search(r'[□○◦￭]',window)
        if paragraph:window=window[:paragraph.start()]
        other=re.search(r'실질국내총(?:생산|소득)|실질국민총소득|실질GNI|실질GDP|실질GDI',window)
        if other:window=window[:other.start()]
        match=re.search(relation+r'(?:는|으로|로)?'+NUMBER+r'%(?:포인트|p)?([^\d%]{0,15})',window)
        if match:
            # A percentage-point change is not a percentage growth rate.
            if re.match(r'(?:포인트|p)',window[match.end(1)+1:]):continue
            value=numeric(match[1])
            direction=re.search(r'감소|하락|축소|증가|상승|성장|확대',match[2])
            if direction is None:
                paired=re.match(r',?(?:전월대비|전년동월대비)'+NUMBER+r'%각각(감소|하락|축소|증가|상승|성장|확대)',window[match.end(1)+1:])
                if paired:direction=re.search(r'감소|하락|축소|증가|상승|성장|확대',paired[0])
            if direction and direction[0] in ('감소','하락','축소'):value=-abs(value)
            return fact(metric,value,'%',comparison,adjustment,'0.05')
    return None


def population_thousands(text):
    match=re.search(r'취업자(?:는|수는|수:|수|:)?(\d[\d,]*)만(?:([\d,]+)(?:천|,?000)?)?명',text)
    if not match:
        explicit=re.search(r'취업자(?:는|수는|수:|수|:)?(\d[\d,]*(?:\.\d+)?)천명',text)
        return numeric(explicit[1]) if explicit else None
    # e.g. 2,917만 9천명 = 29,179천명; 9,000명 also appears in transcripts.
    base=Decimal(match[1].replace(',',''))*10
    tail=match[2]
    if tail:
        tail_value=Decimal(tail.replace(',',''))
        suffix=text[match.start():match.end()]
        base+=tail_value if '천' in suffix else tail_value/1000
    return base


def extract_values(family,text,cycle):
    text=re.sub(r'\s+','',text).replace('％','%')
    result=[]
    def add(value):
        if value and value['metric_code'] not in {x['metric_code'] for x in result}:result.append(value)
    qoq=r'(?:전기대비|전분기대비)';yoy=r'전년동기대비';mom=r'전월대비'
    if family in ('GDP','GNI','NATIONAL_ACCOUNTS'):
        if cycle=='Q':
            for label,prefix in [(r'실질국내총생산(?:\(GDP\))?|실질GDP','KR_GDP'),(r'실질국민총소득(?:\(GNI\))?|실질GNI','KR_GNI')]:
                add(delta_after(text,label,qoq,prefix+'_QOQ','qoq','SA'))
                add(delta_after(text,label,yoy,prefix+'_YOY','yoy','NSA'))
            add(delta_after(text,r'민간소비',qoq,'KR_PRIVATE_CONSUMPTION_QOQ','qoq','SA'))
            add(delta_after(text,r'민간소비',yoy,'KR_PRIVATE_CONSUMPTION_YOY','yoy','NSA'))
        # Annual reports can contain multiple years and stages. Their tables are
        # parsed with explicit year headers separately; do not copy a headline to both years.
    if family in ('CPI','PPI'):
        label='소비자물가지수' if family=='CPI' else '생산자물가지수'
        prefix='KR_'+family
        add(delta_after(text,label,mom,prefix+'_MOM','mom','NSA'))
        add(delta_after(text,label,r'전년동월대비',prefix+'_YOY','yoy','NSA'))
        index=re.search(label+r'(?:는|:)?(\d{2,3}\.\d+)(?:\((20\d{2})=100\))?',text)
        if index:
            base=index[2] or (re.search(r'(20\d{2})=100',text).group(1) if re.search(r'(20\d{2})=100',text) else None)
            if base:add(fact(prefix+'_INDEX',numeric(index[1]),base+'=100',tolerance='0.005'))
    if family=='LABOR':
        employed=population_thousands(text)
        if employed is not None:add(fact('KR_EMPLOYED_NSA',employed,'천명',tolerance='0.5'))
        # The full report includes both 15+ and OECD 15-64 rates; only explicit 15+ is accepted.
        match=re.search(r'(?<!청년층)(?<!청년)실업률(?:은|:|이)?'+NUMBER+r'%',text)
        if match:add(fact('KR_UNEMPLOYMENT_RATE_NSA',numeric(match[1]),'%',tolerance='0.05'))
        # The adult narrative ties employment and its rate in one paragraph.
        # Never cross a bullet into the separate OECD/seasonally-adjusted series.
        match=re.search(r'(?:15세이상)?취업자는[^□○]{0,120}?고용률은'+NUMBER+r'%',text)
        if match:add(fact('KR_EMPLOYMENT_RATE_NSA',numeric(match[1]),'%',tolerance='0.05'))
        match=re.search(r'경제활동참가율(?:은|:|이)?'+NUMBER+r'%',text)
        if match:add(fact('KR_PARTICIPATION_RATE_NSA',numeric(match[1]),'%',tolerance='0.05'))
    if family=='BOP' and cycle=='M':
        match=re.search(r'경상수지(?:는|:)?'+NUMBER+r'억달러(흑자|적자)',text)
        if match:
            value=numeric(match[1])*100
            if match[2]=='적자':value=-abs(value)
            precision=Decimal(1).scaleb(-len(match[1].partition('.')[2]))*50
            add(fact('KR_CURRENT_ACCOUNT',value,'백만달러',tolerance=precision))
    if family=='TRADE' and cycle=='M':
        for label,metric in [('수출','KR_EXPORTS'),('수입','KR_IMPORTS')]:
            match=re.search(label+r'(?:은|는|액은|액|규모는)?(?:.{0,35}?증가한|.{0,35}?감소한)?'+NUMBER+r'억달러',text[:4500])
            if match:
                tolerance=Decimal(1).scaleb(-len(match[1].partition('.')[2]))*50000
                add(fact(metric,numeric(match[1])*100000,'천불',tolerance=tolerance))
    if family=='INDUSTRY':
        for label,metric,adjustment in [(r'전산업생산(?:은|이|의)?','KR_ALL_INDUSTRY_PRODUCTION','SA'),(r'제조업생산(?:은|이|의)?','KR_MANUFACTURING_PRODUCTION','SA'),(r'소매판매(?:는|가|의)?','KR_RETAIL_SALES','SA'),(r'제조업재고(?:는|가|의)?','KR_MANUFACTURING_INVENTORIES','SA')]:
            add(delta_after(text,label,mom,metric+'_MOM','mom',adjustment))
    if family=='HOUSING':
        # The overview table's first national column is the sales MoM rate.
        # Keep its explicit sign; arrows in the nearby chart are graphics.
        match=re.search(r'전국\(TheWholeCountry\)([△−–－-]?\d+\.\d{2})',text)
        if not match:
            match=re.search(r'매매가격동향(?:개황\(Overview\)|주택가격동향){0,2}전국'+NUMBER+r'%',text)
        if match:add(fact('KR_HOUSE_PRICE_ALL_NATIONAL_MOM',numeric(match[1]),'%','mom','NSA','0.005'))
    return result


def compare_current(con,period,value):
    metric=value['metric_code'];comparison=value['comparison']
    series=metric
    derivation={'KR_CPI_MOM':('KR_CPI_INDEX',1),'KR_CPI_YOY':('KR_CPI_INDEX',12),
      'KR_PPI_MOM':('KR_PPI_INDEX',1),'KR_PPI_YOY':('KR_PPI_INDEX',12),
      'KR_ALL_INDUSTRY_PRODUCTION_MOM':('KR_ALL_INDUSTRY_PRODUCTION_SA',1),
      'KR_MANUFACTURING_PRODUCTION_MOM':('KR_MANUFACTURING_PRODUCTION_SA',1),
      'KR_RETAIL_SALES_MOM':('KR_RETAIL_SALES_REAL_SA',1),
      'KR_HOUSE_PRICE_ALL_NATIONAL_MOM':('KR_HOUSE_PRICE_ALL_NATIONAL',1),
      'KR_MANUFACTURING_INVENTORIES_MOM':('KR_MANUFACTURING_INVENTORIES_SA',1)}
    if metric in derivation:series=derivation[metric][0]
    row=con.execute('select value,unit,content_hash from indicator_observations where series_id=? and period_key=?',[series,period]).fetchone()
    if not row:return {'status':'current_period_unavailable','series_id':series,'current_value':None,'content_hash':None}
    current,unit,content_hash=row
    if metric in derivation:
        if not re.fullmatch(r'\d{6}',period):return {'status':'comparison_period_unsupported','series_id':series,'current_value':None,'content_hash':content_hash}
        lag=derivation[metric][1];n=int(period[:4])*12+int(period[4:])-1-lag
        previous=con.execute('select value from indicator_observations where series_id=? and period_key=?',[series,f'{n//12}{n%12+1:02d}']).fetchone()
        if not previous or previous[0]==0:return {'status':'comparison_baseline_unavailable','series_id':series,'current_value':None,'content_hash':content_hash}
        current=(current/previous[0]-1)*100;unit='%'
    if unit!=value['unit']:status='not_comparable_unit_or_base'
    else:
        delta=abs(current-Decimal(value['value']))
        status='exact_match' if delta==0 else 'rounded_match' if delta<=Decimal(value['rounding_tolerance']) else 'differs_from_current_snapshot'
    return {'status':status,'series_id':series,'current_value':str(current),'content_hash':content_hash}


def annual_revision_values(text,year):
    """Read the explicitly labelled revised half of a 5+5-column GDP table."""
    heading=re.search(rf'{year}년\s*\(종전\)\s*{year}년\s*\(수정\)',text)
    if not heading:return []
    block=text[heading.end():]
    following=re.search(r'20\d{2}년\s*\(종전\)',block)
    if following:block=block[:following.start()]
    if len(re.findall('연간',block[:150]))!=2:return []
    rows=[]
    for label,metric,adj,comparison in [('전기대비','KR_GDP_QOQ','SA','qoq'),('전년동기대비','KR_GDP_YOY','NSA','yoy')]:
        match=re.search(label+r'(?:\(SA\))?\s*(?:\(\s*%\s*\))?\s*([^￭\n]*(?:\n[^￭\n]*)?)',block)
        if not match:continue
        values=re.findall(r'(?<![\d.])[-△−]?\d+\.\d+(?![\d.])',match[1])
        if len(values)!=10:continue
        for q,value in enumerate(values[5:9],1):
            rows.append({'period_key':f'{year}Q{q}',**fact(metric,numeric(value),'%',comparison,adj,'0.05','explicit_annual_revision_table_revised_columns')})
    return rows


def parse_archive():
    with macro_store() as con:
        con.execute('''alter table macro_release_facts add column if not exists rounding_tolerance decimal(38,12);
          create table if not exists macro_reconciliations(
          document_id varchar,release_key varchar,period_key varchar,metric_code varchar,status varchar,
          current_series_id varchar,current_value decimal(38,12),current_content_hash varchar,
          primary key(document_id,release_key,period_key,metric_code));''')
        for did,title,family in con.execute('select document_id,title,family from macro_documents').fetchall():
            if not source_title(title,family):
                con.execute("update macro_documents set extraction_status='excluded_source_scope' where document_id=?",[did])
        rows=con.execute('''select d.document_id,d.family,r.release_key,r.period_key,r.cycle,r.release_stage,d.body_text,d.attachment_ref,d.page_ref,d.provider
          from macro_documents d join macro_release_rounds r using(document_id)
          where d.extraction_status not in ('superseded_attachment_selection','pdf_text_with_replacement','excluded_source_scope')
          order by d.published_date,r.period_key''').fetchall()
        report=[];inserted=0
        # These are derived outputs only. Rebuild atomically to remove facts no
        # longer supported by a revised parser; the archived sources stay intact.
        con.execute('begin')
        con.execute('delete from macro_reconciliations')
        con.execute('delete from macro_release_facts')
        for document,family,key,period,cycle,stage,text,attachment,page_ref,provider in rows:
            values=extract_values(family,text,cycle)
            # A few original PDFs draw their numbers as paths. The same official
            # page supplies accessible numeric headlines; use those for missing
            # fields only, preserving the archived HTML hash as extraction basis.
            expected={'CPI':{'KR_CPI_MOM','KR_CPI_YOY'},
              'LABOR':{'KR_EMPLOYED_NSA','KR_UNEMPLOYMENT_RATE_NSA','KR_EMPLOYMENT_RATE_NSA','KR_PARTICIPATION_RATE_NSA'},
              'HOUSING':{'KR_HOUSE_PRICE_ALL_NATIONAL_MOM'},
              'INDUSTRY':{'KR_ALL_INDUSTRY_PRODUCTION_MOM','KR_MANUFACTURING_PRODUCTION_MOM','KR_RETAIL_SALES_MOM','KR_MANUFACTURING_INVENTORIES_MOM'}}
            if family in expected and not expected[family]<={v['metric_code'] for v in values}:
                html_text=detail_content(Path(page_ref).read_bytes(),provider)
                for value in extract_values(family,html_text,cycle):
                    if value['metric_code'] not in {v['metric_code'] for v in values}:
                        value['extraction_basis']='explicit_original_release_html:'+Path(page_ref).stem
                        values.append(value)
            if family=='NATIONAL_ACCOUNTS' and cycle=='A':
                values=annual_revision_values(text,period)
            for value in values:
                fact_period=value.get('period_key',period)
                con.execute('''insert into macro_release_facts values(?,?,?,?,?,?,?,?,?,?) on conflict
                  (document_id,release_key,period_key,metric_code) do update set value=excluded.value,
                  unit=excluded.unit,extraction_basis=excluded.extraction_basis,rounding_tolerance=excluded.rounding_tolerance''',
                  [document,key,fact_period,value['metric_code'],value['value'],value['unit'],value['comparison'],
                   value['seasonal_adjustment'],RULE+':'+value['extraction_basis'],value['rounding_tolerance']])
                compared=compare_current(con,fact_period,value)
                con.execute('''insert into macro_reconciliations values(?,?,?,?,?,?,?,?) on conflict
                  (document_id,release_key,period_key,metric_code) do update set status=excluded.status,
                  current_series_id=excluded.current_series_id,current_value=excluded.current_value,current_content_hash=excluded.current_content_hash''',
                  [document,key,fact_period,value['metric_code'],compared['status'],compared['series_id'],compared['current_value'],compared['content_hash']])
                inserted+=1
            report.append({'document_id':document,'family':family,'period_key':period,'release_stage':stage,'facts':len(values)})
        con.execute('commit')
        for table in ['macro_release_facts','macro_reconciliations']:
            con.execute(f'copy {table} to ? (format parquet,compression zstd)',[str(ROOT/(table+'.parquet'))])
        result={'generated_at':datetime.now(timezone.utc).isoformat(),'rule_version':RULE,'release_rounds':len(rows),
          'parsed_facts':con.execute('select count(*) from macro_release_facts').fetchone()[0],
          'comparisons':dict(con.execute('select status,count(*) from macro_reconciliations group by status').fetchall()),
          'family_coverage':[{'family':f,'rounds':sum(x['family']==f for x in report),'rounds_with_facts':sum(x['facts']>0 for x in report if x['family']==f)} for f in sorted({x['family'] for x in report})],
          'rounds':report,'semantics':'Current copies of original release documents; differences from ECOS latest snapshots are retained, not overwritten.'}
    (ROOT/'value-verification.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({k:v for k,v in result.items() if k!='rounds'},ensure_ascii=False))


if __name__=='__main__':parse_archive()
