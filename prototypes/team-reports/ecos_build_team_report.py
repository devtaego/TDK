"""Build the team report from recorded collection evidence; no API or DB writes."""
from pathlib import Path
import json
import ast
from docx import Document
from docx.shared import Inches,Pt,RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT,WD_CELL_VERTICAL_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.opc.constants import RELATIONSHIP_TYPE as RT

HERE=Path(__file__).resolve().parents[1]
OUT=Path(__file__).resolve().parent
def read(path):return json.loads((HERE/path).read_text(encoding='utf-8'))
stats=read('data/collection-verification.json')
archive=read('data/official-macro/archive-verification.json')
values=read('data/official-macro/value-verification.json')
times=read('data/release-times/priority-release-times.json')
time_check=read('data/release-times/verification.json')
yonhap=read('data/release-times/yonhap/rate-times.json')
time_service=read('data/release-times/yonhap-service-verification.json')[0]['verification']
registry=read('series-registry.json')['definitions']
series={s['series_id']:s for s in stats['series']}
assert len(registry)==39 and sum(s['rows'] for s in series.values())==3594
assert archive['active_documents']==522 and values['parsed_facts']==1331
assert time_check['records']==180 and time_check['yonhap_proxy_clocks']==40
assert yonhap['report']['verified']==40 and time_service['yonhap_proxy_records']==8
assert time_service['records']==36 and time_service['original_fact_hash']=='3b9ad46fae05e681cb6c71783eb5db3f'
for family,count,clock in [('CPI',60,'08:00'),('GDP',20,'08:00'),('TRADE',59,'09:00')]:
    selected=[r for r in times['rows'] if r['family']==family]
    assert len(selected)==count and {r['release_at_kst'][11:16] for r in selected}=={clock}

doc=Document();sec=doc.sections[0]
sec.page_width=Inches(8.5);sec.page_height=Inches(11)
sec.top_margin=sec.bottom_margin=sec.left_margin=sec.right_margin=Inches(1)
sec.header_distance=sec.footer_distance=Inches(.45)
for name in ['Normal','Title','Subtitle','Heading 1','Heading 2','List Bullet','List Number','Header','Footer']:
    st=doc.styles[name];st.font.name='Times New Roman';st.font.color.rgb=RGBColor(0,0,0)
    rp=st.element.get_or_add_rPr();fonts=rp.find(qn('w:rFonts'))
    if fonts is None:fonts=OxmlElement('w:rFonts');rp.insert(0,fonts)
    for key in ['ascii','hAnsi','eastAsia','cs']:fonts.set(qn('w:'+key),'Times New Roman')
    for key in list(fonts.attrib):
        if key.endswith('Theme'):del fonts.attrib[key]
    st.paragraph_format.line_spacing=1.1
    st.paragraph_format.space_after=Pt(6)
doc.styles['Normal'].font.size=Pt(12)
doc.styles['Title'].font.size=Pt(18)
doc.styles['Heading 1'].font.size=Pt(15)
doc.styles['Heading 1'].paragraph_format.space_before=Pt(12)
doc.styles['Heading 2'].font.size=Pt(12)
doc.styles['Heading 2'].paragraph_format.space_before=Pt(7)
for b in doc.styles['Title'].element.xpath('./w:pPr/w:pBdr/w:bottom'):b.set(qn('w:val'),'nil')
doc.core_properties.title='AIR ECOS 수집 및 검증 결과'
doc.core_properties.subject='팀 공유용 수집 범위, 적재 결과, 테스트 및 한계'
doc.core_properties.author='AIR 프로젝트'
doc.core_properties.keywords='ECOS, DuckDB, Supabase, 수집, 검증'

