import unittest
import datetime as dt

from collect_disclosure_schedule import (DATE_RE, PAGE_SIZE, ExtractionFailed, decode,
                                         extract_schedule, list_preannouncements,
                                         parse_list_rows, resolve_body_url,
                                         resolve_doc_no, table_cells)

# 2026-11-09 KIND 상세검색(유형 0205) 실제 응답의 한 행
LIST_ROW = """<tr >
    <td class="first txc">22</td>
    <td class="txc">2026-11-09 16:07</td>
    <td><img src='/images/common/icn_t_yu.gif' class='vmiddle legend' alt='유가증권'> <a id="companysum" href="#companysum" onclick="companysummary_open('02472'); return false;" title='콜마홀딩스'> 콜마홀딩스</a> </td>
    <td><a href="#viewer" onclick="openDisclsViewer('20261109000551','')" title='결산실적공시 예고(안내공시)'>결산실적공시 예고(안내공시)</a></td>
    <td>콜마홀딩스</td>
    <td class="txc"><a href="#" title="공시차트" onclick="openDisclsChart('02472');return false;"><span>공시차트</span></a></td>
</tr>"""


def _row(acptno, title, time="2026-11-09 10:00"):
    return LIST_ROW.replace("20261109000551", acptno).replace("결산실적공시 예고(안내공시)", title).replace(
        "2026-11-09 16:07", time)


class TestPreannouncementList(unittest.TestCase):
    def test_목록_행을_읽는다(self):
        (r,) = parse_list_rows("<table>" + LIST_ROW + "</table>")
        self.assertEqual(r, {"acptno": "20261109000551", "time": "2026-11-09 16:07", "kind_code": "02472",
                             "name": "콜마홀딩스", "title": "결산실적공시 예고(안내공시)"})

    def test_유형_0205_를_공정공시_파라미터로_보낸다(self):
        sess = _Session(["<table>" + _row("20261109000001", "결산실적공시 예고") + "</table>"])
        list_preannouncements(sess, dt.date(2026, 11, 1), dt.date(2026, 11, 14), sleep=0)
        f = sess.forms[0]
        self.assertEqual((f["disclosureType03"], f["disclosureType01"], f["disclosureType04"]), ("0205", "", ""))
        self.assertEqual((f["fromDate"], f["toDate"]), ("2026-11-01", "2026-11-14"))

    def test_쪽을_넘기고_중복과_다른_제목은_뺀다(self):
        full = "".join(_row(f"2026110900{i:04d}", "결산실적공시 예고", f"2026-11-09 {i % 24:02d}:00")
                       for i in range(PAGE_SIZE - 1)) + _row("20261109009999", "영업실적 등에 대한 전망")
        last = _row("20261110000001", "결산실적공시 예고(안내공시)", "2026-11-10 09:00") + _row("2026110900" + "0000", "결산실적공시 예고")
        sess = _Session(["<table>" + full + "</table>", "<table>" + last + "</table>"])
        rows = list_preannouncements(sess, dt.date(2026, 11, 1), dt.date(2026, 11, 14), sleep=0)
        self.assertEqual(len(sess.forms), 2)                       # 첫 쪽이 꽉 차서 다음 쪽을 받는다
        self.assertEqual(len(rows), PAGE_SIZE)                     # 99 + 1, 다른 제목 1건과 중복 1건 제외
        self.assertEqual(rows[0]["acptno"], "20261110000001")      # 최신 순

    def test_결과가_없으면_빈_목록(self):
        self.assertEqual(list_preannouncements(_Session(["조회된 결과값이 없습니다"]),
                                               dt.date(2026, 11, 20), dt.date(2026, 12, 4), sleep=0), [])


class _Resp:
    def __init__(self, text): self.content = text.encode("utf-8")


class _Session:
    """쪽마다 정해 둔 응답을 돌려주고, 보낸 폼을 기록한다."""
    def __init__(self, pages): self.pages, self.forms = pages, []
    def post(self, url, data, timeout, headers):
        self.forms.append(data)
        return _Resp(self.pages[int(data["pageIndex"]) - 1] if int(data["pageIndex"]) <= len(self.pages) else "")


# 2026-11-09 콜마홀딩스 실제 응답을 줄인 것
VIEWER = """<select id="mainDoc"><option value="">본문선택</option>
<option value='20261103001236|Y'selected="selected">결산실적공시 예고(안내공시) (2026.11.09)</option></select>"""

CONTENTS = """<script type="text/javascript">
    parent.setPath('','https://kind.krx.co.kr/external/2026/11/09/000551/20261103001236/99833.htm','/external/2026/11/09/000551/20261103001236/99833','01','30');
</script>"""

