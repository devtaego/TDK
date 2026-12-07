"""Pre-event market-model residuals using frozen v2/v3 local snapshots.

Every target AND every comparison window has its own strictly prior fit.
Two-day CAR freezes the starting window's coefficients across both days.
"""
from collections import Counter
from datetime import datetime
import json
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

from analyze_daily import HERE,KST,block_interval,file_hash,forward_return,resolve_path,save_parquet,write_json
from reaction_paths import reaction_root
from analyze_all_ecos import COHORTS, cohort_rows
from full_ecos_calendar import NAMES



def rolling_models(sector_returns,market_returns,config):
    """For window start i, fit [i-gap-lookback, i-gap); no window data."""
    n=len(sector_returns)
    result={key:np.full(n,np.nan) for key in ('alpha','beta','r_squared','residual_std')}
    result.update(nobs=np.zeros(n,dtype=int),first=np.full(n,-1,dtype=int),last=np.full(n,-1,dtype=int))
    pair=np.isfinite(sector_returns)&np.isfinite(market_returns)
    for i in range(n):
        hi=i-config['estimation_gap_sessions']
        lo=max(1,hi-config['estimation_sessions'])
        if hi<=lo:continue
        positions=np.arange(lo,hi,dtype=int)
        positions=positions[pair[positions]]
        result['nobs'][i]=len(positions)
        if len(positions):result['first'][i],result['last'][i]=positions[0],positions[-1]
        if len(positions)<config['minimum_estimation_observations']:continue
        x,y=market_returns[positions],sector_returns[positions]
        mx,my=float(x.mean()),float(y.mean())
        dx,dy=x-mx,y-my
        sxx=float(dx@dx)
        if sxx/len(x)<=config['minimum_market_variance']:continue
        beta=float(dx@dy/sxx);alpha=my-beta*mx
        residual=y-alpha-beta*x
        sse=float(residual@residual);syy=float(dy@dy)
        result['alpha'][i]=alpha;result['beta'][i]=beta
        result['r_squared'][i]=1-sse/syy if syy>0 else np.nan
        result['residual_std'][i]=np.sqrt(sse/(len(x)-2))
    return result


def fixed_window_sums(daily,horizon):
    out=np.full(len(daily),np.nan)
    for i in range(1,len(daily)-horizon+1):
        values=daily[i:i+horizon]
        if np.isfinite(values).all():out[i]=values.sum()
    return out


def window_arrays(sector_close,market_close,models,horizon):
    sr=forward_return(sector_close,1);mr=forward_return(market_close,1)
    sector_sum=fixed_window_sums(sr,horizon);market_sum=fixed_window_sums(mr,horizon)
    expected=horizon*models['alpha']+models['beta']*market_sum
    return {'sector_daily_return_sum':sector_sum,'market_daily_return_sum':market_sum,
        'expected_daily_return_sum':expected,'car':sector_sum-expected,
        'sector_compound_return':forward_return(sector_close,horizon),
        'market_compound_return':forward_return(market_close,horizon)}


def official_parent_markets(evidence,config):
    mapping={}
    for request in evidence['requests']:
        for row in request['rows']:
            code=str(row['code']).strip().zfill(3)
            market_code=str(row['marketCode']).strip()
            parent=config['market_by_official_market_code'].get(market_code)
            if parent is None:continue
            if code in mapping and mapping[code]!=parent:raise ValueError('Conflicting official parent market')
            mapping[code]=parent
    return mapping


def value(array,index):
    number=array[index]
    return float(number) if np.isfinite(number) else None


