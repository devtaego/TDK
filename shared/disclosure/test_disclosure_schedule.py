import unittest
from collect_disclosure_schedule import (DATE_RE, ExtractionFailed, decode,
                                         extract_schedule, resolve_body_url,
                                         resolve_doc_no, table_cells)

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