header=sec.header.paragraphs[0];header.text='AIR 프로젝트  /  데이터 수집 결과';header.runs[0].font.size=Pt(9)
footer=sec.footer.paragraphs[0];footer.alignment=WD_ALIGN_PARAGRAPH.CENTER
footer.add_run('2026-12-06  /  ').font.size=Pt(9)
fld=OxmlElement('w:fldSimple');fld.set(qn('w:instr'),'PAGE');footer._p.append(fld)

def p(text='',style=None,size=None):
    a=doc.add_paragraph(text,style)
    if size:
        for r in a.runs:r.font.size=Pt(size)
    return a
def h(text):doc.add_heading(text,1)
def sub(text):doc.add_heading(text,2)
def note(text):return p(text,size=9)
def link(para,label,url):
    relation=para.part.relate_to(url,RT.HYPERLINK,is_external=True)
    hyperlink=OxmlElement('w:hyperlink');hyperlink.set(qn('r:id'),relation)
    run=OxmlElement('w:r');props=OxmlElement('w:rPr')
    fonts=OxmlElement('w:rFonts')
    for key in ['ascii','hAnsi','eastAsia','cs']:fonts.set(qn('w:'+key),'Times New Roman')
    props.append(fonts)
    color=OxmlElement('w:color');color.set(qn('w:val'),'0563C1');props.append(color)
    underline=OxmlElement('w:u');underline.set(qn('w:val'),'single');props.append(underline)
    size=OxmlElement('w:sz');size.set(qn('w:val'),'22');props.append(size)
    run.append(props);text=OxmlElement('w:t');text.text=label;run.append(text)
    hyperlink.append(run);para._p.append(hyperlink)
def page(title):
    heading=doc.add_heading(title,1)
    heading.paragraph_format.page_break_before=True
def table(headers,rows,widths,size=10.5):
    t=doc.add_table(rows=1,cols=len(headers));t.alignment=WD_TABLE_ALIGNMENT.CENTER;t.autofit=False
    for c,w in zip(t.columns,widths):c.width=Inches(w)
    for cell,w,txt in zip(t.rows[0].cells,widths,headers):cell.width=Inches(w);cell.text=str(txt)
    repeat=OxmlElement('w:tblHeader');t.rows[0]._tr.get_or_add_trPr().append(repeat)
    for row in rows:
        cells=t.add_row().cells
        for cell,w,txt in zip(cells,widths,row):cell.width=Inches(w);cell.text=str(txt)
    for i,row in enumerate(t.rows):
        pr=row._tr.get_or_add_trPr();pr.append(OxmlElement('w:cantSplit'))
        for cell in row.cells:
            cell.vertical_alignment=WD_CELL_VERTICAL_ALIGNMENT.TOP
            tcpr=cell._tc.get_or_add_tcPr()
            shade=OxmlElement('w:shd');shade.set(qn('w:fill'),'E7E6E6' if i==0 else 'FFFFFF');tcpr.append(shade)
            margins=OxmlElement('w:tcMar')
            for side in ['top','left','bottom','right']:
                x=OxmlElement('w:'+side);x.set(qn('w:w'),'65');x.set(qn('w:type'),'dxa');margins.append(x)
            tcpr.append(margins)
            for para in cell.paragraphs:
                para.paragraph_format.space_after=Pt(3);para.paragraph_format.line_spacing=1.05
                if i==0:para.paragraph_format.keep_with_next=True
                for r in para.runs:r.font.size=Pt(size);r.bold=(i==0)
    borders=OxmlElement('w:tblBorders')
    for side in ['top','left','bottom','right','insideH','insideV']:
        x=OxmlElement('w:'+side);x.set(qn('w:val'),'single');x.set(qn('w:sz'),'4');x.set(qn('w:color'),'D9D9D9');borders.append(x)
    t._tbl.tblPr.append(borders)
    return t

