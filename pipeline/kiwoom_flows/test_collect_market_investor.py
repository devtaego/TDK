"""ka10051 가공·검증 (네트워크 없이). 응답 모양은 키움 명세 예시를 따른다."""
from datetime import date

import pytest

pd = pytest.importorskip("pandas")

from pipeline.kiwoom_flows import collect_market_investor as c  # noqa: E402


def row(cd, cur, frgnr="+120", ind="-100", orgn="-30", etc="+10", native="+0"):
    r = {"inds_cd": cd, "inds_nm": "종합", "cur_prc": cur, "pre_smbol": "2", "pred_pre": "+9030", "flu_rt": "352",
         "trde_qty": "1164", "ind_netprps": ind, "frgnr_netprps": frgnr, "orgn_netprps": orgn,
         "etc_corp_netprps": etc, "native_trmt_frgnr_netprps": native}
    for k in c.INSTITUTION_PARTS:
        r[f"{k}_netprps"] = "+0"
    return r


def test_num_and_scale():
    assert c.num("+255") == 255 and c.num("-0") == 0 and c.num("") is None and c.num("1,164") == 1164
    r = c.to_rows("KOSPI", date(2026, 12, 4), [row("001_AL", "+524155")], "t")[0]
    assert r["inds_code"] == "001" and r["index_value"] == 5241.55 and r["change_pct"] == 3.52
    assert r["frgnr_net_eok"] == 120 and r["amt_unit"] == "억원"


def frame(days, frg=lambda i: f"+{100 + i}"):
    recs = []
    for i, d in enumerate(days):
        recs += c.to_rows("KOSPI", d, [row("001_AL", f"+{500000 + i}", frgnr=frg(i))], "t")
        recs += c.to_rows("KOSDAQ", d, [row("101_AL", f"+{90000 + i}", frgnr=frg(i))], "t")
    return pd.DataFrame(recs)


DAYS = [date(2026, 12, 1), date(2026, 12, 2), date(2026, 12, 3), date(2026, 12, 4)]
REF = {"001": {d: (500000 + i) / 100 for i, d in enumerate(DAYS)}, "101": {d: (90000 + i) / 100 for i, d in enumerate(DAYS)}}


def test_validate_passes_and_reports_identity():
    rep = c.validate(frame(DAYS), DAYS, REF)
    assert rep["errors"] == [] and rep["index_check"]["compared"] == 8
    assert rep["identity_main_sum_eok"]["KOSPI"]["max_abs"] == 20  # 첫날 외국인 +100 개인 -100 기관 -30 기타법인 +10
    assert "외국인" in rep["distribution_eok"]["KOSPI"]


def test_validate_catches_wrong_day_and_ignored_base_dt():
    shifted = {k: {d: v + 1 for d, v in m.items()} for k, m in REF.items()}
    assert any("지수 일봉과 다른 날" in e for e in c.validate(frame(DAYS), DAYS, shifted)["errors"])
    same = c.validate(frame(DAYS, frg=lambda i: "+100"), DAYS, REF)
    assert any("통째로 같은 날" in e for e in same["errors"])
    missing = c.validate(frame(DAYS[:3]), DAYS, REF)
    assert any("종합 행 없음" in e for e in missing["errors"])


def test_one_year_start():
    assert c.one_year_start(date(2026, 12, 7)) == date(2025, 12, 8)
