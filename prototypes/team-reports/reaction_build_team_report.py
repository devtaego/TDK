"""Create the self-contained Korean team handoff from verified v2 artifacts."""
import json
from pathlib import Path

from docx import Document
from docx.enum.table import WD_ALIGN_VERTICAL
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

ROOT=Path(__file__).resolve().parents[1]
DATA=ROOT/'data/full-ecos-v2'
OUT=Path(__file__).resolve().parent
FILE=OUT/'AIR-ECOS-발표일-시장반응-팀공유-2026-12-06.docx'
P=json.loads((DATA/'profiles.json').read_text(encoding='utf-8'))
M=json.loads((DATA/'manifest.json').read_text(encoding='utf-8'))
C=json.loads((DATA/'comparison_to_v1.json').read_text(encoding='utf-8'))
V=json.loads((DATA/'verification.json').read_text(encoding='utf-8'))
SECTOR=ROOT/'data/sectors-v3'
SP=json.loads((SECTOR/'profiles.json').read_text(encoding='utf-8'))
SM=json.loads((SECTOR/'manifest.json').read_text(encoding='utf-8'))
SV=json.loads((SECTOR/'verification.json').read_text(encoding='utf-8'))
ORDER=['CPI','GDP','TRADE','RATE','BOP','LABOR','INDUSTRY','PPI','GNI','NATIONAL_ACCOUNTS','TRADE_FINAL','HOUSING']
NAMES={'CPI':'CPI 소비자물가','GDP':'GDP 속보','TRADE':'수출입 최초','RATE':'기준금리 결정',
       'BOP':'국제수지','LABOR':'고용동향','INDUSTRY':'산업활동동향','PPI':'PPI 생산자물가',
       'GNI':'분기 국민소득 잠정','NATIONAL_ACCOUNTS':'연간 국민계정','TRADE_FINAL':'수출입 확정','HOUSING':'주택가격'}


def profile(family,code='001',horizon=1,cohort='without_other_ecos_in_window',split='pooled'):
    return next(p for p in P if p['family']==family and p['index_code']==code and p['horizon']==horizon and p['cohort']==cohort and p['split']==split)


def font(run,size=None,bold=None,color=None):
    run.font.name='Times New Roman'
    fonts=run._element.get_or_add_rPr().get_or_add_rFonts()
    for name in ('ascii','hAnsi','eastAsia','cs'): fonts.set(qn('w:'+name),'Times New Roman')
    for name in ('asciiTheme','hAnsiTheme','eastAsiaTheme','cstheme'):
        if qn('w:'+name) in fonts.attrib: del fonts.attrib[qn('w:'+name)]
    if size is not None: run.font.size=Pt(size)
    if bold is not None: run.bold=bold
    if color is not None: run.font.color.rgb=RGBColor.from_string(color)


doc=Document()
section=doc.sections[0]
section.page_width=Inches(8.5);section.page_height=Inches(11)
section.top_margin=section.bottom_margin=section.left_margin=section.right_margin=Inches(1)
section.header_distance=section.footer_distance=Inches(.45)
for name in ('Normal','Title','Subtitle','Heading 1','Heading 2','Caption','Header','Footer','List Bullet','List Number'):
    s=doc.styles[name]
    s.font.name='Times New Roman';s.font.size=Pt(12);s.font.color.rgb=RGBColor(0,0,0)
    rp=s.element.get_or_add_rPr();rf=rp.find(qn('w:rFonts'))
    if rf is None: rf=OxmlElement('w:rFonts');rp.append(rf)
    for a in ('ascii','hAnsi','eastAsia','cs'):rf.set(qn('w:'+a),'Times New Roman')
    for a in ('asciiTheme','hAnsiTheme','eastAsiaTheme','cstheme'):
        if qn('w:'+a) in rf.attrib:del rf.attrib[qn('w:'+a)]
    s.paragraph_format.space_after=Pt(6);s.paragraph_format.line_spacing=1.1