p('AIR ECOS 수집 및 검증 결과','Title')
p('팀 공유용 최종 정리  /  2026-12-06 KST 발표 시각 보완판',size=10)
p('전국 및 총계 중심 ECOS 39개 시계열을 실제 API로 수집했다. 5년 범위의 관측값 3,594건을 DuckDB에 보관하고, 최근 1년 범위의 693건을 Supabase에 적재했다. 중요지표의 발표 시각도 보완했으며, 기준금리 결정은 연합뉴스 1보 최초 송고 시각을 기준으로 사용한다.')
table(['구분','로컬 보관','Supabase'],[
    ['ECOS 관측값','39개 계열, 3,594건','39개 계열, 693건'],
    ['거시 공식 발표문','522개 문서, 527회차','103개 문서, 104회차'],
    ['원문에서 추출한 발표값','1,331건','248건'],
    ['금리 공식 결정문 PDF','40개, 모두 대조 일치','최근 1년 8개, 기존 사건에 연결'],
    ['중요지표 발표 시각','180개 기록, 금리 40회 포함','36개 기록, 금리 8회 포함'],
],[1.8,2.35,2.35],11)
note('근거: S1, S3, S5, S6, S11~S13. 시각 180개는 후속 상세 보고서 1개를 포함한다. ECOS 관측값, 원문 발표값 및 발표 시각은 서로 다른 자료이므로 합산하지 않는다.')
sub('저장 기간과 날짜 기준')
p('이번 완료 실행의 고정 범위는 2021-12-05~2026-12-04이며, Supabase 발행 범위는 2025-12-05~2026-12-04다. 수집 도중 날짜가 바뀌었지만 재현 가능한 비교를 위해 이 범위를 유지했다.')
p('ECOS 월별 및 분기별 관측값은 기간 종료일이 범위에 포함되는 완료 기간을 선택한다. 월별 요청은 2021년 12월~2026년 11월, 분기별 요청은 2021년 4분기~2026년 3분기다. 원 발표문은 공식 발표일을 기준으로 선택하므로 발표 대상 기간이 이보다 앞설 수 있다.')

page('1. ECOS에서 수집한 39개 계열')
p('기존 로컬 ECOS_API_KEY 설정을 사용했다. 각 계열의 통계표, 전체 항목 코드, 주기, 단위, 원 발표기관과 계절조정 여부를 공식 메타데이터로 확인했다. 세부 계열 ID와 API 항목 코드는 부록에 수록했다.')
table(['분류 / 계열 수','수집한 내용','로컬 건수'],[
    ['기준금리 / 1','한국은행 기준금리 일별 수준','1,825'],
    ['물가 / 2','소비자물가지수(CPI), 생산자물가지수(PPI)의 총지수','119'],
    ['고용 / 10','취업자 수, 실업자 수, 실업률, 고용률, 경제활동참가율. 각 항목의 원계열 및 계절조정 계열','590'],
    ['성장 / 9','실질 GDP 및 GNI의 원계열과 계절조정 수준, 명목 GDP 원계열, GDP 및 GNI의 전기비와 전년동기비','175'],
    ['소비 / 6','실질 민간소비 계절조정 수준과 전기비 및 전년동기비, 소매판매 경상 원계열과 불변 원계열 및 계절조정 지수','237'],
    ['생산 및 무역 / 7','전산업 및 제조업 생산의 원계열과 계절조정 지수, 수출금액, 수입금액, 경상수지','412'],
    ['주택 / 2','한국부동산원 전국 주택종합 및 아파트 매매가격지수','118'],
    ['재고 / 2','제조업 생산자제품 재고지수의 원계열 및 계절조정 계열','118'],
    ['합계 / 39','일별 1개, 월별 26개, 분기별 12개','3,594'],
],[1.25,4.55,.7],10.5)
note('근거: S1, S9. SA는 계절조정, NSA는 원계열, 전기비는 QoQ, 전년동기비는 YoY를 의미한다.')
sub('수집 실행에서 실제 제공된 최신 기간')
p('금리는 2026-12-03, CPI는 2026년 11월, PPI와 대부분의 월별 지표는 10월, 경상수지는 9월까지다. 실질 GDP와 성장률 및 민간소비는 2026년 3분기, GNI와 명목 GDP는 2분기까지 제공됐다.',size=11)
p('말단 미제공 기간은 실행 기록에 남겼다. GNI 4개 계열의 3분기 명시적 NULL은 미발표 예외로 기록하며 0으로 변환하지 않는다. 중간 기간의 누락이나 NULL은 오류로 처리한다.',size=11)