BODY = """<html><head><style>.xforms td { padding:0 }</style></head><body>
<table>
<tr><td>1. 회사명</td><td>콜마홀딩스 주식회사 (KOLMAR HOLDINGS CO.,LTD.)</td></tr>
<tr><td>2. 결산대상기간</td><td>시작일</td><td>2026-01-01</td><td>종료일</td><td>2026-09-30</td></tr>
<tr><td>3. 결산실적 공시예정일</td><td>2026-11-13</td></tr>
<tr><td>4. 기타 투자판단과 관련한 중요사항</td><td>- 상기 결산실적 공시예정일에...</td></tr>
</table></body></html>"""


class TestChain(unittest.TestCase):
    def test_docNo_는_acptno_와_다른_번호다(self):
        self.assertEqual(resolve_doc_no(VIEWER), "20261103001236")

    def test_docNo_가_없으면_멈춘다(self):
        with self.assertRaises(ExtractionFailed):
            resolve_doc_no("<select id='mainDoc'></select>")

    def test_본문_URL_을_setPath_에서_뽑는다(self):
        self.assertEqual(
            resolve_body_url(CONTENTS),
            "https://kind.krx.co.kr/external/2026/11/09/000551/20261103001236/99833.htm")

    def test_setPath_가_없으면_안내하며_멈춘다(self):
        with self.assertRaises(ExtractionFailed) as e:
            resolve_body_url("<html>공시뷰어</html>")
        self.assertIn("acptNo", str(e.exception))


class TestExtract(unittest.TestCase):
    def test_라벨로_예정일을_뽑는다(self):
        got = extract_schedule(BODY)
        self.assertEqual(got["scheduled_date"], "2026-11-13")

    def test_결산대상기간도_뽑는다(self):
        got = extract_schedule(BODY)
        self.assertEqual(got["period_start"], "2026-01-01")
        self.assertEqual(got["period_end"], "2026-09-30")

    def test_회사명도_뽑는다(self):
        self.assertIn("콜마홀딩스", extract_schedule(BODY)["company"])

    def test_예정일을_결산종료일과_혼동하지_않는다(self):
        """날짜가 셋 있다. 위치가 아니라 라벨로 골라야 한다."""
        got = extract_schedule(BODY)
        self.assertNotEqual(got["scheduled_date"], got["period_end"])
        self.assertNotEqual(got["scheduled_date"], got["period_start"])

    def test_라벨이_없으면_추측하지_않고_멈춘다(self):
        no_label = BODY.replace("3. 결산실적 공시예정일", "3. 알 수 없는 항목")
        with self.assertRaises(ExtractionFailed) as e:
            extract_schedule(no_label)
        self.assertIn("공시예정일", str(e.exception))

    def test_표_순서가_바뀌어도_라벨로_찾는다(self):
        reordered = """<table>
        <tr><td>3. 결산실적 공시예정일</td><td>2027-02-10</td></tr>
        <tr><td>1. 회사명</td><td>테스트</td></tr>
        <tr><td>2. 결산대상기간</td><td>시작일</td><td>2026-10-01</td><td>종료일</td><td>2026-12-31</td></tr>
        </table>"""
        got = extract_schedule(reordered)
        self.assertEqual(got["scheduled_date"], "2027-02-10")
        self.assertEqual(got["period_end"], "2026-12-31")

    def test_CSS_는_본문에서_걷어낸다(self):
        self.assertNotIn("padding", " ".join(table_cells(BODY)))

    def test_점_표기_날짜도_읽는다(self):
        dotted = BODY.replace("2026-11-13", "2026.11.13")
        self.assertEqual(extract_schedule(dotted)["scheduled_date"], "2026-11-13")

    def test_한글_표기_날짜도_읽는다(self):
        ko = BODY.replace("2026-11-13", "2026년 11월 13일")
        self.assertEqual(extract_schedule(ko)["scheduled_date"], "2026-11-13")

    def test_한자리_월일을_0으로_채운다(self):
        single = BODY.replace("2026-11-13", "2027.1.5")
        self.assertEqual(extract_schedule(single)["scheduled_date"], "2027-01-05")


class TestDecode(unittest.TestCase):
    def test_euc_kr_본문을_읽는다(self):
        self.assertIn("공시예정일", decode("공시예정일".encode("euc-kr")))

    def test_utf8_도_읽는다(self):
        self.assertIn("공시예정일", decode("공시예정일".encode("utf-8")))


if __name__ == "__main__":
    unittest.main()