def adjust_rows(rows,controls,calendar,arrays,models,parent,config):
    groups={}
    for row in controls:
        key=(row['calendar_key'],int(row['horizon']),row['target_event_date'])
        groups.setdefault(key,[]).append(row)
    positions={day.date().isoformat():i for i,day in enumerate(calendar)}
    output=[];control_output=[]
    for source in rows:
        row=dict(source);i=int(row['event_index']);h=int(row['horizon']);arr=arrays[h]
        key=(row['calendar_key'],h,row['event_date'])
        candidate=groups.get(key,[])
        retained=[]
        for ctrl in candidate:
            j=positions[ctrl['control_start_date']]
            car=value(arr['car'],j)
            copy={**ctrl,'market_index_code':parent,'control_event_index':j,
                'control_car':car,'sector_daily_return_sum':value(arr['sector_daily_return_sum'],j),
                'market_daily_return_sum':value(arr['market_daily_return_sum'],j),
                'expected_daily_return_sum':value(arr['expected_daily_return_sum'],j),
                'model_available':car is not None}
            control_output.append(copy)
            if car is not None:retained.append((j,car))
        cars=np.array([car for j,car in retained],dtype=float)
        adjusted_baseline=float(np.median(np.abs(cars))) if len(cars) else None
        raw_controls=np.array([arr['sector_compound_return'][j] for j,car in retained])
        paired_raw_baseline=float(np.median(np.abs(raw_controls))) if len(raw_controls) else None
        car=value(arr['car'],i)
        reasons=[]
        if value(models['beta'],i) is None:reasons.append('insufficient_or_degenerate_pre_event_model')
        if car is None:reasons.append('abnormal_window_unavailable')
        if len(cars)<config['control_minimum']:reasons.append('insufficient_model_valid_controls')
        if adjusted_baseline is None or adjusted_baseline<=config['minimum_control_baseline']:
            reasons.append('zero_or_missing_adjusted_baseline')
        paired_ok=not reasons and paired_raw_baseline is not None and paired_raw_baseline>config['minimum_control_baseline']
        original_raw=row.pop('reaction_multiple')
        row.update(market_index_code=parent,original_v3_raw_multiple=original_raw,
            alpha=value(models['alpha'],i),beta=value(models['beta'],i),r_squared=value(models['r_squared'],i),
            estimation_observations=int(models['nobs'][i]),
            estimation_first_date=calendar[models['first'][i]].date().isoformat() if models['first'][i]>=0 else None,
            estimation_last_date=calendar[models['last'][i]].date().isoformat() if models['last'][i]>=0 else None,
            estimation_last_index=int(models['last'][i]),
            market_compound_return=value(arr['market_compound_return'],i),
            sector_daily_return_sum=value(arr['sector_daily_return_sum'],i),
            market_daily_return_sum=value(arr['market_daily_return_sum'],i),
            expected_daily_return_sum=value(arr['expected_daily_return_sum'],i),
            car=car,absolute_car=abs(car) if car is not None else None,
            original_control_count=len(candidate),model_valid_control_count=len(cars),
            adjusted_control_absolute_car_median=adjusted_baseline,
            paired_control_absolute_raw_median=paired_raw_baseline,
            adjusted_reaction_multiple=abs(car)/adjusted_baseline if not reasons else None,
            paired_raw_reaction_multiple=abs(row['return'])/paired_raw_baseline if paired_ok else None,
            adjustment_status='measured' if not reasons else ';'.join(reasons))
        output.append(row)
    return output,control_output


