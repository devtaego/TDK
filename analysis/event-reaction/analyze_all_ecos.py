"""Re-estimate daily reactions using the complete local ECOS release calendar.

Exact-clock targets and date-only sensitivity observations never share a
point estimate. Calendar exposure includes all document-level bundles.
"""
from collections import Counter
from datetime import datetime
import json
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

from analyze_daily import (HERE, KST, block_interval, control_indices, file_hash,
    forward_return, save_parquet, validate_prices, write_json, map_releases,
    measure, resolve_path, select_releases, summarize)
from full_ecos_calendar import NAMES, build_calendar
from reaction_paths import reaction_root

COHORTS = ('all_exact_clock', 'without_other_ecos_in_window', 'with_other_ecos_in_window',
           'without_macro_and_disclosure_in_window')


def cohort_rows(group, cohort):
    """코호트별 행. `without_macro_and_disclosure_in_window` 은 섹터 구성 종목 공시까지 뺀다.

    이 열은 disclosure 플래그를 넣고 측정한 섹터에만 값이 다르다. 시장지수는 항상 거시 기준과 같다.
    """
    if cohort == 'all_exact_clock':
        return group
    if cohort == 'without_macro_and_disclosure_in_window':
        if 'macro_and_disclosure_isolated' not in group.columns:
            raise ValueError('macro_and_disclosure_isolated 열이 없다. 섹터 분석을 다시 돌리세요.')
        return group[group.macro_and_disclosure_isolated.astype(bool)]
    return group[group.ecos_isolated == (cohort == 'without_other_ecos_in_window')]


def overlap_for(target_key, first, horizon, records):
    last = first+horizon-1
    definite, possible = [], []
    for other in records:
        if other['calendar_key']==target_key: continue
        candidates=json.loads(other['candidate_indices'])
        if any(first<=j<=last for j in candidates):
            (definite if other['mapping_certainty']=='known_pre_close_clock' else possible).append(other['calendar_key'])
    return definite,possible


def full_forbidden(records, length, horizons):
    return np.array(sorted({i+step for r in records for i in json.loads(r['candidate_indices'])
        for step in range(max(horizons)) if i+step<length}),dtype=int)