page('2. 공식 발표문과 발표 당시 수치')
p('발표 당시 수치를 확인하기 위해 한국은행, 국가데이터처(구 통계청), 한국부동산원과 관세청의 공식 원문을 ECOS 최신 개정값과 별도로 수집했다.',size=11)
table(['원 발표 자료','문서 수','비고'],[
    ['GDP 속보 / 분기 국민소득 잠정','20 / 19','분기와 발표 단계를 구분'],
    ['연간 국민계정 및 기준년 개편','5','연도와 단계별 10회차'],
    ['CPI / PPI / 고용동향','각 60','발표문에 명시된 주요 수치 추출'],
    ['산업활동 / 주택가격 / 국제수지','각 60','전국 및 총계 발표 대상'],
    ['월간 수출입 잠정 및 확정','118','부분 월 및 기업규모별 보고서 제외'],
    ['합계','522','PDF 첨부 확보 443개, 나머지는 공식 HTML'],
],[2.8,.8,2.9],10.5)
p('후보 530개 중 지역별 국제수지 5개, 기업규모별 무역 2개, 주택 참고자료 1개를 제외하고 원본은 보존했다. 원문 522개에서 527회차와 수치 1,331건을 추출했다. 최근 1년 적재분은 문서 103개, 104회차, 수치 248건이다.',size=11)
p('이 원문 아카이브의 최근 1년 문서 중 71개는 원문 시각과 게시일을 함께 확인했다. 이 집계는 후속 발표 시각 테이블의 36개 기록과 범위 및 기준이 다르다. 보완된 시각 분석에는 다음 절의 시각 테이블을 사용한다. PDF에서 읽을 수 없는 숫자는 같은 공식 HTML로 보완하고 해시를 남겼다.',size=11)
sub('현재 ECOS와 원 발표값의 대조 결과')
table(['상태','건수','해석'],[
    ['정확히 일치 / 허용 반올림 내 일치','305 / 256','같은 비교 기준으로 확인'],
    ['현재 스냅샷과 차이','677','개정, 지수 반올림 등 원인을 구분해야 함'],
    ['단위 또는 기준연도 불일치','24','동일 단위 수치로 직접 비교하지 않음'],
    ['현재 기간 / 비교 기준기간 미확보','38 / 31','비교할 수 없는 상태로 보존'],
],[2.9,.8,2.8],10)
note('근거: S3, S4, S6. 1,331건 전부가 현재 ECOS와 일치했다는 뜻은 아니다. 차이를 임의 오류 또는 확정된 개정 효과로 해석하지 않는다.')