def summarize_adjusted(observations,code,config):
    data=pd.DataFrame(observations).sort_values(['event_date','calendar_key'])
    rows=[]
    for family in sorted(set(config['analysis_families'])):
        for h in config['horizons']:
            group=data[(data.family==family)&(data.horizon==h)]
            for cohort in COHORTS:
                sample=cohort_rows(group,cohort)
                for split in ('pooled','training','validation'):
                    subset=sample if split=='pooled' else sample[sample.split==split]
                    valid=subset[subset.adjusted_reaction_multiple.notna()]
                    dates=valid.groupby('event_date',sort=True).agg(
                        adjusted=('adjusted_reaction_multiple','median'),raw=('paired_raw_reaction_multiple','median'),
                        car=('car','median'),beta=('beta','median'),r2=('r_squared','median'))
                    v=dates.adjusted.to_numpy(dtype=float)
                    point=float(np.median(v)) if len(v) else None
                    lo,hi=block_interval(v,config,f'adjusted:{code}:{family}:{h}:{cohort}:{split}')
                    valid_car=subset.groupby('event_date',sort=True).car.first().dropna()
                    rows.append({'index_code':code,'index_name':config['indices'][code]['name'],
                        'market_index_code':config['indices'][code]['market_index_code'],
                        'family':family,'family_name':NAMES[family],'horizon':h,'cohort':cohort,'split':split,
                        'exact_clock_release_count':len(subset),'observed_car_event_dates':len(valid_car),
                        'scored_event_dates':len(dates),'adjusted_reaction_multiple_median':point,
                        'adjusted_reaction_multiple_ci95_low':lo,'adjusted_reaction_multiple_ci95_high':hi,
                        'paired_raw_reaction_multiple_median':float(dates.raw.median()) if dates.raw.notna().any() else None,
                        'scored_signed_car_median':float(dates.car.median()) if len(dates) else None,
                        'scored_absolute_car_median':float(dates.car.abs().median()) if len(dates) else None,
                        'all_available_signed_car_median':float(valid_car.median()) if len(valid_car) else None,
                        'beta_median':float(dates.beta.median()) if len(dates) else None,
                        'r_squared_median':float(dates.r2.median()) if dates.r2.notna().any() else None,
                        'estimate_status':'exploratory_interval_available' if lo is not None else 'insufficient_events_for_interval',
                        'stars':None,'causal_effect_identified':False})
    return rows