def measure_all(frame, records, config, overlap_cache=None, disclosure_flags=None, disclosure_unknown=None):
    """disclosure_flags: 거래일별 겹침 날(노출도 >= 임계값). 대조군 제외와 사건 판정에 쓴다.
    disclosure_unknown: 노출도를 못 구한 날. 사건 판정에만 겹침으로 쓴다 (대조군은 건드리지 않아 기존 결과가 유지된다).
    둘 다 None 이면 공시를 보지 않는다."""
    calendar=pd.DatetimeIndex(frame['date'])
    close=frame['close'].to_numpy(dtype=float)
    volume=frame['volume'].to_numpy(dtype=float)
    pre_vol=pd.Series(forward_return(close,1)).shift(1).rolling(
        config['pre_event_volatility_sessions'],min_periods=config['pre_event_volatility_sessions']).std(ddof=1).to_numpy()
    forbidden=full_forbidden(records,len(calendar),config['horizons'])
    if disclosure_flags is not None:
        if len(disclosure_flags)!=len(calendar): raise ValueError('disclosure_flags 길이가 캘린더와 다르다')
        forbidden=np.union1d(forbidden,np.flatnonzero(disclosure_flags)).astype(int)
    observations,date_only,controls,edges,bundles=[],[],[],[],[]
    control_cache={}
    if overlap_cache is None: overlap_cache={}
    def cached_overlap(target,first,horizon):
        key=(target,first,horizon)
        if key not in overlap_cache: overlap_cache[key]=overlap_for(target,first,horizon,records)
        return overlap_cache[key]
    code=str(frame['index_code'].iloc[0])
    for horizon in config['horizons']:
        returns=forward_return(close,horizon)
        window_volume=np.array([volume[i:i+horizon].sum() if i+horizon<=len(volume) else np.nan for i in range(len(volume))])
        for target in records:
            if not target['is_analysis_target']: continue
            exact=target['mapping_certainty']=='known_pre_close_clock'
            for i in json.loads(target['candidate_indices']):
                key=(horizon,i)
                if key not in control_cache:
                    ctrl=control_indices(i,horizon,calendar,pre_vol,forbidden,config)
                    ctrl=ctrl[np.isfinite(returns[ctrl])]
                    baseline=float(np.median(np.abs(returns[ctrl]))) if len(ctrl) else None
                    vol_base=float(np.median(window_volume[ctrl])) if len(ctrl) else None
                    control_cache[key]=(ctrl,baseline,vol_base)
                ctrl,baseline,vol_base=control_cache[key]
                reasons=[]
                if i==0 or i+horizon>len(calendar): reasons.append('window_not_complete')
                if not np.isfinite(returns[i]): reasons.append('price_not_available_for_window')
                if len(ctrl)<config['control_minimum']: reasons.append('insufficient_past_controls')
                if baseline is None or baseline<=1e-12: reasons.append('zero_or_missing_control_baseline')
                definite,possible=cached_overlap(target['calendar_key'],i,horizon)
                disc_overlap=(bool(disclosure_flags[i:i+horizon].any()) if disclosure_flags is not None else False) or (bool(disclosure_unknown[i:i+horizon].any()) if disclosure_unknown is not None else False)
                value=float(returns[i]) if np.isfinite(returns[i]) else None
                row={'calendar_key':target['calendar_key'],'priority_release_key':target['priority_release_key'],
                    'family':target['analysis_family'],'index_code':code,'horizon':horizon,
                    'event_index':i,'event_date':calendar[i].date().isoformat(),
                    'release_date':target['release_date'],'release_at_kst':target['release_at_kst'],
                    'mapping_certainty':target['mapping_certainty'],
                    'window_start_close_date':calendar[i-1].date().isoformat() if i else None,
                    'window_end_close_date':calendar[i+horizon-1].date().isoformat() if i+horizon<=len(calendar) else None,
                    'return':value,'absolute_return':abs(value) if value is not None else None,
                    'reaction_multiple':abs(value)/baseline if not reasons else None,
                    'volume_multiple':float(window_volume[i]/vol_base) if not reasons and vol_base and vol_base>0 else None,
                    'pre_event_daily_volatility':float(pre_vol[i]) if np.isfinite(pre_vol[i]) else None,
                    'control_count':len(ctrl),'control_absolute_return_median':baseline,
                    'definite_overlap_count':len(definite),'possible_overlap_count':len(possible),
                    'other_definite_calendar_keys':json.dumps(definite),
                    'other_possible_calendar_keys':json.dumps(possible),
                    'ecos_isolated':not definite and not possible,
                    'disclosure_overlap':disc_overlap,
                    'macro_and_disclosure_isolated':(not definite and not possible) and not disc_overlap,
                    'score_status':'measured' if not reasons else ';'.join(reasons),
                    'split':'validation' if calendar[i].date().isoformat()>=config['validation_start'] else 'training'}
                if exact:
                    observations.append(row)
                    for other in definite+possible:
                        edges.append({'calendar_key':target['calendar_key'],'index_code':code,'horizon':horizon,
                            'other_calendar_key':other,'overlap_certainty':'known_clock' if other in definite else 'date_proxy_possible'})
                else:
                    row['mapping_scenario']='earliest_candidate' if i==target['earliest_event_index'] else 'latest_candidate'
                    row['eligible_for_point_estimate']=False
                    date_only.append(row)
                for j in ctrl:
                    controls.append({'calendar_key':target['calendar_key'],'index_code':code,
                        'horizon':horizon,'target_event_date':calendar[i].date().isoformat(),
                        'control_start_date':calendar[j].date().isoformat(),
                        'control_end_date':calendar[j+horizon-1].date().isoformat(),
                        'return':float(returns[j]),'pre_window_volatility':float(pre_vol[j])})
        # One daily return per instrument/window, even if multiple releases coexist.
        starts=sorted({i for r in records for i in json.loads(r['candidate_indices'])})
        for i in starts:
            definite,possible=cached_overlap(None,i,horizon)
            bundles.append({'index_code':code,'event_date':calendar[i].date().isoformat(),
                'horizon':horizon,'return':float(returns[i]) if np.isfinite(returns[i]) else None,
                'definite_calendar_keys':json.dumps(definite),'possible_calendar_keys':json.dumps(possible),
                'definite_release_count':len(definite),'possible_release_count':len(possible)})
    return observations,date_only,controls,edges,bundles


