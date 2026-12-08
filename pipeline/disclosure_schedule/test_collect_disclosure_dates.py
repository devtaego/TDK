"""공시 본문 속 예정일 추출 테스트. 표본 본문은 2026-12-08 KIND 에서 받은 실제 본문이다
(analysis-data/evidence/disclosure/dates_samples 와 같다). 네트워크는 쓰지 않는다."""
import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import collect_disclosure_dates as c  # noqa: E402

FX = HERE / "fixtures"


def load(acptno: str) -> str:
    return c.decode((FX / f"{acptno}.htm").read_bytes())


def dates(acptno: str, doc_type: str) -> dict:
    return c.extract_dates(load(acptno), doc_type)


# ---------- 유상증자 ----------
@pytest.mark.parametrize("acptno, pay, listing", [
    ("20261023000357", "2027-01-29", "2027-02-16"),   # 주주배정후 실권주 일반공모 ('16. 신주의 상장예정일')
    ("20261204000265", "2027-02-05", "2027-02-26"),   # 유상증자결정
    ("20261204000771", "2027-03-02", "2027-04-16"),   # 제3자배정 ('12. 신주의 상장 예정일', 띄어쓰기)
])
def test_rights_issue(acptno, pay, listing):
    got = dates(acptno, "RIGHTS_ISSUE")
    assert got["payment_date"]["date"] == pay
    assert got["listing_date"]["date"] == listing
    # 신주권교부예정일 '-' (전자등록) → 라벨은 찾았고 날짜는 없다
    assert got["share_delivery_date"] == {"date": None, "value_text": "-"}
    assert c.status_of("RIGHTS_ISSUE", got) == ("ok", None)


def test_rights_issue_correction_uses_revised_body_not_correction_table():
    # 정정사항 표: '9. 납입일' 정정전 2026-12-21 → 정정후 2026-12-18. 같은 라벨이 본문에도 있다.
    got = dates("20261204000749", "RIGHTS_ISSUE")
    assert got["payment_date"]["date"] == "2026-12-18"
    assert not got["payment_date"].get("from_correction_table")
    assert got["listing_date"]["date"] == "2027-01-27"


# ---------- 기업설명회 ----------
def test_ir_event_with_start_end():
    got = dates("20261204000485", "IR")      # '1. 일시' → 행사일 시작·종료, 시각 시작·종료
    assert got["event_date"]["date"] == "2026-12-08"
    assert got["event_date"]["end_date"] == "2026-12-08"
    assert (got["event_date"]["time"], got["event_date"]["end_time"]) == ("13:00", "14:00")
    assert got["posted_date"]["date"] == "2026-12-08"


def test_ir_notice_form():
    got = dates("20261204000621", "IR")      # '1. 일시 및 장소' → 일시, 시각 '--:--'
    assert got["event_date"]["date"] == "2026-12-07"
    assert got["event_date"]["time"] is None
    assert got["posted_date"]["date"] == "2026-12-04"


def test_ir_correction():
    got = dates("20261201000252", "IR")      # 정정사항 표는 '개최확정일' 만 고쳤다
    assert got["event_date"]["date"] == "2026-12-04"
    assert got["posted_date"]["date"] == "2026-12-03"


# ---------- 주주총회 ----------
def test_meeting_numbered_form():
    got = dates("20261203000492", "SHAREHOLDER_MEETING")   # '1. 구분' 임시주주총회, '2. 일시' 날짜·'14 : 00'
    assert got["meeting_date"]["date"] == "2027-01-12"
    assert got["meeting_date"]["time"] == "14:00"
    assert got["meeting_kind"]["value_text"] == "임시주주총회"


def test_meeting_korean_time():
    got = dates("20261203000767", "SHAREHOLDER_MEETING")   # '1. 일시' → 날짜 / 시간 '오전 10시'
    assert got["meeting_date"]["date"] == "2027-01-15"
    assert got["meeting_date"]["time"] == "10:00"


@pytest.mark.parametrize("acptno, before, after", [
    ("20261204000574", "2026-12-21", "2026-12-29"),   # 정정항목 '1. 일자(날짜)'
    ("20261204000776", "2027-01-15", "2027-01-29"),   # 정정항목 '1. 일시' (본문과 같은 라벨)
])
def test_meeting_correction_takes_revised_date(acptno, before, after):
    got = dates(acptno, "SHAREHOLDER_MEETING")
    assert got["meeting_date"]["date"] == after != before


