"""Analyze all additional local index Parquets without inventing their names."""
from collections import Counter
from datetime import datetime
import json
import os
from pathlib import Path

import duckdb
import pandas as pd

from analyze_daily import HERE,KST,file_hash,resolve_path,save_parquet,validate_prices,write_json
from analyze_all_ecos import measure_all,profiles_for
from air_paths import duckdb_path
from sector_disclosure import (RULE_VERSION as DISCLOSURE_RULE, SHARE_THRESHOLD, build_weights,
    daily_share, disclosing_matrix, disclosure_masks, is_price_impact_report)

MARKET=HERE/'data/full-ecos-v2'
OUTPUT=HERE/'data/sectors-v3'
SECTOR_MAP=HERE.parent.parent/'shared/universe/sector_index_map.json'


def sector_members(stock_list, index_codes):
    """지수 코드 -> 구성 종목 코드 목록. 키는 (시장, 업종명) 쌍이다. 현재 업종 분류만 쓴다."""
    mapping=json.loads(SECTOR_MAP.read_text(encoding='utf-8'))['by_market']
    reverse={}
    for market,names in mapping.items():
        for name,code in names.items(): reverse[code]=(market,name)
    missing=[c for c in index_codes if c not in reverse]
    if missing: raise ValueError('sector_index_map 에 없는 지수: '+', '.join(missing))
    # 구성 종목이 0인 지수(예: 코스닥 106 제조, 현재 업종명과 연결되지 않음)는 공시 조정을 하지 않는다.
    # 값을 지어내지 않고 manifest 의 members=0 으로 드러낸다.
    members={}
    for code in index_codes:
        market,name=reverse[code]
        rows=stock_list[(stock_list.marketCode.astype(str)==market)&(stock_list.upName==name)]
        members[code]=sorted(set(rows.code.astype(str).str.zfill(6)))
    return members


def load_kind_times():
    """KIND 주가 영향 유형 공시의 종목·시각. 시각은 분 단위다. KIND 회사코드는 matched 매핑으로 종목코드에 잇는다."""
    rows=json.loads(Path(os.environ['AIR_EVIDENCE_ROOT'],'disclosure','kind_full_map.json').read_text(encoding='utf-8'))
    kind_to_stock={r['kind_code']:r['stock_code'] for r in rows if r.get('status')=='matched'}
    with duckdb.connect(str(duckdb_path('kind_timed_v2.duckdb',must_exist=True)),read_only=True) as c:
        k=c.execute("select kind_code,time,title from kind_timed where time is not null").df()
    k=k[k.title.map(is_price_impact_report)].copy()
    k['stock_code']=k.kind_code.map(kind_to_stock)
    k=k.dropna(subset=['stock_code'])
    k['time']=pd.to_datetime(k['time'])
    return k[['stock_code','time']]


def sector_disclosure_flags(calendar, index_codes, price_root, start, end):
    """섹터별 거래일 겹침 플래그와 점검 통계. 규칙은 sector_disclosure.py 에 있다."""
    stock_list=pd.read_csv(price_root/'stock_list_full_kiwoom.csv',dtype=str,encoding='utf-8-sig')
    members=sector_members(stock_list,index_codes)
    universe=sorted({c for v in members.values() for c in v})
    prices={}
    for code in universe:
        path=price_root/'hist_daily'/f'{code}.parquet'
        if path.exists(): prices[code]=pd.read_parquet(path,columns=['date','amount_mil'])
    weights=build_weights(prices,calendar)
    with duckdb.connect(str(duckdb_path('dart_all.duckdb',must_exist=True)),read_only=True) as c:
        raw=c.execute("select stock_code,rcept_dt,report_nm from dart_list where rcept_dt between ? and ? and stock_code<>''",[start,end]).df()
    raw=raw[raw.report_nm.map(is_price_impact_report)&raw.stock_code.isin(universe)].copy()
    disclosing,raw=disclosing_matrix(raw,load_kind_times(),calendar,universe)
    flags,unknown,stats={},{},{}
    for code in index_codes:
        share=daily_share(members[code],weights,disclosing)
        flags[code],unknown[code]=disclosure_masks(share,SHARE_THRESHOLD)
        stats[code]={'members':len(members[code]),'priced_members':sum(m in prices for m in members[code]),
            'unknown_days':int(unknown[code].sum()),'flagged_days':int(flags[code].sum()),
            'flagged_share':round(float(flags[code].mean()),4),
            'event_unsafe_share':round(float((flags[code]|unknown[code]).mean()),4)}
    return (flags,unknown),stats,{'rule_version':DISCLOSURE_RULE,'threshold':SHARE_THRESHOLD,
        'disclosure_rows_used':int(len(raw)),'universe_codes':len(universe),'priced_codes':len(prices)}