def profiles_for(observations, records, config):
    data=pd.DataFrame(observations).sort_values(['event_date','calendar_key'])
    families=sorted({r['analysis_family'] for r in records if r['is_analysis_target']})
    result=[]
    for code in config['indices']:
        for family in families:
            source=[r for r in records if r['analysis_family']==family and r['is_analysis_target']]
            for horizon in config['horizons']:
                group=data[(data.index_code==code)&(data.family==family)&(data.horizon==horizon)]
                for cohort in COHORTS:
                    selected=cohort_rows(group,cohort)
                    for split in ('pooled','training','validation'):
                        sample=selected if split=='pooled' else selected[selected.split==split]
                        valid=sample[sample.reaction_multiple.notna()]
                        # Multiple documents of one type on one date never add independent samples.
                        independent=valid.groupby('event_date',sort=True).reaction_multiple.median()
                        point=float(independent.median()) if len(independent) else None
                        low,high=block_interval(independent.to_numpy(dtype=float),config,f'full:{code}:{family}:{horizon}:{cohort}:{split}')
                        raw=sample.groupby('event_date',sort=True)['return'].first().dropna()
                        result.append({'index_code':code,'index_name':config['indices'][code]['name'],
                            'family':family,'family_name':NAMES[family],'horizon':horizon,'cohort':cohort,'split':split,
                            'source_bundle_count':len(source),
                            'date_only_source_count':sum(r['mapping_certainty']!='known_pre_close_clock' for r in source),
                            'exact_clock_release_count':len(sample),'distinct_event_dates':int(sample.event_date.nunique()),
                            'definite_overlap_release_count':int((sample.definite_overlap_count>0).sum()),
                            'possible_only_overlap_release_count':int(((sample.definite_overlap_count==0)&(sample.possible_overlap_count>0)).sum()),
                            'scored_release_count':len(valid),'scored_event_dates':len(independent),
                            'observed_return_event_dates':len(raw),
                            'reaction_multiple_median':point,'reaction_multiple_ci95_low':low,'reaction_multiple_ci95_high':high,
                            'absolute_return_median':float(raw.abs().median()) if len(raw) else None,
                            'estimate_status':'exploratory_interval_available' if low is not None else 'insufficient_exact_clock_events_or_controls',
                            'stars':None,'grade_status':'not_calibrated_or_validated'})
    return result


def comparison_to_v1(profiles, current_baseline):
    old_path=reaction_root()/'pilot-v1/profiles.json'
    if not old_path.exists(): return []
    old=json.loads(old_path.read_text(encoding='utf-8'))
    lookup={(p['index_code'],p['family']):p for p in current_baseline if p['horizon']==1 and p['split']=='pooled' and p['subset']=='all_priority_events'}
    published={(p['index_code'],p['family']):p for p in old if p['horizon']==1 and p['split']=='pooled' and p['subset']=='all_priority_events'}
    result=[]
    for p in profiles:
        if p['horizon']!=1 or p['split']!='pooled' or p['family'] not in ('CPI','GDP','TRADE','RATE'): continue
        before=lookup[(p['index_code'],p['family'])]
        result.append({'index_code':p['index_code'],'family':p['family'],'cohort':p['cohort'],
            'old_reaction_multiple':before['reaction_multiple_median'],'old_scored_count':before['scored_release_count'],
            'previously_published_reaction_multiple':published[(p['index_code'],p['family'])]['reaction_multiple_median'],
            'new_reaction_multiple':p['reaction_multiple_median'],'new_scored_count':p['scored_release_count'],
            'new_exact_clock_release_count':p['exact_clock_release_count'],
            'new_definite_overlap_release_count':p['definite_overlap_release_count'],
            'new_possible_only_overlap_release_count':p['possible_only_overlap_release_count']})
    return result


def number(value):
    return f'{value:.2f}배' if value is not None else '산출 보류'


