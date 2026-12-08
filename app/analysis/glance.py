"""오늘의 시장 한눈에: 키움 시장 데이터(전업종지수·테마·외국인/기관 매매 상위)를 귀로 듣는 한두 문장으로.

사실만 말한다 (어느 종목을 사라·팔라, 앞으로 오른다 같은 말 없음). 금액은 단위가 확실하지 않아 말하지 않고 종목 이름만.
"""
import re

_ETF = re.compile(r"KODEX|TIGER|KBSTAR|RISE|ACE|SOL|HANARO|KOSEF|ARIRANG|PLUS|ETN|레버리지|인버스|선물")


def _num(v) -> float:
    s = str(v or "").replace(",", "").strip()
    try:
        return float(s)
    except ValueError:
        return 0.0


def _final(w: str) -> bool:
    c = ord(w[-1]) if w else 0
    if 0xAC00 <= c <= 0xD7A3:
        return (c - 0xAC00) % 28 != 0
    return w[-1:].isdigit() and w[-1] in "013678"


def _j(w: str, pair: str) -> str:
    return w + (pair[0] if _final(w) else pair[1])


def spoken_name(n: str) -> str:
    """삼성전자우 → 삼성전자 우선주, 테마의 '_' → '·'."""
    n = (n or "").strip().replace("_", "·")
    if re.search(r"[가-힣]우(B)?$", n) and not n.endswith("대우"):
        n = re.sub(r"우(B)?$", " 우선주", n)
    return n


def breadth(rows: list[dict], name: str) -> dict | None:
    """ka20003 all_inds_idex의 첫 줄(종합지수) → 지수·등락률·오른/떨어진 종목 수."""
    if not rows:
        return None
    r = rows[0]
    return {"name": name, "value": abs(_num(r.get("cur_prc"))), "rate": _num(r.get("flu_rt")),
            "up": int(_num(r.get("rising"))), "flat": int(_num(r.get("stdns"))), "down": int(_num(r.get("fall")))}


def top_themes(rows: list[dict], n: int = 2, min_stocks: int = 5) -> list[dict]:
    """ka90001 thema_grp → 종목 5개 이상 테마 중 오늘 많이 오른 것 (오른 것만)."""
    out = []
    for r in rows or []:
        if int(_num(r.get("stk_num"))) < min_stocks or _num(r.get("flu_rt")) <= 0:
            continue
        out.append({"name": spoken_name(r.get("thema_nm", "")), "rate": _num(r.get("flu_rt")),
                    "stocks": [s.strip() for s in str(r.get("main_stk") or "").split(",") if s.strip()][:2]})
    out.sort(key=lambda x: -x["rate"])
    return out[:n]


def flow_top(rows: list[dict]) -> dict:
    """ka90009 frgnr_orgn_trde_upper → 외국인·기관 순매수/순매도 1위 종목 (ETF·ETN 제외)."""
    cols = {"frgn_buy": "for_netprps_stk_nm", "frgn_sell": "for_netslmt_stk_nm",
            "orgn_buy": "orgn_netprps_stk_nm", "orgn_sell": "orgn_netslmt_stk_nm"}
    out: dict[str, str] = {}
    for k, col in cols.items():
        for r in rows or []:
            nm = (r.get(col) or "").strip()
            if nm and not _ETF.search(nm):
                out[k] = nm
                break
    return out


def glance_speech(g: dict, mode: str, mine: set[str] | None = None) -> str:
    """g: {kospi, kosdaq, themes, flow}. mine: 내 보유 종목 이름 (외국인 매매 상위에 있으면 '갖고 계신'을 붙임)."""
    mine = mine or set()
    k = g.get("kospi")
    parts: list[str] = []
    if k:
        if mode == "easy":
            if k["up"] and k["down"]:
                more = "오른 회사가 떨어진 회사보다 훨씬 많았어요" if k["up"] >= k["down"] * 2 else \
                       "떨어진 회사가 오른 회사보다 훨씬 많았어요" if k["down"] >= k["up"] * 2 else "오른 회사와 떨어진 회사가 비슷했어요"
                parts.append(f"오늘 코스피에서는 {more}.")
        else:
            verb = "올랐고" if k["rate"] > 0 else "떨어졌고" if k["rate"] < 0 else "보합이고"
            amt = f"{abs(k['rate']):.1f}% " if abs(k["rate"]) >= 0.05 else ""
            parts.append(f"오늘 코스피는 {amt}{verb}, 오른 종목이 {k['up']}개, 떨어진 종목이 {k['down']}개예요.")
    th = g.get("themes") or []
    if th:
        t = th[0]
        if mode == "easy":
            parts.append(f"{t['name']} 관련 회사들이 많이 올랐어요.")
        else:
            parts.append(f"테마로는 {_j(t['name'], '이가')} {t['rate']:.1f}% 올라 가장 강했어요.")
    f = g.get("flow") or {}
    buy, sell = f.get("frgn_buy"), f.get("frgn_sell")
    if buy or sell:
        tag = lambda n: ("갖고 계신 " if n in mine else "") + spoken_name(n)
        if buy and sell:
            parts.append(f"외국인은 {_j(tag(buy), '을를')} 가장 많이 샀고, {_j(tag(sell), '을를')} 가장 많이 팔았어요.")
        elif buy:
            parts.append(f"외국인은 {_j(tag(buy), '을를')} 가장 많이 샀어요.")
        else:
            parts.append(f"외국인은 {_j(tag(sell), '을를')} 가장 많이 팔았어요.")
    return " ".join(parts)


def glance_line(g: dict) -> str:
    """홈 카드용 한 줄: '코스피 오른 708 · 내린 180 · 합성수지 +7.1%'."""
    k, th = g.get("kospi"), g.get("themes") or []
    bits = []
    if k:
        bits.append(f"오름 {k['up']} · 내림 {k['down']}")  # 홈 한 줄이 잘리지 않게 짧게
    if th:
        bits.append(f"{th[0]['name']} +{th[0]['rate']:.1f}%")
    return " · ".join(bits)