doc.styles['Title'].font.size=Pt(19)
doc.styles['Heading 1'].font.size=Pt(15)
doc.styles['Heading 1'].paragraph_format.space_before=Pt(12)
doc.styles['Heading 1'].paragraph_format.keep_with_next=True
doc.styles['Heading 2'].font.size=Pt(12)
doc.styles['Heading 2'].paragraph_format.keep_with_next=True
for border in doc.styles['Title'].element.xpath('./w:pPr/w:pBdr/w:bottom'):border.set(qn('w:val'),'nil')
for name in ('Caption','Header','Footer'):doc.styles[name].font.size=Pt(10)
doc.core_properties.title='AIR ECOS 발표일 시장 반응 분석 팀 공유'
doc.core_properties.subject='전체 국내 발표 중복을 반영한 일봉 반응 분석과 후속 과제'
doc.core_properties.author='AIR 프로젝트'
doc.core_properties.keywords='AIR, ECOS, 일봉, 발표 중복, 시장 반응, 팀 공유'

header=section.header.paragraphs[0]
header.alignment=WD_ALIGN_PARAGRAPH.RIGHT
font(header.add_run('AIR 분석 공유  /  2026년 12월 6일'),10,color='595959')
footer=section.footer.paragraphs[0]
footer.alignment=WD_ALIGN_PARAGRAPH.CENTER
field=OxmlElement('w:fldSimple');field.set(qn('w:instr'),'PAGE');footer._p.append(field)


def para(text='',style=None,bold=False,size=None):
    p=doc.add_paragraph(style=style)
    p.paragraph_format.widow_control=True
    font(p.add_run(text),size,bold)
    return p


def heading(text,level=1):return para(text,'Heading '+str(level))


def caption(text):return para(text,'Caption')


def bullet(label,text):
    p=doc.add_paragraph(style='List Bullet')
    font(p.add_run(label+' '),bold=True)
    font(p.add_run(text))
    return p


def page(title):
    heading(title)


def table(headers,rows,widths,number_cols=(),size=11.5,compact=False):
    t=doc.add_table(rows=1,cols=len(headers));t.autofit=False
    for col,width in zip(t.columns,widths):col.width=Inches(width)
    for cells,values,is_header in [(t.rows[0].cells,headers,True)]+[(t.add_row().cells,row,False) for row in rows]:
        for i,(cell,text,width) in enumerate(zip(cells,values,widths)):
            cell.width=Inches(width);cell.vertical_alignment=WD_ALIGN_VERTICAL.CENTER
            tcPr=cell._tc.get_or_add_tcPr()
            margins=OxmlElement('w:tcMar')
            for side,value in (('top',30 if compact else 65),('bottom',30 if compact else 65),('left',80),('right',80)):
                el=OxmlElement('w:'+side);el.set(qn('w:w'),str(value));el.set(qn('w:type'),'dxa');margins.append(el)
            tcPr.append(margins)
            borders=OxmlElement('w:tcBorders')
            for side in ('top','bottom','left','right'):
                el=OxmlElement('w:'+side);el.set(qn('w:val'),'single');el.set(qn('w:sz'),'4');el.set(qn('w:color'),'D9D9D9');borders.append(el)
            tcPr.append(borders)
            if is_header:
                shading=OxmlElement('w:shd');shading.set(qn('w:fill'),'E7E6E6');tcPr.append(shading)
            p=cell.paragraphs[0]
            p.paragraph_format.space_after=Pt(0)
            p.paragraph_format.line_spacing=Pt(13) if compact else 1.05
            p.alignment=WD_ALIGN_PARAGRAPH.RIGHT if i in number_cols else WD_ALIGN_PARAGRAPH.LEFT
            font(p.add_run(str(text)),size,bold=is_header)
        trPr=cells[0]._tc.getparent().get_or_add_trPr()
        no_split=OxmlElement('w:cantSplit');trPr.append(no_split)
        if is_header:
            repeat=OxmlElement('w:tblHeader');trPr.append(repeat)
            for cell in cells:cell.paragraphs[0].paragraph_format.keep_with_next=True
    return t


def mult(p):
    value=p['reaction_multiple_median']
    return f"{value:.2f}배 ({p['scored_event_dates']})" if value is not None else '산출 보류'


def interval(p):
    lo,hi=p['reaction_multiple_ci95_low'],p['reaction_multiple_ci95_high']
    return f'{lo:.2f}–{hi:.2f}' if lo is not None else '표본 부족'