def report(profiles,records,manifest,comparison):
    counts=manifest['calendar']['counts']
    lines=['# 전체 ECOS 발표 중복을 반영한 일봉 반응 재분석','',
        '로컬 원문과 지수 일봉만 사용했다. 네 지표만 보던 중복 달력을 전체 수집 발표로 확장하고, 비교일도 전체 달력에 따라 다시 골랐다. 단독·복합 구간을 분리한 관측 분석이며 인과효과나 확정 별점은 산출하지 않았다.','',
        '## 전체 발표 범위','',
        f"- 원문 522개·527회차를 문서 단위로 묶고 금리 40개를 더해 분석 대상 **562개 발표 묶음**을 구성했다. 후속 수출입 상세 1개를 중복 확인에 더해 달력은 **563개**다.",
        '- 39개 ECOS 시계열을 각각 독립 발표로 세지 않는다. 고용·산업활동·국민소득의 여러 수치는 같은 공식 발표 묶음이다. 연간 국민계정의 두 기준연도·단계는 같은 문서에 담겨 1건으로 합쳤다.',
        '- CPI·GDP 속보·수출입 최초·금리뿐 아니라 PPI, 고용동향, 산업활동, 국제수지, 주택가격, 분기 국민소득 잠정, 연간 국민계정, 수출입 확정을 포함한다.',
        '- 공식 헤더와 기존 검증 시각에서 확인한 분석 대상 458개는 정확한 시각을 사용한다. 금리 40개는 연합뉴스 1보 대용시각을 유지한다. 주택가격 등 104개는 날짜 자료로만 남긴다.',
        '- 날짜 자료는 발표시각을 채우지 않고 게시일의 당일·다음 거래일을 후보로 둔다. 휴장일 게시 자료는 다음 관측 거래일로 연결한다. 게시판 날짜가 실제 공개일보다 늦을 가능성은 이 후보만으로 모두 포괄할 수 없다.',
        '- 날짜 후보는 중복·비교일 제외에는 보수적으로 반영하되 정확한 시각 표본의 점추정에 섞지 않는다. 후보별 반응은 별도 Parquet에 저장했다.', '',
        '| 발표 묶음 | 전체 | 시각 확인 | 날짜만 확인 |', '|---|---:|---:|---:|']
    for family in sorted(counts):
        if family=='TRADE_DETAIL': continue
        rows=[r for r in records if r['analysis_family']==family]
        known=sum(r['mapping_certainty']=='known_pre_close_clock' for r in rows)
        lines.append(f'| {NAMES[family]} | {len(rows)} | {known} | {len(rows)-known} |')
    lines+=['','## 중복과 비교일 처리','',
        '- 분석 구간은 직전 종가→발표 거래일 종가(주 분석), 직전 종가→다음 거래일 종가(보조 분석)다. 모든 확인 시각은 15:00 이전이라 같은 관측 거래일 종가에 반영될 수 있다.',
        '- 알려진 시각이 구간 안에 있는 다른 발표는 확실한 중복, 날짜 후보가 구간에 들어가는 다른 발표는 중복 가능으로 구분한다. 두 종류가 모두 없는 표본만 ‘수집 달력 내 단독’으로 취급한다.',
        '- 동일 날짜라도 다른 지표가 함께 나왔으면 한 지표의 효과로 배분하지 않는다. 지수·거래일·구간별 원 수익률은 한 번만 저장하고 그 구간의 발표 목록을 연결했다.',
        '- 기존과 같은 비교 규칙을 유지했다: 과거 최대 504거래일, 같은 시작 요일·같은 달력 간격, 직전 20일 변동성 0.5~2배, 가까운 순 최대 40개, 최소 20개. 원문 확보 이전 날짜는 비교일에 쓰지 않는다.',
        '- 비교일에서는 전체 563개 발표의 확실·가능 거래일과 그 다음 거래일을 제외한다. 달력 확장으로 비교일이 줄어들더라도 최소 기준을 낮추지 않았다.',
        '- 반응 배율은 회차별 절대 수익률 / 비교일 절대 수익률 중앙값을 계산한 뒤 발표일별 중앙값을 집계한다. 95% 구간은 연속 3개 발표일 블록 부트스트랩 4,000회이며 10개 미만에서는 보류한다.', '',
        '## 1거래일: 전체 ECOS 중복 현황','',
        '| 발표 | 시각 확인 | 다른 발표 확실 | 날짜 기반 중복 가능만 | 수집 달력 내 단독 |',
        '|---|---:|---:|---:|---:|']
    p1=[p for p in profiles if p['index_code']=='001' and p['horizon']==1 and p['split']=='pooled' and p['cohort']=='all_exact_clock']
    for p in p1:
        n=p['exact_clock_release_count'];a=p['definite_overlap_release_count'];b=p['possible_only_overlap_release_count']
        lines.append(f"| {p['family_name']} | {n} | {a} | {b} | {n-a-b} |")
    lines+=['','## 1거래일: 단독 구간의 반응','',
        '괄호는 비교일이 충분한 독립 발표일 수다. 시각이 없는 자료나 비교일이 부족한 회차에는 별도 수익률 관측값이 있더라도 배율을 확정하지 않는다. 단독은 이 수집 달력의 범위에서만 뜻한다.','',
        '| 발표 | 코스피 배율 (회차) | 탐색적 95% 구간 | 코스닥 배율 (회차) | 탐색적 95% 구간 |',
        '|---|---|---|---|---|']
    lookup={(p['index_code'],p['family'],p['horizon'],p['cohort'],p['split']):p for p in profiles}
    for family in sorted(counts):
        if family=='TRADE_DETAIL': continue
        cells=[]
        for code in ('001','101'):
            p=lookup[(code,family,1,'without_macro_and_disclosure_in_window','pooled')]
            cells.append(f"{number(p['reaction_multiple_median'])} ({p['scored_event_dates']})")
            cells.append(f"{p['reaction_multiple_ci95_low']:.2f}–{p['reaction_multiple_ci95_high']:.2f}" if p['reaction_multiple_ci95_low'] is not None else '표본 부족')
        lines.append(f'| {NAMES[family]} | '+' | '.join(cells)+' |')
    lines+=['','## 이전 네 지표 결과와 비교','',
        '아래는 같은 현재 시세로 기존 네 지표 달력 규칙을 재계산한 기준값과, 전체 달력으로 비교일을 다시 고르고 복합 구간을 제외한 결과다. 비교일 변경 효과와 중복 표본 제외 효과가 함께 반영된다. 최초 발행 결과도 비교 JSON에 보존했다.','',
        '| 지수 | 발표 | 기존 배율 (회차) | 전체 달력 내 단독 배율 (회차) |', '|---|---|---|---|']
    for row in comparison:
        if row['cohort']!='without_macro_and_disclosure_in_window': continue
        lines.append(f"| {manifest['config']['indices'][row['index_code']]['name']} | {NAMES[row['family']]} | {number(row['old_reaction_multiple'])} ({row['old_scored_count']}) | {number(row['new_reaction_multiple'])} ({row['new_scored_count']}) |")
    lines+=['','## 해석 범위와 산출물','',
        '- 확실·가능 중복을 제외하면 표본이 작아진다. 단독일이 특수한 달력·국면에 집중될 수 있으므로 이 결과를 모든 발표 회차로 일반화하지 않는다.',
        '- 미국 지표·기업 공시·실적·정책·지정학 뉴스는 이번 국내 ECOS 달력의 범위 밖이다. 알려지지 않은 중복과 날짜 대용자료의 실제 공개일 오류도 남을 수 있다.',
        '- 주택가격은 시각이 확인되지 않아 점추정을 보류한다. 수출입 확정 중 날짜 자료 42개, 고용·산업활동 각 1개도 같은 방식으로 다뤘다. 날짜 후보별 결과를 독립 표본으로 두 배 계산하지 않는다.',
        '- 부트스트랩은 비교 기준을 고정하고 발표일을 재추출한다. 비교 기준 자체의 추정 불확실성과 비교일 재사용의 영향을 모두 반영하지는 않는다. 다중검정·서프라이즈 회귀·별점 보정은 수행하지 않았다.',
        '- 이전보다 큰 배율이 나와도 지표가 더 중요하다고 확정할 수 없다. 비교일과 유효 표본 구성이 달라졌기 때문이다.',
        '- 입력 지수는 기존 로컬 코스피·코스닥 두 개이며 업종지수는 여전히 미확보다. 원본과 v1 결과는 보존했다.', '',
        '`python air-reaction/analyze_all_ecos.py`로 재현한다.', '',
        '- `full_release_calendar.parquet`: 모든 발표 묶음, 시각·날짜 근거, 후보 거래일.',
        '- `exact_clock_reactions.parquet`: 시각 확인 표본의 전체·단독·복합 반응 집계 원자료.',
        '- `date_only_sensitivity.parquet`: 날짜 자료의 후보 거래일별 반응, 점추정 사용 금지.',
        '- `daily_bundle_observations.parquet`: 중복 없이 저장한 지수·거래일·구간별 원 반응과 발표 목록.',
        '- `matched_controls.parquet`, `overlap_edges.parquet`: 실제 비교일과 확실·가능 중복 연결.',
        '- `profiles.json` / `profiles.parquet`: 전체·단독·복합 및 기간 분할 집계.',
        '- `baseline_four_release_profiles.json`: 같은 시세로 다시 계산한 이전 네 지표 달력 기준.',
        '- `input_index_daily.parquet`: 재현용 입력 지수 스냅샷. 외부 원본은 수정하지 않는다.',
        '- `comparison_to_v1.json`, `manifest.json`: 이전 결과 비교, 입력 해시·규칙·수량.', '']
    return '\n'.join(lines)