def render_report(profiles,manifest):
    sources=manifest['sources'];config=manifest['config']
    lookup={(p['index_code'],p['family']):p for p in profiles if p['horizon']==1
        and p['cohort']=='without_macro_and_disclosure_in_window' and p['split']=='pooled'}
    def cell(p):
        v=p['adjusted_reaction_multiple_median']
        return f"{v:.2f}배 ({p['scored_event_dates']})" if v is not None else '산출 보류'
    lines=['# 시장 움직임을 조정한 업종 추가 반응 분석','',
        f"업종·그룹 지수 {len(sources)}개에 전체 ECOS 발표 12개 유형을 연결하고, 각 지수의 자체 반응과 시장조정 잔차 반응을 함께 계산했다. 입력은 앞서 보관한 v2·v3 스냅샷이며 원본·이전 결과는 보존했다.", '',
        '## 시장조정 모형','',
        '`업종 일별 수익률 = α + β × 소속 시장 일별 수익률 + 잔차`',
        '- 공식 ka10101의 시장구분을 사용해 코스피 업종은 코스피(001), 코스닥 업종은 코스닥(101)을 연결했다. 단순히 시장 수익률을 1대1로 빼지 않는다.',
        f"- 발표 거래일 T에서 T−{config['estimation_gap_sessions']+1}까지 끝나는 과거 최대 {config['estimation_sessions']}거래일의 짝지어진 일별 수익률로 절편·베타를 OLS 추정했다. 최소 {config['minimum_estimation_observations']}개가 없거나 시장 변동이 없으면 보류했다.",
        '- 추정 구간은 발표 전 20거래일을 비운다. 과거 다른 거시 발표일은 시장 민감도 추정에서 일괄 제거하지 않는다. 발표 당일·그 이후 자료는 적합에 쓰지 않는다.',
        '- 1일은 실제 업종 수익률에서 같은 날 시장 움직임과 사전 α·β로 계산한 기대수익률을 뺀 AR이다. 2일은 시작일의 계수를 고정한 두 일별 AR의 합인 CAR이다. 2일 실제 수익률은 복리 누적값으로 별도 보존했다.',
        '- 각 비교 구간도 그 비교일 자신의 사전 자료로 별도 추정한다. 발표 시점의 모형을 과거 비교일에 소급 적용하거나 적합 표본의 잔차를 비교 기준으로 쓰지 않는다.', '',
        '## 비교 표본과 배율','',
        '`시장조정 반응 배율 = |발표 구간 AR 또는 CAR| / 비교 구간 |AR 또는 CAR| 중앙값`',
        '- v3의 비교일 목록과 전체 ECOS 단독·복합 판정을 유지하고, 사전 모형이 유효한 비교일만 남겼다. 유효 비교일이 20개 미만이거나 기준 잔차가 0이면 배율을 보류했다.',
        '- 자체 반응과 시장조정 반응의 비교는 같은 발표일과 같은 유효 비교일을 사용해 다시 계산한 짝지은 원 배율로 수행한다. 짧은 이력 등으로 v3 전체 표본과는 다를 수 있다.',
        '- 날짜만 확인된 발표는 후보별 잔차를 별도로 저장하고 점추정에 넣지 않는다. 이들은 여전히 중복 확인에 반영돼 있다.',
        '- 같은 발표일에 여러 종목·업종이 움직였다고 발표 표본 수가 늘어난 것으로 보지 않는다. 95% 구간은 연속 3개 발표일 블록 부트스트랩 4,000회이며 10개 미만은 구간을 보류했다.', '',
        '## 선정 예시: 단독 1일, 같은 표본의 조정 전후','',
        '| 시장 | 업종 | 발표 | 같은 표본 자체 배율 | 시장조정 배율 | 탐색적 95% 구간 | 발표일 수 | 잔차 중앙값(bp) |',
        '|---|---|---|---:|---:|---|---:|---:|']
    for code,family in [('013','CPI'),('005','CPI'),('013','GDP'),('015','GDP'),('021','RATE'),('024','RATE'),('124','CPI'),('119','GDP')]:
        p=lookup[(code,family)];v=p['adjusted_reaction_multiple_median'];raw=p['paired_raw_reaction_multiple_median']
        lo,hi=p['adjusted_reaction_multiple_ci95_low'],p['adjusted_reaction_multiple_ci95_high']
        interval=f'{lo:.2f}–{hi:.2f}' if lo is not None else '표본 부족'
        signed=p['scored_signed_car_median']
        lines.append('| '+('코스피' if p['market_index_code']=='001' else '코스닥')+' | '+p['index_name']+' | '+NAMES[family]+' | '+
            (f'{raw:.2f}배' if raw is not None else '보류')+' | '+(f'{v:.2f}배' if v is not None else '보류')+f" | {interval} | {p['scored_event_dates']} | "+(f'{signed*10000:+.1f}' if signed is not None else '보류')+' |')
    lines+=['','1bp=0.01%p. 잔차가 양수면 모형 기대치보다 높은 수익률, 음수면 낮은 수익률을 뜻하며 실제 주가 상승·하락과는 다르다. 배율은 방향과 무관한 크기다. 예시는 사전에 정한 비교이며 유의한 업종 순위가 아니다.','',
        '## 전체 업종의 시장조정 1일 반응','',
        '괄호는 유효 독립 발표일 수다. 1배는 평소 잔차 수준이며 1배보다 크면 시장조정 후에도 평소보다 큰 추가 움직임이 관측됐다는 뜻이다. 같은 수익률에서 시장 요인을 뺐다는 이유만으로 배율이 반드시 작아지지는 않는다. 분모인 평소 잔차도 달라지기 때문이다.','',
        '| 업종·그룹 (코드) | CPI | GDP 속보 | 수출입 최초 | 금리 결정 |','|---|---|---|---|---|']
    for source in sources:
        code=source['code']
        lines.append('| '+source['name']+' ('+code+')'+(' *' if source['short_history'] else '')+' | '+' | '.join(cell(lookup[(code,f)]) for f in ('CPI','GDP','TRADE','RATE'))+' |')
    lines+=['','*는 2024-12-09부터 자료가 있는 지수다. 관측 이전 가격을 채우지 않으며, 추정·비교 표본이 모자라면 보류한다.','',
        '## 해석의 한계','',
        '- 여기서 업종 추가 반응은 선택한 단일 시장모형에 대한 잔차다. 거시 발표의 인과효과를 식별하거나 시장 이외 모든 공통 요인을 제거한 순수 업종 충격은 아니다.',
        '- 시장지수에는 해당 업종이 포함된다. 특히 비중이 큰 업종의 공통 반응이 함께 제거될 수 있으므로 자체 반응을 반드시 같이 본다. 지수별 과거 편입 구성까지 복원한 모형은 아니다.',
        '- 일봉이므로 장중 발표 전 움직임과 전날 밤 미국 뉴스·기업 뉴스 등이 포함될 수 있다. 전체 ECOS 달력의 단독일도 모든 뉴스가 없는 날은 아니다.',
        '- 252일 고정 베타는 국면 변화에 늦게 반응할 수 있다. 20일 추정 공백·120개 최소 표본은 파일럿 규칙이며 보편적인 최적값으로 검증하지 않았다.',
        '- 부트스트랩 구간은 사전 α·β와 비교 기준을 고정하고 발표일을 재추출한다. 모형 계수 추정·비교일 재사용의 불확실성을 모두 포함하지 않는다. 다중검정·컨센서스 분석·별점 보정은 수행하지 않았다.', '',
        '## 산출물과 재현','',
        '`python air-reaction/analyze_market_adjusted.py`와 `python air-reaction/verify_market_adjusted.py`로 실행한다.',
        '- `market_models.parquet`: 지수·거래일별 α·β, R², 표본 수와 추정 구간.',
        '- `exact_clock_reactions.parquet`: 원 반응, 시장모형 기대치, AR/CAR, 비교일 수와 조정 전후 배율.',
        '- `date_only_sensitivity.parquet`: 날짜 후보별 잔차. 점추정 대상이 아니다.',
        '- `matched_controls.parquet`: 각 비교일 자체의 사전 모형으로 계산한 잔차와 유효 여부.',
        '- `profiles.json` / `profiles.parquet`: 12개 발표 유형 전체, 1일·2일, 전체·단독·복합, 기간 분할 결과.',
        '- `manifest.json`, `verification.json`: 설정, 입력 스냅샷 해시, 수량과 독립 검산.', '']
    return '\n'.join(lines)