page('3. 중요지표 발표 시각과 사용 기준')
p('기준금리 결정, CPI, GDP 속보, 월간 수출입 최초 발표를 우선 정리했다. 표의 시각은 모두 한국 표준시(KST)다. 원문에 명시된 시각과 연합뉴스 최초 송고 시각을 구분해 저장한다.',size=11)
table(['대상','확보','시각 / 정밀도','확인 근거와 사용 범위'],[
    ['기준금리 결정','40 / 40','회차별 상이\n초 단위','연합뉴스 1보 최초 송고. 동결 25회, 인상 11회, 인하 4회를 공식 결정문과 대조'],
    ['CPI','60 / 60','08:00\n분 단위','국가데이터처 등 원 발표자료의 보도시점'],
    ['GDP 속보','20 / 20','08:00\n분 단위','한국은행 속보 발표자료의 보도 및 엠바고 시각'],
    ['월간 수출입\n최초 발표','59 / 60','09:00\n분 단위','관세청 등 공식 원문. 2026년 7월 최초 발표 자료 미확보'],
    ['별도 수출입\n상세 보고서','1','2026-08-01\n11:00','2026년 7월 후속 상세 자료. 최초 발표 시각을 대신하지 않음'],
],[1.2,.7,1.2,3.4],10.5)
note('근거: S11, S12. 확인한 회차의 실제 시각이며 향후 발표 일정의 고정 시각을 뜻하지 않는다. 총 180개 중 공식 원문 시각 140개, 연합뉴스 송고 대용시각 40개다.')
sub('기준금리는 연합뉴스 1보 최초 송고를 적용')
p('연합뉴스 원문의 최초 송고(article:published_time)를 채택하고 수정 시각은 별도 보존했다. 기사 ID의 날짜, 송고일, 화면 표시 시각, 결정 금리와 방향을 공식 결정문과 대조했다. 전망, 종합, 2보 및 기자간담회 기사는 제외했다. 현재 40회는 모두 유효한 1보다.',size=11)
example=p('확인 예: ',size=11)
for index,row in enumerate([yonhap['rows'][0],yonhap['rows'][-1]]):
    if index:example.add_run(' / ').font.size=Pt(11)
    link(example,row['date']+' '+row['release_at_kst'][11:19],row['source_url'])
p('금리 시각은 yonhap_first_bulletin_proxy로 표시한다. 언론사의 최초 송고 시각을 과거 발표 시점의 대용값으로 정한 것이며, 한국은행의 실제 배포 시각이나 시장 전체의 절대 최초 인지 시점을 증명하지 않는다. 공식 RSS pubDate는 참고 메타데이터로만 보존했다.',size=11)
note('게시일과 공식 발표일이 수출입 25개 및 CPI 1개에서 달라 board_date와 release_at_kst/utc를 분리했다. 기존 source_documents 시각과 event_facts.available_at은 덮어쓰지 않았으므로 분석에는 후속 시각 테이블을 사용한다.')

page('4. 자동 테스트와 발표 시각 검증')
p('오프라인 자동 테스트는 총 71개로 모두 통과했다. 기존 수집 및 발표값 테스트 47개에 공식 시각 16개, 연합뉴스 시각 8개를 추가했다. 모의 응답을 쓰는 오류 및 개정 테스트와 실제 API 재호출 결과를 구분했다.',size=11)
table(['테스트 파일 / 수','주요 확인 항목'],[
    ['test_ecos.py / 15개','페이지 처리와 건수 검증, 부분 응답 거부, 429 Retry-After, 오류 및 키 노출 방지, 로컬 설정 검사. 금리 날짜 중복, 항목, 비정상 숫자, 말단 누락과 반복 발행 회귀 검사.'],
    ['test_indicators.py / 13개','5년 및 1년 경계, 윤일, 39개 정의와 확보 메타데이터 대조, 단위 및 차원, 누락과 중복, 숫자 정밀도, 적자와 성장률 0, GNI 말단 NULL. 수정 후 원복 이력, 값 정규화와 중단 복구 검사.'],
    ['test_release_vintages.py / 19개','속보와 잠정 및 확정, 연도별 회차, 범위 밖 보고서 제외, GDP와 GDI, 수치 부호와 단위 변환, 15세 이상과 OECD 고용률, 매매와 전세, CPI 지수와 증감률, 수정 열과 공개시각 검사.'],
    ['test_release_times.py / 16개','원문 보도시점과 배포시각, 게시일 차이, 과거 문서 표기, HWP 셀 경계, 모순된 시각, RSS 시각 오용 및 후속 보고서의 최초 발표 오용 방지.'],
    ['test_yonhap_rate_times.py / 8개','최초 송고와 수정 구분, 날짜 및 금리와 방향 일치, 시차와 언론사 검사, 전망 및 종합과 2보 제외, 부제의 결정 금리, 화면 시각과 메타데이터 일치.'],
],[1.9,4.6],10)
sub('발표 시각 원본과 저장 결과 대조')
p('공식 원본 및 추출 메타데이터 증거 파일 263개의 SHA-256, 전체 기록 해시, UTC와 KST 환산, 통계 대상 기간을 대조했다. 기준금리 40회는 연합뉴스 원문 메타데이터와 공식 결정문을 함께 확인했다. 뉴스 본문과 이미지는 저장하지 않았다.',size=11)
p('Supabase에서는 잘못된 입력 8종을 실제로 거부했다. 5년 서비스 창, 범위 밖 날짜, RSS를 원 발표 시각으로 사용한 입력, 송고 시각 변조, 다른 언론사, 다른 지표 유형, 공식 시각으로 위장한 뉴스, 시장 최초 인지 시점으로 단정한 입력을 검사했다.',size=11)
note('근거: S8, S11~S13. 메타데이터 증거 파일의 해시와 원문 HTML 응답의 해시는 구분한다. 원문 HTML 본문을 보관하지 않으므로 로컬 재검증은 추출 메타데이터와 공식 결정문으로 수행한다.')

