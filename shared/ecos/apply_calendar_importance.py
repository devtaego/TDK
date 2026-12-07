"""Enrich the handoff's economic datasets with sourced calendar importance.

Existing empirical ``stars``, values, hashes and row order are preserved.
Run after collection/reanalysis; raw receipts and price/control/model data stay immutable.
"""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

HERE = Path(__file__).resolve().parent
RULE = 'calendar-importance-v1'
SOURCE = 'https://globalmonitor.einfomax.co.kr/eco/master'
PREFIX = 'importance_'

def dump(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')

def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for b in iter(lambda:f.read(1024*1024), b''): h.update(b)
    return h.hexdigest()

def make_rule(ids, items, basis, note, country='kr'):
    observed = {s for i in ids for s in items[i]['stars_observed']}
    if len(observed) != 1: raise ValueError(f'Ambiguous source stars: {ids}')
    return dict(importance_stars=observed.pop(), importance_basis=basis,
        importance_source=SOURCE, importance_event_ids=','.join(ids),
        importance_source_country=country, importance_rule_version=RULE,
        importance_note=note, importance_is_proxy=basis in ('related_indicator_proxy','cross_country_proxy'))

def build_mapping(root, housing_proxy=False):
    items = {r['event_id']:r for r in json.loads((root/'evidence/importance/korea-calendar/items.json').read_text(encoding='utf-8'))}
    def r(ids, basis='release_group', note='발표 묶음 중요도; 세부 지표의 독립 별점이 아님'):
        return make_rule(ids.split(','), items, basis, note)
    families = {
        'RATE':r('473','calendar_indicator','금통위 기준금리 결정'),
        'CPI':r('467,744'), 'PPI':r('648,747'),
        'GDP':r('471,745'),
        'GNI':r('471,745','related_indicator_proxy','GNI 전용 별점 없음; 관련 GDP 발표 중요도를 대용'),
        'NATIONAL_ACCOUNTS':r('471,745','release_group','국민계정의 대표 GDP 발표 중요도'),
        'LABOR':r('469','release_group','고용동향 묶음의 대표 계절조정 실업률 중요도; NSA와 동일 수치라는 뜻이 아님'),
        'INDUSTRY':r('472,746','release_group','산업활동 발표의 대표 광공업생산 중요도'),
        'TRADE':r('470,1291,1316'), 'TRADE_FINAL':r('470,1291,1316'), 'TRADE_DETAIL':r('470,1291,1316'),
        'BOP':r('789','release_group','경상수지 발표 중요도; 원천 표기는 계절조정, ECOS 수치는 원계열이므로 수치 동일성 매핑이 아님'),
    }
    if housing_proxy:
        us = {r['event_id']:r for r in json.loads((root/'evidence/importance/us-calendar-items.json').read_text(encoding='utf-8'))}
        families['HOUSING'] = make_rule(['1287','897','327'],us,'cross_country_proxy',
            '한국 원천 별점 없음. 사용자 선택으로 미국 FHFA 주택가격지수 별 1개를 임시 대용; 국가/기관/방법론이 다름','us')
    else:
        families['HOUSING'] = dict(importance_stars=None,importance_basis='unavailable_in_source',
            importance_source=SOURCE,importance_event_ids='',importance_source_country='kr',
            importance_rule_version=RULE,importance_note='한국 캘린더 2021-12-06~2026-12-06에 해당 항목 없음',importance_is_proxy=False)
    definitions = json.loads((HERE/'series-registry.json').read_text(encoding='utf-8'))['definitions']
    series = {}
    for d in definitions:
        key = d['series_id']
        if key == 'BOK_BASE_RATE': rule = families['RATE']
        elif key.startswith('KR_CPI'): rule = families['CPI']
        elif key.startswith('KR_PPI'): rule = families['PPI']
        elif key.startswith('KR_GDP'): rule = families['GDP']
        elif key.startswith('KR_GNI'): rule = families['GNI']
        elif key.startswith('KR_PRIVATE_CONSUMPTION'): rule = r('471,745','release_group','GDP 지출항목인 민간소비; GDP 발표 중요도 상속')
        elif key.startswith('KR_RETAIL_SALES'): rule = r('474')
        elif key.startswith(('KR_ALL_INDUSTRY','KR_MANUFACTURING')): rule = families['INDUSTRY']
        elif key == 'KR_EXPORTS': rule = r('1316')
        elif key == 'KR_IMPORTS': rule = r('1291')
        elif key == 'KR_CURRENT_ACCOUNT': rule = families['BOP']
        elif key.startswith('KR_HOUSE_PRICE'): rule = families['HOUSING']
        elif d['type_code'] == 'MACRO_RELEASE.LABOR': rule = families['LABOR']
        else: raise ValueError(f'Unmapped series: {key}')
        series[key] = dict(rule)
    metrics = dict(series)
    for key,family in [('KR_CPI_MOM','CPI'),('KR_CPI_YOY','CPI'),('KR_PPI_MOM','PPI'),('KR_PPI_YOY','PPI'),
        ('KR_ALL_INDUSTRY_PRODUCTION_MOM','INDUSTRY'),('KR_MANUFACTURING_PRODUCTION_MOM','INDUSTRY'),
        ('KR_MANUFACTURING_INVENTORIES_MOM','INDUSTRY'),('KR_HOUSE_PRICE_ALL_NATIONAL_MOM','HOUSING')]:
        metrics[key] = families[family]
    metrics['KR_RETAIL_SALES_MOM'] = r('474','calendar_indicator','소매판매 전월비')
    return dict(rule_version=RULE, source=SOURCE, interpretation='Static calendar priority; not causal impact, sector effect, or point-in-time rating history',
        source_window=['2021-12-06','2026-12-06'], families=families, series=series, metrics=metrics)

def enrich(frame, rules):
    out = frame.copy()
    for key in rules[0]:
        values = [r[key] for r in rules]
        out[key] = pd.array(values, dtype='Int64') if key == 'importance_stars' else values
    return out

def choose(frame, mapping, path, documents):
    for column, group in [('series_id','series'),('metric_code','metrics'),('analysis_family','families'),('family','families')]:
        if column in frame:
            unknown = set(frame[column].dropna()) - set(mapping[group])
            if unknown: raise ValueError(f'Unmapped {column} in {path}: {unknown}')
            if frame[column].isna().any(): raise ValueError(f'Missing {column}: {path}')
            return [mapping[group][x] for x in frame[column]]
    if 'document_id' in frame and 'ecos' in path.parts:
        return [mapping['families'][documents[x]] for x in frame['document_id']]
    if any(s in path.as_posix() for s in ('policy-rate','policy-decisions','daily_rates','rate-decision-documents','air-bok-rate-pilot','/decisions.parquet')):
        return [mapping['families']['RATE']] * len(frame)
    return None

def apply(root, mapping):
    docs = pd.read_parquet(root/'parquet/ecos/data/official-macro/macro_documents.parquet',columns=['document_id','family'])
    documents = dict(zip(docs.document_id,docs.family))
    calendar = pd.read_parquet(root/'parquet/reaction/data/full-ecos-v2/full_release_calendar.parquet',columns=['calendar_key','analysis_family'])
    calendar_rules = {r.calendar_key:mapping['families'][r.analysis_family] for r in calendar.itertuples()}
    report = []
    backup = root.parent/'artifacts/importance-backup'
    for base in ('ecos','reaction'):
        for path in sorted((root/'parquet'/base).rglob('*.parquet')):
            schema = pq.read_schema(path)
            # Comparison controls, price inputs, model parameters and overlap edges have no independent indicator rating.
            if not ({'series_id','metric_code','analysis_family','family'} & set(schema.names)) and base == 'reaction' and path.name != 'daily_bundle_observations.parquet': continue
            frame = pd.read_parquet(path)
            if path.name == 'daily_bundle_observations.parquet':
                rules=[]
                definite_scores=[]
                possible_scores=[]
                for row in frame.itertuples():
                    definite=[calendar_rules[k] for k in json.loads(row.definite_calendar_keys)]
                    possible=[calendar_rules[k] for k in json.loads(row.possible_calendar_keys)]
                    components=definite+possible
                    if not components: raise ValueError('Bundle has no source release')
                    valid=[r['importance_stars'] for r in components if r['importance_stars'] is not None]
                    out=dict(components[0])
                    out.update(importance_stars=max(valid) if valid else None,importance_basis='bundle_max_including_possible',
                        importance_event_ids=','.join(sorted({i for r in components for i in r['importance_event_ids'].split(',') if i})),
                        importance_source_country=','.join(sorted({r['importance_source_country'] for r in components})),
                        importance_is_proxy=any(r['importance_is_proxy'] for r in components),
                        importance_note='확정·가능 발표 묶음의 최대 별점. 시각 불확실성은 원래 definite/possible 키를 참조')
                    rules.append(out)
                    definite_scores.append(max((r['importance_stars'] for r in definite if r['importance_stars'] is not None),default=None))
                    possible_scores.append(max((r['importance_stars'] for r in possible if r['importance_stars'] is not None),default=None))
            else:
                rules = choose(frame,mapping,path,documents)
            if rules is None: raise ValueError(f'Economic file not classified: {path}')
            if not rules: continue
            enriched = enrich(frame,rules)
            if path.name == 'daily_bundle_observations.parquet':
                enriched['importance_definite_stars']=pd.array(definite_scores,dtype='Int64')
                enriched['importance_possible_stars']=pd.array(possible_scores,dtype='Int64')
            # Compare every original non-enrichment column, including empirical stars.
            original = [c for c in frame if not c.startswith(PREFIX)]
            pd.testing.assert_frame_equal(frame[original],enriched[original])
            prior_hash = sha(path)
            prior_backup = backup/path.relative_to(root)
            if not prior_backup.exists():
                prior_backup.parent.mkdir(parents=True,exist_ok=True)
                shutil.copy2(path,prior_backup)
            stage = path.with_suffix('.parquet.tmp')
            table = pa.Table.from_pandas(enriched,preserve_index=False)
            metadata = dict(table.schema.metadata or {})
            metadata[b'calendar_importance'] = json.dumps({'rule':RULE,'source':SOURCE,'mapping':'evidence/importance/mapping.json'},ensure_ascii=False).encode()
            pq.write_table(table.replace_schema_metadata(metadata),stage,compression='zstd')
            after = pd.read_parquet(stage)
            pd.testing.assert_frame_equal(frame[original],after[original])
            assert set(after.importance_stars.dropna().astype(int)) <= {1,2,3}
            stage.replace(path)
            report.append(dict(path=path.relative_to(root).as_posix(),rows=len(frame),
                scored=int(after.importance_stars.notna().sum()),unscored=int(after.importance_stars.isna().sum()),
                before_sha256=prior_hash,after_sha256=sha(path),original_columns_preserved=True,
                basis_counts=dict(Counter(after.importance_basis))))
    return report

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--data-root',type=Path,required=True)
    p.add_argument('--housing-proxy',action=argparse.BooleanOptionalAction,default=None,help='Persisted user choice; US proxy only when explicitly selected')
    a=p.parse_args()
    root=a.data_root.resolve()
    if a.housing_proxy is None:
        previous=root/'evidence/importance/mapping.json'
        a.housing_proxy=previous.exists() and json.loads(previous.read_text(encoding='utf-8'))['families']['HOUSING']['importance_basis']=='cross_country_proxy'
    mapping=build_mapping(root,a.housing_proxy)
    dump(HERE/'calendar-importance-map.json',mapping)
    dump(root/'evidence/importance/mapping.json',mapping)
    # Metadata lives outside identity-bearing ECOS definitions to preserve series identity.
    registry=json.loads((HERE/'series-registry.json').read_text(encoding='utf-8'))
    registry['importance_rule_version']=RULE
    registry['importance_by_series']=mapping['series']
    dump(HERE/'series-registry.json',registry)
    report=apply(root,mapping)
    summary=dict(rule_version=RULE,applied_at=datetime.now(timezone.utc).isoformat(),
        series_total=len(mapping['series']), series_scored=sum(v['importance_stars'] is not None for v in mapping['series'].values()),
        files=len(report),rows=sum(r['rows'] for r in report),scored_rows=sum(r['scored'] for r in report),
        unscored_rows=sum(r['unscored'] for r in report),files_audit=report,
        untouched='Original empirical stars, raw receipts, prices, matched controls, model parameters, overlap edges; no hosted database writes',
        backup=str(root.parent/'artifacts/importance-backup'))
    dump(root/'evidence/importance/application-audit.json',summary)
    print(json.dumps({k:v for k,v in summary.items() if k!='files_audit'},ensure_ascii=False))

if __name__ == '__main__': main()