def run():
    adjustment=json.loads((HERE/'market-adjusted-config.json').read_text(encoding='utf-8'))
    SECTORS=reaction_root()/'sectors-v3';MARKET=reaction_root()/'full-ecos-v2'
    previous=json.loads((SECTORS/'manifest.json').read_text(encoding='utf-8'))
    config={**previous['config'],**adjustment}
    evidence=json.loads((HERE/'sector-name-evidence.json').read_text(encoding='utf-8'))
    parents=official_parent_markets(evidence,config)
    for code in config['indices']:config['indices'][code]['market_index_code']=parents[code]
    out=resolve_path(config['output_directory'],HERE);out.mkdir(parents=True,exist_ok=True)
    parts=out/'parts';parts.mkdir(exist_ok=True)
    input_paths={'market_prices':MARKET/'input_index_daily.parquet','sector_prices':SECTORS/'input_sector_indices.parquet',
        'exact':SECTORS/'exact_clock_reactions.parquet','date_only':SECTORS/'date_only_sensitivity.parquet',
        'controls':SECTORS/'matched_controls.parquet','calendar':MARKET/'full_release_calendar.parquet',
        'name_evidence':HERE/'sector-name-evidence.json','configuration':HERE/'market-adjusted-config.json'}
    hashes={name:file_hash(path) for name,path in input_paths.items()}
    profiles=[];counts=Counter();status=Counter()
    with duckdb.connect() as c:
        markets=c.execute('select * from read_parquet(?)',[str(input_paths['market_prices'])]).df()
        cal_df=c.execute("select date from read_parquet(?) where index_code='001' order by date",[str(input_paths['market_prices'])]).df()
        calendar=pd.DatetimeIndex(cal_df.date)
        records=c.execute('select * from read_parquet(?)',[str(input_paths['calendar'])]).df().to_dict('records')
        config['analysis_families']=sorted({r['analysis_family'] for r in records if r['is_analysis_target']})
        for k,source in enumerate(previous['sources'],1):
            code=source['code'];parent=parents[code]
            frame=c.execute('select * from read_parquet(?) where index_code=? order by date',[str(input_paths['sector_prices']),code]).df()
            aligned=frame.set_index('date').reindex(calendar)
            sc=aligned.close.to_numpy(dtype=float)
            mc=markets[markets.index_code==parent].set_index('date').reindex(calendar).close.to_numpy(dtype=float)
            models=rolling_models(forward_return(sc,1),forward_return(mc,1),config)
            arrays={h:window_arrays(sc,mc,models,h) for h in config['horizons']}
            model_rows=[]
            for i,day in enumerate(calendar):
                model_rows.append({'index_code':code,'market_index_code':parent,'date':day.date().isoformat(),'event_index':i,
                    'alpha':value(models['alpha'],i),'beta':value(models['beta'],i),'r_squared':value(models['r_squared'],i),
                    'residual_std':value(models['residual_std'],i),'nobs':int(models['nobs'][i]),
                    'first_index':int(models['first'][i]),'last_index':int(models['last'][i]),
                    'first_date':calendar[models['first'][i]].date().isoformat() if models['first'][i]>=0 else None,
                    'last_date':calendar[models['last'][i]].date().isoformat() if models['last'][i]>=0 else None})
            exact=c.execute('select * from read_parquet(?) where index_code=?',[str(input_paths['exact']),code]).df().to_dict('records')
            uncertain=c.execute('select * from read_parquet(?) where index_code=?',[str(input_paths['date_only']),code]).df().to_dict('records')
            controls=c.execute('select * from read_parquet(?) where index_code=?',[str(input_paths['controls']),code]).df().to_dict('records')
            adjusted,exact_controls=adjust_rows(exact,controls,calendar,arrays,models,parent,config)
            date_adjusted,date_controls=adjust_rows(uncertain,controls,calendar,arrays,models,parent,config)
            profiles.extend(summarize_adjusted(adjusted,code,config))
            status.update(row['adjustment_status'] for row in adjusted)
            for prefix,rows in [('models',model_rows),('exact',adjusted),('uncertain',date_adjusted),('controls',exact_controls+date_controls)]:
                save_parquet(c,parts/f'{prefix}-{code}.parquet',rows);counts[prefix]+=len(rows)
            counts['available_exact_car']+=sum(row['car'] is not None for row in adjusted)
            counts['scored_exact_car']+=sum(row['adjusted_reaction_multiple'] is not None for row in adjusted)
            print(json.dumps({'index':k,'total':len(previous['sources']),'code':code,'name':source['name']},ensure_ascii=False),flush=True)
        for prefix,name in [('models','market_models'),('exact','exact_clock_reactions'),('uncertain','date_only_sensitivity'),('controls','matched_controls')]:
            files=[str(parts/f'{prefix}-{source["code"]}.parquet') for source in previous['sources']]
            c.execute('create or replace temp table joined as select * from read_parquet(?)',[files])
            target=str(out/(name+'.parquet')).replace("'","''")
            c.execute(f"copy joined to '{target}' (format parquet)")
        save_parquet(c,out/'profiles.parquet',profiles)
    for name,path in input_paths.items():
        if file_hash(path)!=hashes[name]:raise ValueError('Input snapshot changed during analysis')
    manifest={'rule_version':config['rule_version'],'generated_at':datetime.now(KST).isoformat(),
        'config':config,'sources':previous['sources'],'index_count':previous['index_count'],
        'input_files':[{'name':name,'path':str(path),'sha256':hashes[name]} for name,path in input_paths.items()],
        'script_sha256':file_hash(Path(__file__)),'counts':dict(counts),'adjustment_status_counts':dict(status),
        'profile_count':len(profiles),'stars_status':'not_calibrated_or_validated','network_requests':0}
    write_json(out/'profiles.json',profiles);write_json(out/'manifest.json',manifest)
    (out/'report.md').write_text(render_report(profiles,manifest),encoding='utf-8')
    print(json.dumps({'completed':manifest['index_count'],'counts':dict(counts),'profiles':len(profiles)},ensure_ascii=False))


if __name__=='__main__':run()