page('5. 실제 호출과 DB 적재 검증')
p('수집 및 시각 보완 때 수행한 실제 재호출과 DB 검증 결과다. 같은 자료를 반복 처리해도 신규 자료나 수정 버전이 생기지 않는지 확인했다.',size=11)
table(['검증','실제 결과'],[
    ['ECOS 같은 범위 실제 재호출','3,594건 모두 중복, 신규 0, 수정 0'],
    ['ECOS Supabase 재발행','693건 모두 중복, 신규 버전 0'],
    ['공식 원문 전체 캐시 재처리','522개 모두 중복, 신규 0, 오류 0, 네트워크 요청 0'],
    ['최신 GDP 원문 실제 재요청','HTTP 2회, 중복 문서 1개, 신규 0'],
    ['동일 서비스 실행 재적용','already_applied=true로 재사용'],
    ['동일 발표 자료의 별도 서비스 실행','신규 문서 0, 회차 0, 수치 0'],
    ['DB 저장 계약과 범위 제한','1년 창 위반 및 범위 밖 문서 거부, 범위 밖 적재 0'],
    ['발표 시각 전체 로컬 재처리','180개 모두 중복, 신규 0, 변경 0'],
    ['연합뉴스 메타데이터 캐시 재처리','40회 모두 확인, 네트워크 요청 0, 오류 0'],
    ['시각 자료의 별도 서비스 실행','36개 모두 중복, 신규 0, 수정 0'],
    ['발표 시각 서비스 범위','36개 중 금리 8개, 범위 밖 0, RSS 원 발표시각 오용 0'],
    ['기존 데이터 보존','사건 131개, 공식 사실 127개 보존, 사실 해시 일치'],
],[2.35,4.15],10)
note('근거: S1, S2, S5~S8, S10, S11, S13. 임시 DB 검증 자료는 롤백했다. 합성 개정 테스트의 성공을 실제 API 개정 관측으로 집계하지 않는다.')
sub('발표 시각의 저장 및 기존 자료 보존')
p('DuckDB에는 시각 180개와 이전 버전, Supabase에는 최근 1년 36개를 보관했다. 최초 발표 반응창용은 로컬 179개, 서비스 35개이며 후속 상세 보고서 1개를 제외한다. 규칙 v2 적용으로 서비스 36개의 규칙과 근거를 갱신했고 금리 8개의 시각을 채웠다.',size=11)
p('RLS 활성화와 일반 클라이언트 접근 차단을 확인했다. 기존 ECOS 관측값 693개, 원문 발표값 248개 및 사건 사실 127개는 유지됐고 사건 사실 해시도 일치했다.',size=11)