def test_correction_table_fallback_when_body_lacks_label():
    cells = [(1, "정정일자"), (1, "2026-12-04"), (2, "정정항목"), (2, "정정전"), (2, "정정후"),
             (2, "1. 일시"), (2, "날짜: 2027-01-15 시간: 09:00"), (2, "날짜: 2027-01-29 시간: 10:00")]
    got = c.extract_from_cells(cells, "SHAREHOLDER_MEETING")
    assert got["meeting_date"]["date"] == "2027-01-29"
    assert got["meeting_date"]["time"] == "10:00"
    assert got["meeting_date"]["from_correction_table"] is True


def test_missing_label_is_unresolved_not_guessed():
    cells = [(1, "1. 신주의 종류와 수"), (1, "보통주식 (주)"), (1, "1,000"), (1, "15. 이사회결의일"), (1, "2026년 12월 04일")]
    got = c.extract_from_cells(cells, "RIGHTS_ISSUE")
    assert got == {}
    assert c.status_of("RIGHTS_ISSUE", got)[0] == "unresolved"


def test_meeting_without_date_is_no_date():
    # 2025-03-31 실측: 법원 결정으로 정기주총 소집 정지. 본문 '1. 일시' 날짜 '-', 시간 '미정'
    cells = [(1, "정정항목"), (1, "정정전"), (1, "정정후"), (1, "소집일정"), (1, "소집일시 2025년3월31일"),
             (1, "주총소집의유예"), (2, "1. 일시"), (2, "날짜"), (2, "-"), (2, "시간"), (2, "미정"), (2, "2. 장소"), (2, "본사")]
    got = c.extract_from_cells(cells, "SHAREHOLDER_MEETING")
    assert got["meeting_date"]["date"] is None
    assert c.status_of("SHAREHOLDER_MEETING", got)[0] == "no_date"


# ---------- 작은 함수 ----------
def test_dates_and_times():
    assert c.to_date("2027년 2월 26일") == "2027-02-26"
    assert c.to_date("2026.12.08") == "2026-12-08"
    assert c.to_date("2026-02-30") is None
    assert c.to_times("14 : 00") == ["14:00"]
    assert c.to_times("오후 2시 30분") == ["14:30"]
    assert c.to_times("--:--") == []


def test_doc_type_of():
    assert c.doc_type_of("유상증자결정(제3자배정)") == "RIGHTS_ISSUE"
    assert c.doc_type_of("유상증자결정(자회사의 주요경영사항)") is None
    assert c.doc_type_of("유상증자결정-철회") is None
    assert c.doc_type_of("기업설명회(IR) 개최(안내공시)") == "IR"
    assert c.doc_type_of("기업설명회(IR) 개최 결과") is None
    assert c.doc_type_of("주주총회소집 결의") == "SHAREHOLDER_MEETING"
    assert c.doc_type_of("임시주주총회결과") is None
    assert c.doc_type_of("무상증자결정") is None


VIEWER = """<select id="mainDoc" name="mainDoc" title="본문">
<option value="">본문</option>
<option value='20260608001959|N'>유상증자결정 (2026.06.08)</option>
<option value='20261204001801|N'selected="selected">[정정]유상증자결정 (2026.12.04)</option>
<option value='20261207001297|Y'>[정정]유상증자결정 (2026.12.07)</option>
</select>"""


def test_viewer_uses_selected_option_not_first():
    got = c.parse_viewer(VIEWER)
    assert got == {"doc_no": "20261204001801", "chain_first_doc_no": "20260608001959",
                   "chain_latest_doc_no": "20261207001297", "chain_len": 3}


def test_viewer_single_option_without_selected():
    got = c.parse_viewer("<select id='mainDoc'><option value='20261204001077|Y'>x</option></select>")
    assert got["doc_no"] == got["chain_first_doc_no"] == got["chain_latest_doc_no"] == "20261204001077"