# 1. Reader-facing outcome and product decisions.
para('AIR 거시 발표 반응 분석','Title')
para('팀 공유용  /  기준일 2026년 12월 6일  /  시장 v2, 업종 v3','Subtitle',size=11)
para('국내 거시 발표의 과거 시장 반응을 로컬 일봉으로 계산했다. 처음에는 CPI, GDP 속보, 수출입 최초 발표, 기준금리 결정 4종을 분석했고, 같은 날 다른 발표가 겹치는 문제를 반영해 전체 ECOS 발표 달력으로 확장했다. [1–3]')
para('시장지수 2개와 추가 업종·그룹 지수 45개의 발표일 반응까지 계산했다. 시장 전체의 단독 표본에서는 CPI와 GDP 속보의 배율이 상대적으로 컸다. 결과는 관측 반응이며 지표의 고유 인과효과나 검증된 중요도 별점으로 확정하지 않았다.',bold=True)
heading('이번에 확정한 운영 원칙')
table(['분리할 정보','AIR에서의 의미'],[
    ['캘린더 기본 중요도','발표 전에 한국 증시에서 주목해야 할 정도. 초기 운영 기준으로 관리한다.'],
    ['발표 후 관측 반응','실제 등락률, 평소 대비 절대 반응 배율, 거래량과 추정 불확실성. 이번 분석의 범위다.'],
    ['보유 종목 관련성','사용자 보유 종목과 사건의 관계. 시장 반응 점수와 별도로 연결할 후속 영역이다.']],[1.65,4.85])
para('상승·하락 방향은 중요도와 분리한다. 종목별 반응도를 최종 목표로 하되, 종목 근거가 부족하면 섹터 기준 추정을 명시한다. 현재 시장·업종지수의 자체 반응을 계산했고 개별 종목 분석은 후속 단계다.')
heading('현재 완료 범위')
bullet('발표 범위:', '39개 시계열을 공식 문서 기준 562개 발표 묶음으로 정리했다. 중복 확인용 후속 수출입 자료 1개를 추가해 달력은 563개다.')
bullet('시세 범위:', '기존 로컬 일봉 47개를 사용했다. 추가 지수 45개 중 5개는 2024년 12월부터만 자료가 있다. [5]')
bullet('결과와 검증:', '단독·복합 구간을 구분했다. 분석 테스트 22개, 시장 독립 검산 17개, 업종 검산 11개 항목을 통과했다. [4, 5]')

# 2. Coverage and timing provenance.
page('1. 수집 범위와 발표 시각')
para('발표일 기준 분석 창은 2021년 12월 5일~2026년 12월 4일이다. 기존 공식 원문 522개에 회차 527개가 연결돼 있었으며, 같은 문서의 연간 잠정·확정 수치는 하나의 발표로 합쳤다. 여기에 금리 결정 40개를 더해 562개 분석 대상을 구성했다. [1, 2]')
rows=[]
for family in ORDER:
    p=profile(family,cohort='all_exact_clock')
    total=p['source_bundle_count'];date_only=p['date_only_source_count']
    rows.append([NAMES[family],total,total-date_only,date_only])
table(['공식 발표 묶음','전체','시각 확인','날짜만 확인'],rows,[2.75,1.0,1.35,1.4],(1,2,3))
caption('합계 562개: 시각 확인 458개, 날짜만 확인 104개. 후속 수출입 상세 1개는 이 표의 분석 대상에 포함하지 않고 중복 확인에만 사용했다.')
heading('시각의 근거와 남은 누락',2)
para('CPI와 GDP 속보는 08:00, 수출입 최초는 09:00의 공식 원문 시각을 사용했다. PPI는 원문에 명시된 인터넷 매체의 06:00 보도 허용 시각을 읽었으며 석간 지면 시각과 구분했다. 국제수지, 고용·산업활동 등의 추가 확인 시각도 원문 헤더에서 추출했다.')
para('금리 결정 40회는 연합뉴스 1보의 최초 송고 시각을 대용시각으로 사용했다. 공식 배포시각이나 시장 전체의 절대 최초 인지시각이 증명된 것은 아니다. 주택가격 60회, 수출입 확정 42회, 고용·산업활동 각 1회는 날짜 자료로 남겼다.')
para('2026년 7월 수출입 최초 발표는 미확보 상태다. 별도로 확보한 상세 후속 보고서로 최초 발표를 대체하지 않았다. ECOS의 대상 월·분기와 게시판 등록일도 실제 발표일과 구분했다.')