page('6. 운영 기준, 한계와 인수인계')
sub('저장 및 보안')
p('원시 API 응답과 공식 HTML 및 PDF, 관측시각, 내용 해시, 값 버전, 실행별 관측 이력과 Parquet을 로컬에 보존한다. 연합뉴스는 기사 본문 및 이미지 없이 송고 메타데이터만 보관한다. Supabase에는 최근 1년 서비스 자료를 발행하며, 관측값, 발표 당시 수치와 발표 시각을 각각 구분해 보관한다.',size=11)
p('신규 Supabase 테이블은 RLS를 활성화하고 일반 클라이언트 접근을 차단했다. 키와 인증 URL을 오류 로그에 노출하지 않도록 처리했으며, 앞선 관측값 및 원문 수집 결과 311개 파일의 키 검사에서는 발견 0건이었다. 기존 공식 사실 해시 3b9ad46fae05e681cb6c71783eb5db3f도 발표 시각 보완 후 유지됐다.',size=11)
sub('남은 한계 및 별도 후속 작업')
p('2024년 국민계정 기준년 개편 자료는 분기 수치를 ECOS로 안내하므로 해당 원문만으로 2022년 확정 및 2023년 잠정의 당시 분기값을 복원하지 못했다. 두 회차의 값은 미추출로 남겼다. 모든 원문은 현재 공개 사본이며, 과거 덮어쓰기 전 최초 판본을 보장하지 않는다.',size=11)
p('1,331건은 주요 수치의 추출 결과다. 모든 보고서 표의 모든 셀 또는 39개 계열 전체의 최초 발표값 이력을 완성했다는 뜻은 아니다. 대상은 선택한 전국 및 총계 계열이며, 원유와 에너지 재고는 포함하지 않는다. 고용률은 15세 이상, 주택지수는 2026.06=100 기준을 사용한다.',size=11)
p('2026년 7월 수출입 최초 발표는 미확보다. PPI와 고용 등 나머지 지표의 5년 시각 보완, 발표 전 컨센서스, 주가 반응 분석, 중요도 별점 및 정기 자동 갱신은 후속 작업이다. 과거 분석에서 ECOS 기간을 발표시각으로 바꾸거나 현재 개정값을 당시 최초 발표값으로 사용하지 않는다.',size=11)
sub('뉴스 분류기 확장 필요')
p('현재 뉴스 분류와 DB 연결 검증은 기준금리 중심이다. 나머지 수집 지표로 확장해야 한다. 이번 통계 적재 완료는 해당 지표의 뉴스 분류 및 사건 연결 완료를 뜻하지 않는다.',size=11)
p('확장 대상은 CPI와 PPI, 고용, GDP 및 GNI, 소비, 생산 및 수출입과 경상수지, 주택가격, 제조업 재고다. 지표별 기사 분류와 발표기간 및 속보 또는 잠정 또는 확정 추출, 단위와 증감률 대조, 전망과 실제 발표 구분, 공식 회차 연결, 반복 보도 중복 처리와 검토 큐를 구현하고 회귀 테스트를 추가해야 한다.',size=11)
page('7. 코드와 검증 근거 찾기')
p('아래 경로는 프로젝트 루트 기준이다. 코드와 원본을 검토할 팀원은 해당 파일을 함께 확인하면 된다. 수집기는 서비스 SQL을 생성하고, 연결된 Supabase 도구로 적용 후 영수증을 보관한다. 최초 스키마를 재적용하지 않으며 DuckDB 명령은 순차 실행한다.',size=11)
table(['기능 / 근거','프로젝트 내 위치'],[
    ['수집 및 정의','air-ecos/collect_indicators.py, ecos_client.py, series-registry.json'],
    ['원문 수집 및 추출','air-ecos/collect_official_releases.py, official_release_archive.py, parse_release_vintages.py'],
    ['발표 시각 수집 및 검증','air-ecos/priority_release_times.py, yonhap_rate_times.py, verify_release_times.py, verify_yonhap_service.sql'],
    ['뉴스 분류 확장 대상 코드','air-news/air_news_collect.py, air-news/service_batch.sql'],
    ['DB 및 운영 안내','air-ecos/README.md, economic_storage.sql, harden_service.sql, official_release_storage.sql'],
    ['S1 / S2 / S9','air-ecos/data/collection-verification.json; air-ecos/data/runs/<run_id>/manifest.json; air-ecos/series-registry.json'],
    ['S3 / S4 / S6','air-ecos/data/official-macro/ 아래 archive-verification.json, value-verification.json, service-verification.json'],
    ['S5 / S7 / S8 / S10','air-ecos/data/service-verification.json; air-ecos/data/official-macro/supabase-*.json; air-ecos/test_*.py; air-ecos/data/official-macro/run-*.json'],
    ['S11 / S12 / S13','air-ecos/data/release-times/ 아래 verification.json; yonhap/rate-times.json; yonhap-service-verification.json 및 yonhap-supabase-*.json'],
],[1.55,4.95],9.5)
note('S7은 원문 서비스 영수증, S8은 본문에 정리한 test_*.py 5개 파일이다. S11~S13은 시각 보완 후 최신 근거다. 시각별 상세 결과는 같은 폴더의 priority-release-times.json 및 Parquet에 있다.')
sub('핵심 실행 ID')
for label,rid in [
    ('ECOS 전체 성공','5e02b2db-6a6c-4717-9dbd-bc754138dfff'),
    ('ECOS 실제 재호출','11728c65-7d65-42fe-8d05-0fcbdb881675'),
    ('원문 서비스 적재','9b6ce102-eedf-46b3-8566-c86601a2f97f'),
    ('동일 원문 별도 서비스 실행','22cca30d-7aa4-4e55-9520-897d4e470122'),
    ('원문 전체 캐시 재처리','1f85ca37-6c17-45bb-ad2c-dac64b71f595'),
    ('GDP 실제 재요청','76810efd-42c4-4cf9-9082-d16a3678a513'),
    ('발표 시각 v2 서비스 반영','c2d9e359-0fc5-437d-94e1-0d7d873f724e'),
    ('동일 시각 자료 별도 실행','5ec195d4-3a02-47ce-83bd-c2db3953ac84'),
]:
    item=p(label+': '+rid,size=9.5)
    item.paragraph_format.space_after=Pt(2)
    item.paragraph_format.line_spacing=Pt(12)