def test_list_row_marks_correction_and_market():
    tr = ("<tr><td class=\"first txc\">1</td><td class=\"txc\">2026-12-04 18:16</td><td>"
          "<img src='/images/common/icn_t_ko.gif' class='vmiddle legend' alt='코스닥'> "
          "<a id=\"companysum\" href=\"#companysum\" onclick=\"companysummary_open('02704'); return false;\" "
          "title='서울전자통신'> 서울전자통신</a></td><td><a href=\"#viewer\" "
          "onclick=\"openDisclsViewer('20261204000749','')\" title='유상증자결정(제3자배정)'>"
          "<font color='#FF8040'>[정정]</font>유상증자결정(제3자배정)</a></td></tr>")
    (row,) = c.parse_list_rows(tr)
    assert row == {"acptno": "20261204000749", "filed_at": "2026-12-04 18:16", "kind_code": "02704",
                   "name": "서울전자통신", "title": "유상증자결정(제3자배정)", "is_correction": True,
                   "market": "코스닥"}


# ---------- 저장 · 버전 · 내보내기 ----------
def test_store_resume_and_export(tmp_path):
    pytest.importorskip("duckdb")
    pytest.importorskip("pyarrow")
    con = c.connect(tmp_path / "d.duckdb")
    rows = [
        {"acptno": "20261126000001", "filed_at": "2026-11-26 10:00", "kind_code": "11111", "name": "가",
         "title": "주주총회소집결의", "is_correction": False},
        {"acptno": "20261204000776", "filed_at": "2026-12-04 17:00", "kind_code": "11111", "name": "가",
         "title": "주주총회소집 결의", "is_correction": True},
        {"acptno": "20261204000485", "filed_at": "2026-12-04 15:00", "kind_code": "22222", "name": "나",
         "title": "기업설명회(IR) 개최", "is_correction": False},
        {"acptno": "20261204000999", "filed_at": "2026-12-04 16:00", "kind_code": "33333", "name": "다",
         "title": "임시주주총회결과", "is_correction": False},
    ]
    assert c.add_targets(con, rows, "test") == 3            # 결과 공시는 대상이 아니다
    assert c.add_targets(con, rows, "test") == 0            # 두 번 넣어도 그대로
    todo = c.pending(con, None, None, None, 3, None)
    assert [a for a, _ in todo] == ["20261204000776", "20261204000485", "20261126000001"]   # 최신부터

    def save(acptno, doc_type, fixture, meta):
        cells = c.table_cells(load(fixture))
        found = c.extract_from_cells(cells, doc_type)
        return c.save_result(con, acptno, doc_type, meta, cells, found, None)

    chain = {"chain_first_doc_no": "20261125000100", "chain_latest_doc_no": "20261204001798", "chain_len": 2}
    assert save("20261204000776", "SHAREHOLDER_MEETING", "20261204000776",
                {"doc_no": "20261204001798", **chain}) == "ok"
    assert save("20261126000001", "SHAREHOLDER_MEETING", "20261203000767",
                {"doc_no": "20261125000100", **chain}) == "ok"
    assert c.save_result(con, "20261204000485", "IR", {}, None, None, "ConnectionError: x") == "error"
    assert [a for a, _ in c.pending(con, None, None, None, 3, None)] == ["20261204000485"]   # 실패만 다시
    assert c.pending(con, None, None, None, 1, None) == []                                   # 시도 상한

    rep = c.export(con, tmp_path, None)
    import pandas as pd
    df = pd.read_parquet(tmp_path / "parquet" / "disclosure" / "disclosure_dates.parquet")
    cur = df[(df.field == "meeting_date") & df.is_current]
    assert list(cur.acptno) == ["20261204000776"]            # 같은 사슬에서 최신 버전만 current
    assert str(cur.date.iloc[0])[:10] == "2027-01-29"
    assert rep["chains"] == 1 and rep["newer_version_missing"] == 0
    review = (tmp_path / "evidence" / "disclosure" / "disclosure_dates_review.csv").read_text(encoding="utf-8-sig")
    assert "20261204000485" in review
    check = json.loads((tmp_path / "evidence" / "disclosure" / "disclosure_dates_check.json").read_text(encoding="utf-8"))
    assert check["rule_version"] == c.RULE_VERSION

    # 저장한 표 칸으로 다시 뽑기 (네트워크 없음)
    assert c.reextract(con) == 2
    con.close()