# 3. Daily methodology.
page('2. 일봉 분석 방법과 비교일')
para('T는 발표 정보를 반영할 수 있는 첫 관측 거래일이다. 이번 시각 확인 자료는 모두 15:00 이전이므로 발표일에 일봉이 있으면 그날, 휴장일이면 다음 관측 거래일을 T로 연결했다. 장중 발표의 하루 수익률에는 발표 전 움직임도 포함된다.')
table(['분석 구간','수익률 구간','용도'],[
    ['1거래일','T−1 종가 → T 종가','주 분석'],
    ['2거래일','T−1 종가 → T+1 종가','반응이 다음 거래일까지 이어지는지 보는 보조 분석']],[1.15,2.65,2.7])
heading('반응 배율의 정의',2)
para('회차별 반응 배율 = 발표 구간의 절대 수익률 ÷ 해당 회차 비교일의 절대 수익률 중앙값',bold=True)
para('지표별 배율은 회차별 배율을 계산한 뒤 발표일별 중앙값으로 집계한다. 1배는 평소 수준, 1배 초과는 더 큰 등락, 1배 미만은 더 작은 등락을 뜻한다. 배율은 방향을 나타내지 않는다. 실제 등락률과 일 거래량 배율도 별도로 보존했다.')
table(['비교일 조건','현재 고정 규칙'],[
    ['과거 자료만 사용','발표 전 최대 504거래일에서 찾는다. 비교 구간의 끝도 발표 거래일 이전이다.'],
    ['요일과 보유 기간','같은 시작 요일이며 직전 종가부터 첫날·구간 끝까지의 달력 간격도 같아야 한다.'],
    ['직전 변동성','직전 20일 수익률 변동성이 사건 직전 변동성의 0.5~2배인 날을 후보로 둔다.'],
    ['비교일 수','변동성이 가까운 순으로 최대 40개를 고른다. 20개 미만이면 배율을 보류한다.'],
    ['발표와 겹치는 날 제외','전체 달력의 확실·가능 발표 거래일과 그 다음 거래일이 닿는 구간을 제외한다.'],
    ['확보 범위 제한','발표 이력 확보 시작일 이전은 비교일로 쓰지 않는다. 초기 회차의 실제 수익률은 남긴다.']],[1.5,5.0])
para('탐색적 95% 구간은 시간순으로 연속된 발표일 3개씩을 묶어 재추출하는 블록 부트스트랩 4,000회로 계산했다. 유효 발표일이 10개 미만이면 구간을 보류한다. 20개 비교일과 10개 발표일은 이번 파일럿 규칙이며 일반적인 충분 표본 기준은 아니다.')
caption('기간 분할은 2021-12-05~2024-12-04와 2024-12-05~2026-12-04다. 등급 경계나 예측모형을 학습·검증한 결과는 아니다. [3]')

# 4. Confounding audit.
page('3. 중복 발표와 단독 표본')
para('하루 수익률 하나에 여러 발표가 연결될 수 있다. 이를 각각 독립 반응으로 계산하거나 특정 지표의 단독 효과로 배분하지 않는다. 원 수익률은 지수·거래일·분석 구간마다 한 번만 저장하고 해당 발표 목록을 연결했다.')
table(['분류','현재 판정'],[
    ['확실한 중복','확인된 다른 발표 시각이 분석 구간에 들어온다.'],
    ['중복 가능','시각 미확인 자료의 후보 거래일이 구간에 닿는다.'],
    ['수집 달력 내 단독','위 두 종류가 모두 없다. 모든 뉴스가 없는 날이라는 뜻은 아니다.']],[1.5,5.0])
para('날짜 자료는 발표시각을 임의로 채우지 않았다. 거래일 게시 자료는 당일·다음 거래일, 휴장일 게시 자료는 다음 관측 거래일을 후보로 둔다. 게시판 등록 자체가 늦었다면 이 후보로 실제 공개일을 모두 포괄할 수 없다는 한계가 남는다.')
rows=[]
for family in ORDER:
    if family=='HOUSING':continue
    p=profile(family,cohort='all_exact_clock')
    n=p['exact_clock_release_count'];a=p['definite_overlap_release_count'];b=p['possible_only_overlap_release_count']
    rows.append([NAMES[family],n,a,b,n-a-b])