def align_index(frame,calendar,code):
    dates=pd.DatetimeIndex(frame['date'])
    if not dates.isin(calendar).all(): raise ValueError('Index has dates absent from market session calendar')
    aligned=frame.set_index('date').reindex(calendar).rename_axis('date').reset_index()
    aligned['index_code']=code
    return aligned


def run():
    base=json.loads((MARKET/'manifest.json').read_text(encoding='utf-8'))
    config=dict(base['config'])
    directory=resolve_path(config['index_directory'],HERE)
    paths=sorted(p for p in directory.glob('*.parquet') if p.stem not in ('001','101'))
    if not paths: raise ValueError('No additional local indices')
    registry_path=HERE/'sector_names.json'
    registry=json.loads(registry_path.read_text(encoding='utf-8')) if registry_path.exists() else {}
    config.update(rule_version='daily-full-ecos-sector-v3',indices={p.stem:{
        'name':registry.get(p.stem,'지수코드 '+p.stem),'level':'sector_or_group_index'} for p in paths})
    OUTPUT.mkdir(parents=True,exist_ok=True)
    parts=OUTPUT/'parts';parts.mkdir(exist_ok=True)
    sources=[];profiles=[];counts=Counter();shared_overlaps={};source_hashes={}
    with duckdb.connect() as c:
        records=c.execute('select * from read_parquet(?)',[str(MARKET/'full_release_calendar.parquet')]).df().to_dict('records')
        dates=c.execute("select date from read_parquet(?) where index_code='001' order by date",[str(MARKET/'input_index_daily.parquet')]).df()['date']
        calendar=pd.DatetimeIndex(dates)
        price_root=Path(os.environ['AIR_PRICE_ROOT']).expanduser().resolve() if os.environ.get('AIR_PRICE_ROOT') else None
        if price_root is None: raise SystemExit('AIR_PRICE_ROOT 을 설정하세요 (analysis-data/parquet/prices 폴더).')
        (disclosure_flags,disclosure_unknown),disclosure_stats,disclosure_meta=sector_disclosure_flags(
            calendar,[p.stem for p in paths],price_root,
            config['archive_start'].replace('-',''),config['archive_end'].replace('-',''))
        for k,path in enumerate(paths,1):
            code=path.stem
            before=file_hash(path)
            frame=validate_prices(c.execute('select * from read_parquet(?)',[str(path)]).df(),code)
            frame=frame[frame.date<=pd.Timestamp(config['archive_end'])].reset_index(drop=True)
            if frame.empty or frame.date.max().date().isoformat()<config['archive_end']:
                raise ValueError('Index does not reach analysis cutoff: '+code)
            source={'code':code,'name':config['indices'][code]['name'],'path':str(path),'sha256':before,
                'rows':len(frame),'min_date':frame.date.min().date().isoformat(),'max_date':frame.date.max().date().isoformat(),
                'short_history':frame.date.min()>pd.Timestamp(config['archive_start']),
                'name_verified':code in registry,'price_scale':int(frame.price_scale.iloc[0])}
            sources.append(source);source_hashes[code]=before
            save_parquet(c,parts/f'input-{code}.parquet',frame.to_dict('records'))
            aligned=align_index(frame,calendar,code)
            exact,uncertain,controls,edges,bundles=measure_all(aligned,records,config,shared_overlaps,disclosure_flags=disclosure_flags[code],disclosure_unknown=disclosure_unknown[code])
            one_config=dict(config,indices={code:config['indices'][code]})
            profiles.extend(profiles_for(exact,records,one_config))
            for name,rows in [('exact',exact),('uncertain',uncertain),('controls',controls),('edges',edges),('bundles',bundles)]:
                save_parquet(c,parts/f'{name}-{code}.parquet',rows)
                counts[name]+=len(rows)
            counts['observed_exact_returns']+=sum(r['return'] is not None for r in exact)
            counts['scored_exact_returns']+=sum(r['reaction_multiple'] is not None for r in exact)
            if file_hash(path)!=before: raise ValueError('Source changed during read: '+code)
            print(json.dumps({'index':k,'total':len(paths),'code':code,'rows':len(frame),'short_history':source['short_history']},ensure_ascii=False),flush=True)
        mapping={'input_sector_indices':'input','exact_clock_reactions':'exact','date_only_sensitivity':'uncertain',
                 'matched_controls':'controls','overlap_edges':'edges','daily_bundle_observations':'bundles'}
        for name,prefix in mapping.items():
            files=[str(parts/f'{prefix}-{p.stem}.parquet') for p in paths]
            frame=c.execute('select * from read_parquet(?)',[files]).df()
            c.register('combined_rows',frame)
            destination=str(OUTPUT/(name+'.parquet')).replace("'","''")
            c.execute(f"copy combined_rows to '{destination}' (format parquet)")
            c.unregister('combined_rows')
        # A metadata lookup may finish while this offline calculation runs.
        if registry_path.exists():
            registry=json.loads(registry_path.read_text(encoding='utf-8'))
            for source in sources:
                source['name']=registry.get(source['code'],source['name'])
                source['name_verified']=source['code'] in registry
                config['indices'][source['code']]['name']=source['name']
            for profile in profiles:profile['index_name']=config['indices'][profile['index_code']]['name']
        save_parquet(c,OUTPUT/'profiles.parquet',profiles)
        for source in sources:
            if file_hash(source['path'])!=source['sha256']: raise ValueError('Input changed before completion')
        manifest={'rule_version':config['rule_version'],'generated_at':datetime.now(KST).isoformat(),
            'config':config,'index_count':len(paths),'sources':sources,'short_history_codes':[s['code'] for s in sources if s['short_history']],
            'name_status':'verified_mapping' if all(s['name_verified'] for s in sources) else 'codes_retained_until_name_mapping_available',
            'name_mapping_sha256':file_hash(registry_path) if registry_path.exists() else None,
            'calendar_source':str(MARKET/'full_release_calendar.parquet'),
            'calendar_sha256':file_hash(MARKET/'full_release_calendar.parquet'),
            'price_snapshot_sha256':file_hash(OUTPUT/'input_sector_indices.parquet'),
            'script_sha256':file_hash(Path(__file__)),'measurement_script_sha256':file_hash(HERE/'analyze_all_ecos.py'),
            'counts':dict(counts),'profile_count':len(profiles),'network_requests':0,
            'disclosure_overlap':disclosure_meta,'disclosure_stats':disclosure_stats,
            'stars_status':'not_calibrated_or_validated','market_adjusted_residual_status':'not_estimated'}
        write_json(OUTPUT/'manifest.json',manifest);write_json(OUTPUT/'profiles.json',profiles)
        lookup={(p['index_code'],p['family']):p for p in profiles if p['horizon']==1 and p['split']=='pooled' and p['cohort']=='without_macro_and_disclosure_in_window'}
        lines=['# 추가 업종·그룹 지수의 전체 ECOS 중복 반영 분석','',
            f"시장지수와 별도로 로컬 추가 지수 {len(paths)}개를 같은 규칙으로 분석했다. 업종명은 공식 키움 ka10101 목록과 연결했으며 현재 명칭을 사용한다.",
            '전체 12개 발표 유형·1일과 2일·전체/단독/복합·기간 분할 프로필을 저장했다. 아래 표는 최초 분석 대상 네 발표의 단독 1일 배율이다. 괄호는 유효 독립 발표일 수다.',
            '시장 민감도를 조정한 잔차가 아니라 지수 자체의 절대 반응이다. 다수 업종·그룹 지수는 서로 중복될 수 있으며 다중검정과 별점 보정은 수행하지 않았다.',
            '짧은 이력은 실제 첫 관측 이전 수익률을 채우지 않는다. 비교일 부족이면 배율을 보류한다.','',
            '| 업종·그룹 (코드) | CPI | GDP 속보 | 수출입 최초 | 금리 결정 |', '|---|---|---|---|---|']
        for s in sources:
            cells=[]
            for family in ('CPI','GDP','TRADE','RATE'):
                p=lookup[(s['code'],family)];v=p['reaction_multiple_median']
                cells.append(f"{v:.2f}배 ({p['scored_event_dates']})" if v is not None else '보류')
            lines.append('| '+s['name']+' ('+s['code']+')'+(' *' if s['short_history'] else '')+' | '+' | '.join(cells)+' |')
        lines+=['','* 표시는 자료가 2024-12-09부터 있는 지수다. 다른 지수와 표본 기간이 다르다.',
            '10개 미만의 유효 발표일은 구간을 보류한 참고치다. 신뢰구간과 모든 발표 유형의 상세값은 profiles.json과 profiles.parquet에 있다.',
            '원본 Parquet은 읽기만 했으며 input_sector_indices.parquet에 입력 스냅샷을 보관했다.','']
        (OUTPUT/'report.md').write_text('\n'.join(lines),encoding='utf-8')
    print(json.dumps({'completed':len(paths),'counts':dict(counts),'profiles':len(profiles)},ensure_ascii=False))


if __name__=='__main__':run()
