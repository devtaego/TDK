"""공시 반응 측정 결과 중 앱이 바로 쓰는 값만 운영 DB(Supabase)에 올린다 — 마이그레이션 22.

  air.disclosure_reaction_cells   ← sector_shrunk.csv (1일). 잠정실적만 섹터별, 나머지는 섹터를 접는다
  air.disclosure_reaction_stocks  ← precedents.parquet 종목별 가장 최근 사건의 섹터·규모
  air.disclosure_reaction_recent  ← precedents.parquet (종목, 유형)마다 최근 3건 + 전체 건수

분석 결과 전체(사건 29,081건 × 27열, 2일 반응, 신뢰구간 등)는 로컬에만 둔다.

순서: analyze_disclosure_reaction.py → analyze_disclosure_sector.py (main_shrink) → build_disclosure_precedents.py
      → **load_disclosure_reaction.py**

- 배치 SQL 을 $AIR_REACTION_ROOT/disclosure-v2/storage/ 에 쓴다 (manifest.json 에 건수·SHA-256·내용 md5).
- 적재는 세 테이블을 한 트랜잭션에서 비우고 다시 넣는다 (지난 실행 값이 남지 않는다).
- --execute 를 주면 AIR_REACTION_DATABASE_URL 로 실행하고 서버 건수·내용 md5 를 로컬과 비교한다. 연결 문자열은 출력하지 않는다.

어느 PC 에서든 (Windows·macOS·Linux, 작업 스케줄러 암호화 설정 없이):
  1. 공유 폴더의 analysis-data/parquet/reaction/data 를 받는다 (disclosure-v2 폴더가 들어 있어야 한다)
  2. 이 폴더(또는 저장소 루트)의 .env 에 두 줄을 적는다. .env 는 커밋되지 않는다 (.gitignore)
       AIR_REACTION_ROOT=<받은 위치>/analysis-data/parquet/reaction/data
       AIR_REACTION_DATABASE_URL=postgresql://...   (Supabase → Connect → Session pooler 연결 문자열)
     환경변수로 넘겨도 된다. 환경변수가 .env 보다 먼저다
  3. pip install -r requirements.txt 후 아래를 실행한다

    python load_disclosure_reaction.py              # 배치만 만든다
    python load_disclosure_reaction.py --execute    # 만들고 적재 + 검증
    python load_disclosure_reaction.py --verify-only  # 적재 없이 서버 값만 다시 확인
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path

import pandas as pd

from reaction_paths import reaction_root

DEFAULT_SRC = "disclosure-v2"  # 12-10: 전환사채·신주인수권부사채·신규시설투자 추가 측정. v1 은 비교용으로 남긴다


def load_env_file() -> None:
    """이 폴더 또는 저장소 루트의 .env 에서 KEY=VALUE 를 읽어, 아직 없는 환경변수만 채운다 (값은 출력하지 않는다)."""
    here = Path(__file__).resolve().parent
    for p in (here / ".env", here.parent.parent / ".env"):
        if not p.is_file():
            continue
        for line in p.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k, v = k.strip().removeprefix("export ").strip(), v.strip().strip('"').strip("'")
            if k and k not in os.environ:
                os.environ[k] = v

CELLS_VERSION = "disclosure-sector-v1"
EVENTS_VERSION = "disclosure-precedent-v1"
SECTOR_TYPES = ("잠정실적",)  # analyze_disclosure_sector.SECTOR_TYPES: 섹터별 값이 다른 유형
RECENT_N = 3
BATCH_ROWS = 5000

TABLES = {
    "disclosure_reaction_cells": ["type", "sector", "size", "relative", "ci_low", "ci_high", "n", "rule_version"],
    "disclosure_reaction_stocks": ["stock_code", "sector", "size", "as_of"],
    "disclosure_reaction_recent": ["stock_code", "type", "effective_date", "ar1", "overlapped", "n_total"],
}
INT_COLS = {"n", "n_total"}
REAL_COLS = {"relative", "ci_low", "ci_high", "ar1"}  # double precision
BOOL_COLS = {"overlapped"}


def build_cells(src: Path) -> pd.DataFrame:
    """별점은 싣지 않는다 (2026-12-08, 마이그레이션 23). 배수·95% 구간·표본 수.
    sector_shrunk.csv 에는 섹터 모를 때 행(sector='', 유형(×규모) 평균, 섹터 간 차이까지 넓힌 예측 구간)이 이미 있다."""
    # 글자로 읽고 Python float() 로 바꾼다 (CSV 글자와 똑같은 실수). pandas 의 숫자 파서는 끝자리(1ulp)가
    # 달라질 수 있다 — 12-08 독립 검증에서 PC(pandas 3.0.6) 적재값 29개가 CSV 와 4e-16 이하로 달랐다
    sh = pd.read_csv(src / "sector_shrunk.csv", dtype=str, keep_default_na=False)
    sh["horizon"] = sh["horizon"].astype(int)
    for c in ("n_sector", "n_group"):
        sh[c] = sh[c].astype(int)
    sh = sh[sh.horizon.astype(int) == 1]
    for c in ("relative", "ci_low", "ci_high"):
        sh[c] = sh[c].map(float)
    rows = []
    for (typ, size), g in sh.groupby(["type", "size"]):
        unknown = g[g.sector == ""]
        if len(unknown) != 1:
            raise SystemExit(f"{typ} {size}: 섹터 모를 때 행(sector='')이 {len(unknown)}개입니다")
        u = unknown.iloc[0]
        if typ in SECTOR_TYPES:
            rows += [{"type": typ, "sector": r.sector, "size": size, "relative": r.relative, "ci_low": r.ci_low,
                      "ci_high": r.ci_high, "n": int(r.n_sector)} for r in g[g.sector != ""].itertuples()]
        elif g.relative.round(12).nunique() != 1:
            raise SystemExit(f"{typ} {size}: 섹터마다 값이 다릅니다. SECTOR_TYPES 를 확인하세요")
        rows.append({"type": typ, "sector": "", "size": size, "relative": float(u.relative), "ci_low": float(u.ci_low),
                     "ci_high": float(u.ci_high), "n": int(u.n_group)})
    out = pd.DataFrame(rows)
    out["rule_version"] = CELLS_VERSION
    return out[TABLES["disclosure_reaction_cells"]]


def build_from_events(src: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    ev = pd.read_parquet(src / "precedents.parquet")
    if set(ev.rule_version) != {EVENTS_VERSION}:
        raise SystemExit(f"precedents.parquet rule_version 이 {EVENTS_VERSION} 가 아닙니다: {set(ev.rule_version)}")
    ev["effective_date"] = pd.to_datetime(ev.effective_date).dt.strftime("%Y-%m-%d")
    ev = ev.sort_values(["stock_code", "effective_date", "rcept_no"])
    last = ev.groupby("stock_code").tail(1)
    stocks = last[["stock_code", "sector", "size", "effective_date"]].rename(columns={"effective_date": "as_of"})
    ev["n_total"] = ev.groupby(["stock_code", "type"]).rcept_no.transform("size")
    ev["overlapped"] = (~ev.isolated1.astype(bool)) | (ev.n_reports > 1)
    recent = ev.groupby(["stock_code", "type"]).tail(RECENT_N)
    return stocks.reset_index(drop=True), recent[TABLES["disclosure_reaction_recent"]].reset_index(drop=True)


def _null(v) -> bool:
    return v is None or v is pd.NA or (isinstance(v, float) and math.isnan(v))


def lit(col: str, v) -> str:
    if _null(v):
        return "null"
    if col in BOOL_COLS:
        return "true" if bool(v) else "false"
    if col in INT_COLS:
        return str(int(v))
    if col in REAL_COLS:
        return repr(float(v))
    return "'" + str(v).replace("'", "''") + "'"


def row_text(cols, r) -> str:
    """서버 md5 와 맞추는 한 행의 문자열: 열을 | 로 이은 것 (NULL '' · bool t/f).
    실수는 Python repr = Postgres float8 출력 ('가장 짧게 되돌릴 수 있는 표기'). 정수 값 실수는 Postgres 처럼 '.0' 없이."""
    parts = []
    for c in cols:
        v = r[c]
        if _null(v):
            parts.append("")
        elif c in BOOL_COLS:
            parts.append("t" if bool(v) else "f")
        elif c in REAL_COLS:
            t = repr(float(v))
            parts.append(t[:-2] if t.endswith(".0") else t)
        elif c in INT_COLS:
            parts.append(str(int(v)))
        else:
            parts.append(str(v))
    return "|".join(parts)


def content_md5(df: pd.DataFrame, cols) -> str:
    rows = sorted(row_text(cols, r) for r in df.to_dict("records"))
    return hashlib.md5("\n".join(rows).encode("utf-8")).hexdigest()


def server_md5_sql(table: str, cols) -> str:
    exprs = []
    for c in cols:
        if c in BOOL_COLS:
            exprs.append(f"case when {c} then 't' when not {c} then 'f' else '' end")
        else:
            exprs.append(f"coalesce({c}::text, '')")
    line = " || '|' || ".join(exprs)
    return (f"select count(*), md5(coalesce(string_agg(t, E'\\n' order by t collate \"C\"), '')) "
            f"from (select {line} as t from air.{table}) x")


def batches(table: str, df: pd.DataFrame, cols) -> list[str]:
    recs = df.to_dict("records")
    out = []
    for i in range(0, len(recs), BATCH_ROWS):
        vals = ",\n".join("(" + ", ".join(lit(c, r[c]) for c in cols) + ")" for r in recs[i:i + BATCH_ROWS])
        out.append(f"insert into air.{table} ({', '.join(cols)}) values\n{vals};\n")
    return out


def prepare(src: Path, out: Path) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("*.sql"):  # 지난 판 배치가 남지 않게
        old.unlink()
    stocks, recent = build_from_events(src)
    frames = {"disclosure_reaction_cells": build_cells(src), "disclosure_reaction_stocks": stocks,
              "disclosure_reaction_recent": recent}
    keys = {"disclosure_reaction_cells": ["type", "sector", "size"], "disclosure_reaction_stocks": ["stock_code"],
            "disclosure_reaction_recent": ["stock_code", "type", "effective_date"]}
    files, tables = [], {}
    p = out / "00_clear.sql"
    p.write_text("".join(f"delete from air.{t};\n" for t in TABLES), encoding="utf-8")
    files.append({"path": p.name, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()})
    for n, (t, df) in enumerate(frames.items(), 1):
        if df.duplicated(keys[t]).any():
            raise SystemExit(f"{t}: 키가 겹치는 행이 있습니다")
        cols = TABLES[t]
        for i, s in enumerate(batches(t, df, cols), 1):
            p = out / f"{n:02d}_{t}_{i:02d}.sql"
            p.write_text(s, encoding="utf-8")
            files.append({"path": p.name, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()})
        tables[t] = {"rows": len(df), "md5": content_md5(df, cols), "verify_sql": server_md5_sql(t, cols)}
    manifest = {"cells_version": CELLS_VERSION, "events_version": EVENTS_VERSION, "tables": tables, "batches": files,
                "bytes": sum((out / f["path"]).stat().st_size for f in files)}
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    return manifest


def execute(out: Path, manifest: dict) -> None:
    url = os.environ.get("AIR_REACTION_DATABASE_URL")
    if not url:
        raise SystemExit("AIR_REACTION_DATABASE_URL 을 설정하세요 (값은 출력하지 않는다).")
    import psycopg
    with psycopg.connect(url, connect_timeout=15) as conn:
        with conn.cursor() as cur:  # 한 트랜잭션: 중간에 실패하면 지난 값이 그대로 남는다
            for b in manifest["batches"]:
                p = out / b["path"]
                if hashlib.sha256(p.read_bytes()).hexdigest() != b["sha256"]:
                    raise SystemExit(f"배치 파일이 준비 때와 다릅니다: {p.name}")
                cur.execute(p.read_text(encoding="utf-8"))
        conn.commit()
        with conn.cursor() as cur:
            # 실수를 '가장 짧게 되돌릴 수 있는 표기'(Python repr 과 같음)로 받는다. Supabase 풀러는 0 으로 와서
            # 15자리에서 잘린 값이 나오고, 값이 같아도 md5 가 달라진다 (2026-12-08 첫 적재 때 cells 불일치)
            cur.execute("set extra_float_digits = 1")
            for t, m in manifest["tables"].items():
                cur.execute(m["verify_sql"])
                n, md5 = cur.fetchone()
                ok = n == m["rows"] and md5 == m["md5"]
                print(f"{t}: 서버 {n}행 / 로컬 {m['rows']}행, md5 {'일치' if ok else '불일치'}")
                if not ok:
                    raise SystemExit(1)


def verify_only(out: Path) -> None:
    """적재 없이 서버 값만 다시 확인한다."""
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    url = os.environ.get("AIR_REACTION_DATABASE_URL")
    if not url:
        raise SystemExit("AIR_REACTION_DATABASE_URL 을 설정하세요 (값은 출력하지 않는다).")
    import psycopg
    with psycopg.connect(url, connect_timeout=15) as conn, conn.cursor() as cur:
        cur.execute("set extra_float_digits = 1")
        for t, m in manifest["tables"].items():
            cur.execute(m["verify_sql"])
            n, md5 = cur.fetchone()
            print(f"{t}: 서버 {n}행 / 로컬 {m['rows']}행, md5 {'일치' if n == m['rows'] and md5 == m['md5'] else '불일치'}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", help=f"결과 폴더 또는 $AIR_REACTION_ROOT 아래 이름 (기본 {DEFAULT_SRC})")
    ap.add_argument("--execute", action="store_true")
    ap.add_argument("--verify-only", action="store_true", help="배치를 다시 만들지 않고 서버 값만 확인")
    a = ap.parse_args()
    load_env_file()
    src = Path(a.src) if a.src and Path(a.src).is_dir() else reaction_root() / (a.src or DEFAULT_SRC)
    if not (src / "sector_shrunk.csv").is_file() and not a.verify_only:
        raise SystemExit(f"측정 결과가 없습니다: {src} (공유 폴더의 {DEFAULT_SRC} 를 받았는지 확인)")
    out = src / "storage"
    if a.verify_only:
        verify_only(out)
        return
    m = prepare(src, out)
    rows = ", ".join(f"{t.replace('disclosure_reaction_', '')} {v['rows']:,}행" for t, v in m["tables"].items())
    print(f"{rows} · 배치 {len(m['batches'])}개 {m['bytes'] / 1e6:.2f}MB → {out}")
    if a.execute:
        execute(out, m)


if __name__ == "__main__":
    main()