table(['발표','시각 확인','확실 중복','가능만','단독'],rows,[2.55,1.0,1.0,.85,1.1],(1,2,3,4))
caption('1거래일 기준. “가능만”은 확실한 중복은 없지만 날짜 자료가 겹칠 수 있는 회차다. 주택가격 60개는 시각이 없어 위 표본에 들어가지 않지만 중복 확인에는 사용했다.')
para('시각 확인 458회 중 1일 구간의 확실한 중복은 77회, 중복 가능만 있는 경우는 35회로 합계 112회(24.5%)다. 2일 구간은 209회와 39회로 합계 248회(54.1%)다. 이는 발표 회차 수이며 서로 다른 거래일 수가 아니다.',bold=True)

# 5. Primary results with uncertainty.
page('4. 단독 구간의 1일 반응 결과')
para('전체 ECOS 달력의 확실·가능 중복을 제외하고 비교일을 다시 고른 결과다. 괄호는 배율 산출에 사용한 독립 발표일 수다. 비교일이 부족한 회차는 배율에서 제외되므로, 수집한 발표 전체 횟수보다 적다. [3]')
rows=[]
for family in ORDER:
    left,right=profile(family,'001'),profile(family,'101')
    rows.append([NAMES[family],mult(left),interval(left),mult(right),interval(right)])
table(['발표','코스피\n배율 (회차)','95% 구간','코스닥\n배율 (회차)','95% 구간'],rows,[2.05,1.2,1.0,1.2,1.05],(1,2,3,4),size=11)
caption('95% 구간은 탐색적 추정 구간이다. 비교일의 기준값을 고정한 상태에서 발표일을 재추출하므로 비교 기준 자체의 불확실성을 모두 반영하지 않는다.')
heading('결과를 읽을 때',2)
bullet('CPI와 GDP:', '이 표본에서는 두 시장 모두 1배보다 큰 점추정치와 구간이 관측됐다. 다중검정·미국 뉴스·그 밖의 동시 사건을 통제한 지표 고유 효과로 확정하지 않는다.')
bullet('그 밖의 수치:', '반응 배율이 1배보다 크거나 작더라도 구간이 넓다. 분기 국민소득은 유효 발표일이 각각 7회라 참고치이며 구간을 보류했다.')
bullet('산출 보류:', '주택가격은 시각이 미확인이다. 연간 국민계정과 수출입 확정은 전체 달력에서 단독 표본이 없어 단독 점추정을 보류했다.')
bullet('별점:', '이 연속 반응 배율을 바로 1~3개 별점으로 바꾸지 않는다. “근거 부족”을 “중요도 낮음”으로 취급하지 않는다.')

# 6. Comparison, boundaries and next actions.
page('5. 업종 및 그룹 지수 확장')
para('추가로 저장된 45개 지수에 시장 분석과 같은 전체 ECOS 달력, 비교일 및 단독·복합 판정 규칙을 적용했다. 분석은 12개 발표 유형 전체와 1일·2일 구간으로 수행했고, 부록에는 최초 분석 대상 네 발표의 단독 1일 배율을 제시했다. [5]')
para('저장된 47개 지수 코드의 이름은 키움 공식 ka10101 업종코드 목록과 모두 대조했다. 문서에는 현재 공식 명칭을 사용한다. 과거 시점별 편입 종목이나 업종 분류 이력을 복원한 것은 아니다. [6]')
table(['구분','분석 상태'],[
    ['시장·추가 지수','코스피·코스닥 2개와 업종·그룹 45개. 제조 등 포괄 지수가 있어 서로 배타적인 45개 산업으로 해석하지 않는다.'],
    ['이력이 충분한 추가 지수','40개는 2018-04-02~2026-12-04에 2,129행씩 있어 고정된 5년 발표 창에 활용했다.'],
    ['이력이 짧은 추가 지수','코스피 부동산(028), IT 서비스(029), 오락/문화(030), 코스닥 통신(128), IT 서비스(129)는 2024-12-09부터 484행이다.'],
    ['새 지수의 과거 구간','첫 관측 이전 가격·수익률을 채우지 않았다. 비교일이 부족하면 반응 배율을 보류한다.'],
    ['현재 측정 대상','각 업종·그룹 지수 자체의 평소 대비 절대 반응이다. 시장 민감도를 조정한 업종 잔차는 아직 추정하지 않았다.']],[1.55,4.95])
def sector_point(code,family):
    return next(p for p in SP if p['index_code']==code and p['family']==family and p['horizon']==1 and p['cohort']=='without_other_ecos_in_window' and p['split']=='pooled')