for part,chunk in enumerate([registry[:20],registry[20:]],1):
    page('부록. 계열별 API 정의와 실제 건수 ('+str(part)+'/2)')
    p('통계표 및 항목 코드의 순서는 ECOS API 차원 순서다. 단위와 계절조정 여부를 유지해 조회한다. 전체 정의의 기준 파일은 air-ecos/series-registry.json이다.',size=10.5)
    table(['계열 ID','통계표','항목 코드','단위','건수'],[
        [d['series_id'],d['table_code'],' / '.join(d['items']),d['unit'],series[d['series_id']]['rows']] for d in chunk
    ],[3.2,.85,1.0,.9,.55],9)
    if part==1:
        note('첫 20개 계열. BOK_BASE_RATE는 일별, 고용 및 물가 계열은 월별, GDP와 GNI 계열은 분기별이다.')
    else:
        note('나머지 19개 계열. 수집 건수의 합계는 3,594건이다. 주택지수의 기준월을 다른 기준 계열과 이어 붙이지 않는다.')

OUT.mkdir(exist_ok=True)
path=OUT/'AIR-ECOS-수집-검증-결과-2026-12-06.docx'
doc.save(path)
print(json.dumps({'output':str(path),'series':39,'observations':3594,'tests':71,'release_time_records':180,'yonhap_rate_decisions':40},ensure_ascii=False))