def run():
    config=json.loads((HERE/'config.json').read_text(encoding='utf-8'))
    config.update(rule_version='daily-full-ecos-reaction-v2',output_directory='${AIR_REACTION_ROOT}/full-ecos-v2')
    out=resolve_path(config['output_directory'],HERE)
    frames={};sources=[]
    with duckdb.connect() as c:
        for code,info in config['indices'].items():
            path=resolve_path(config['index_directory'],HERE)/(code+'.parquet')
            frame=validate_prices(c.execute('select * from read_parquet(?)',[str(path)]).df(),code)
            frames[code]=frame[frame.date<=pd.Timestamp(config['archive_end'])].reset_index(drop=True)
            sources.append({'code':code,'path':str(path),'sha256':file_hash(path),'rows':len(frame),
                'min_date':frame.date.min().date().isoformat(),'max_date':frame.date.max().date().isoformat()})
        calendar=pd.DatetimeIndex(frames['001'].date)
        if not calendar.equals(pd.DatetimeIndex(frames['101'].date)):
            raise ValueError('Market calendars disagree')
        records,calendar_info=build_calendar(config,calendar)
        observations,date_only,controls,edges,bundles=[],[],[],[],[]
        for frame in frames.values():
            result=measure_all(frame,records,config)
            for target,part in zip((observations,date_only,controls,edges,bundles),result): target.extend(part)
        profiles=profiles_for(observations,records,config)
        # Recompute the four-release baseline on the identical current price
        # snapshot, even when an external collector refreshed file metadata.
        priority_payload=json.loads(resolve_path(config['release_file'],HERE).read_text(encoding='utf-8'))
        baseline_releases,_=select_releases(priority_payload,config)
        baseline_events=map_releases(baseline_releases,calendar)
        baseline_observations=[]
        for frame in frames.values():
            obs,_=measure(frame,baseline_events,config)
            baseline_observations.extend(obs)
        baseline_profiles=summarize(baseline_observations,config)
        comparison=comparison_to_v1(profiles,baseline_profiles)
        old_manifest=json.loads((reaction_root()/'pilot-v1/manifest.json').read_text(encoding='utf-8'))
        old_hashes={p['code']:p['sha256'] for p in old_manifest['price_sources']}
        same_prices=all(p['sha256']==old_hashes.get(p['code']) for p in sources)
        manifest={'rule_version':config['rule_version'],'generated_at':datetime.now(KST).isoformat(),
            'config':config,'calendar':calendar_info,'price_sources':sources,
            'analysis_script_sha256':file_hash(Path(__file__)),'calendar_script_sha256':file_hash(HERE/'full_ecos_calendar.py'),
            'same_price_files_as_v1':same_prices,'exact_clock_observations':len(observations),
            'date_only_candidate_observations':len(date_only),'daily_bundle_observations':len(bundles),
            'matched_control_rows':len(controls),'overlap_edges':len(edges),'profiles':len(profiles),
            'score_status_counts':dict(Counter(o['score_status'] for o in observations)),
            'stars_status':'not_calibrated_or_validated','network_requests':0}
        for source in sources+calendar_info['source_files']:
            if file_hash(source['path'])!=source['sha256']: raise ValueError('Input changed during analysis')
        out.mkdir(parents=True,exist_ok=True)
        save_parquet(c,out/'input_index_daily.parquet',pd.concat(frames.values(),ignore_index=True).to_dict('records'))
        manifest['input_price_snapshot_sha256']=file_hash(out/'input_index_daily.parquet')
        for filename,rows in [('full_release_calendar',records),('exact_clock_reactions',observations),
                ('date_only_sensitivity',date_only),('matched_controls',controls),
                ('overlap_edges',edges),('daily_bundle_observations',bundles),('profiles',profiles)]:
            save_parquet(c,out/(filename+'.parquet'),rows)
        write_json(out/'profiles.json',profiles)
        write_json(out/'baseline_four_release_profiles.json',baseline_profiles)
        write_json(out/'comparison_to_v1.json',comparison)
        write_json(out/'manifest.json',manifest)
        (out/'report.md').write_text(report(profiles,records,manifest,comparison),encoding='utf-8')
    print(json.dumps({k:v for k,v in manifest.items() if k not in ('config','calendar','price_sources')},ensure_ascii=False))
    return manifest


if __name__=='__main__': run()