example_a=sector_point('013','CPI');example_b=sector_point('005','CPI')
para(f"예를 들어 CPI 발표의 단독 구간에서 코스피 전기/전자(013)는 {mult(example_a)}, 음식료/담배(005)는 {mult(example_b)}로 나왔다. 같은 발표라도 지수별 평소 대비 반응 크기가 다르다. 유효 표본과 기간은 다를 수 있으므로 이 차이를 업종 고유 효과로 확정하지 않는다.")
para('45개 지수와 여러 발표를 동시에 비교하면 우연히 큰 배율이 나타날 가능성도 커진다. 아직 다중검정을 수행하지 않았으므로 부록을 확정 순위표나 매매 방향으로 사용하지 않는다. 신뢰구간, 표본 수와 이후 기간의 재현성을 함께 검토해야 한다.')

page('6. 이전 결과와 비교 및 후속 과제')
para('같은 현재 시세로 기존 네 지표 달력 기준을 다시 계산한 뒤 비교했다. 따라서 아래 차이는 전체 달력으로 비교일을 다시 고른 효과와 복합 구간을 제외한 효과가 함께 반영된 것이다. 최초 발행 값은 별도 비교 파일에 보존했다. [3]')
rows=[]
for code in ('001','101'):
    for family in ('CPI','GDP','TRADE','RATE'):
        row=next(r for r in C if r['index_code']==code and r['family']==family and r['cohort']=='without_other_ecos_in_window')
        before=f"{row['old_reaction_multiple']:.2f}배 ({row['old_scored_count']})"
        after=f"{row['new_reaction_multiple']:.2f}배 ({row['new_scored_count']})" if row['new_reaction_multiple'] is not None else '보류'
        rows.append(['코스피' if code=='001' else '코스닥',NAMES[family],before,after])
table(['시장','발표','기존 네 지표 달력','전체 달력 내 단독'],rows,[.85,2.0,1.8,1.85],(2,3))
heading('현재 결과가 답하지 못하는 것',2)
para('현재 분석은 발표일의 관측 반응을 보여준다. 일봉으로 장중 발표 전후를 분리하거나, 같은 구간의 여러 발표에 기여도를 배분할 수 없다. 발표 전 컨센서스가 없어 “예상보다 높았다”는 서프라이즈나 다음 발표의 상승·하락 방향도 추정하지 않았다.')
para('미국 지표, 기업 실적·공시, 정책과 지정학 뉴스는 이번 국내 ECOS 중복 달력의 범위 밖이다. 단독일이 특정 요일·국면에 집중될 수 있어 단독 표본의 배율을 모든 회차로 일반화해서는 안 된다.')
heading('권장 후속 순서',2)
bullet('중복과 시각 보완:', '날짜 자료의 실제 공개일·시각을 보강하고 주요 미국 발표를 중복 확인 달력에 추가한다.')
bullet('업종 보강과 종목 확장:', '업종 자체 반응에 시장 민감도 조정 잔차를 추가한다. 종목에는 수정주가, 거래정지·신규상장·상장폐지, 당시 업종분류와 기업 뉴스를 추가 점검한다.')
bullet('등급 보정:', '표본 수·구간·다중검정·기간별 재현성을 검토한 후 별점 경계를 정한다. 종목 자체 근거가 부족하면 섹터 추정임을 표시하고, 섹터 근거도 부족하면 판단을 보류한다.')

# 7. Handoff and auditability.
page('7. 검증 근거와 재현 안내')
para('분석 코드는 현재 AIR 작업 폴더의 air-reaction에 있다. 외부 시세 재수집 없이 로컬 파일만 읽었고, 원본 및 초기 v1 결과를 보존했다. v2에는 지수 입력 스냅샷과 원문·설정·스크립트 해시를 남겼다. [4]')
table(['구분','확인 결과'],[
    ['분석 테스트','22개 통과. 수익률 구간, 미래 자료 유입, 휴장일, 날짜 후보, 독립 표본과 짧은 업종 이력을 점검했다.'],
    ['독립 검산','시장 17개, 업종 11개 항목 통과. 원본 종가, 중복 수, 비교일·기준값, 입력 해시와 업종명 연결을 확인했다.'],
    ['현재 시각 확인 관측값','458개 발표 × 2개 지수 × 2개 구간 = 1,832건. 이 중 배율 산출 448건, 비교일 부족 등으로 보류 1,384건.'],
    ['업종 확장 관측값','45개 지수에 시각 확인 표본용 레코드 41,220건을 만들었다. 실제 수익률은 38,550건, 배율 산출은 9,462건이다.'],
    ['독립 표본 주의','시장·업종 수를 곱해 발표 횟수가 늘어난 것으로 보지 않는다. 날짜 후보도 독립 발표로 두 배 계산하지 않는다.']],[1.5,5.0])
heading('실행 명령',2)
for command in ('python air-reaction/analyze_all_ecos.py','python air-reaction/verify_full_ecos.py','python air-reaction/analyze_sectors.py','python air-reaction/verify_sectors.py',"python -m unittest discover -s air-reaction -p 'test_*.py' -v"):
    para(command,size=10.5)
para('입력은 데이터분석/data/raw/index_daily의 시장·업종 지수 47개다. hist_daily의 개별 종목 4,223개는 이번 분석에 사용하지 않았다. 입력 스냅샷을 보관하므로 이후 외부 수집기가 원본을 갱신해도 당시 계산 근거를 확인할 수 있다.')
heading('팀원이 찾아볼 근거 파일',2)
caption('아래 번호는 본문과 표의 근거 위치다. 경로는 AIR 작업 폴더 기준이며, 이 문서는 해당 파일 없이도 주요 결과를 읽을 수 있도록 작성했다.')
table(['근거','파일과 용도'],[
    ['[1] 수집·시각','air-ecos/README.md\n공식 발표 수집 범위와 기존 발표 시각의 검증 기준.'],
    ['[2] 전체 발표 달력','air-reaction/data/full-ecos-v2/\nfull_release_calendar.parquet\n발표 묶음과 시각 근거, 날짜 후보 거래일.'],
    ['[3] 결과와 비교','같은 v2 폴더의 report.md, profiles.json, comparison_to_v1.json. 전체·단독·복합 및 기간 분할 결과.'],
    ['[4] 재현·검증','같은 v2 폴더의 manifest.json, verification.json, input_index_daily.parquet. 입력 스냅샷과 해시, 검산 결과.'],
    ['[5] 업종 결과','air-reaction/data/sectors-v3/의 report.md, profiles.json, manifest.json, verification.json. 업종별 전체 결과와 검산.'],
    ['[6] 업종명 근거','air-reaction/sector_names.json 및 sector-name-evidence.json. 키움 공식 ka10101 응답과 현재 명칭 연결.']],[1.45,5.05],size=10.5,compact=True)

# Sector matrices are kept on dedicated pages for comparison across all rows.
for market,label in (('0','코스피'),('1','코스닥')):
    doc.add_page_break()
    heading('부록. '+label+' 업종별 핵심 발표 반응')
    para('전체 ECOS 달력 내 단독 구간의 1일 반응 배율이다. 괄호는 유효 독립 발표일 수이며 10회 미만은 참고치다. 별표는 자료가 2024-12-09부터인 지수다.',size=11)
    rows=[]
    for source in SM['sources']:
        if (int(source['code'])<100)!=(market=='0'):continue
        name=source['name']+' ('+source['code']+')'+(' *' if source['short_history'] else '')
        rows.append([name]+[mult(sector_point(source['code'],family)) for family in ('CPI','GDP','TRADE','RATE')])
    table(['업종·그룹 (코드)','CPI','GDP 속보','수출입 최초','기준금리'],rows,[2.1,1.1,1.1,1.1,1.1],(1,2,3,4),size=10.5,compact=True)
    caption('지수 자체 반응이며 시장조정 잔차나 인과효과를 뜻하지 않는다. 업종 간 중복이 가능하다. 상세 95% 구간과 나머지 발표 유형은 [5]의 profiles.json에 있다.')

OUT.mkdir(parents=True,exist_ok=True)
doc.save(FILE)
receipt={'document':str(FILE),'analysis_version':M['rule_version'],'source_profile_count':len(P),
    'sector_version':SM['rule_version'],'sector_index_count':SM['index_count'],'sector_profile_count':len(SP),
    'calendar_analysis_bundles':M['calendar']['analysis_target_bundles'],
    'verification_status':V['status'],'verification_checks':len(V['checks']),
    'native_tables':len(doc.tables),'tests_passed':22}
(OUT/'build-receipt.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
print(json.dumps(receipt,ensure_ascii=False))
