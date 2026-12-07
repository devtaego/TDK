"""Capture public official meeting pages; no ECOS credential is used here."""
import argparse
from datetime import date, datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sys
from io import BytesIO
from urllib.parse import urljoin

from bs4 import BeautifulSoup
import requests
from pypdf import PdfReader
from decimal import Decimal
import duckdb
from air_paths import duckdb_path

HERE = Path(__file__).resolve().parent


def parse_decision(text):
    compact = re.sub(r"\s+", "", text)
    clause = re.search(r"기준금리(.{0,180}?(?:상향|하향|유지|동결|운용))", compact)
    if clause is None:
        raise ValueError("Official decision clause not found.")
    numbers = re.findall(r"(?<![\d.])(\d+(?:\.\d+)?)%(?!p)", clause[1])
    if not numbers:
        raise ValueError("Official decision rate not found.")
    direction = "hike" if "상향" in clause[1] else "cut" if "하향" in clause[1] else "hold"
    return Decimal(numbers[-1]), direction


def download_decisions(output):
    listing = json.loads((output / "meeting-links.json").read_text(encoding="utf-8"))["rows"]
    result = []
    with requests.Session() as session, duckdb.connect(str(duckdb_path("ecos.duckdb"))) as con:
        con.execute("""create table if not exists official_rate_decision_documents(
            decision_date date,content_hash varchar,canonical_url varchar,raw_ref varchar,
            observed_at timestamptz,actual_rate decimal(12,6),direction varchar,verified boolean,
            primary key(decision_date,content_hash))""")
        for meeting in listing:
            candidates = [a for a in meeting["links"] if a["text"].startswith("국문보도자료") and a["text"].endswith(".pdf")]
            if len(candidates) != 1:
                raise ValueError("Official decision PDF selection is ambiguous.")
            link = candidates[0]["href"]
            response = session.get(link, timeout=(8,35))
            response.raise_for_status()
            if not response.content.startswith(b"%PDF-"):
                raise ValueError("Official decision did not return a PDF.")
            payload = response.content
            content_hash = hashlib.sha256(payload).hexdigest()
            path = output / f"decision-{meeting['date']}-{content_hash[:12]}.pdf"
            path.write_bytes(payload)
            text = "\n".join(page.extract_text() or "" for page in PdfReader(BytesIO(payload)).pages)
            day = date.fromisoformat(meeting["date"])
            compact = re.sub(r"\s+", "", text)
            if not re.search(rf"{day.year}(?:년|\.)0?{day.month}(?:월|\.)0?{day.day}(?:일|\.|\))", compact):
                raise ValueError(f"Official decision date not confirmed on {meeting['date']}.")
            value,direction = parse_decision(text)
            expected = con.execute("select actual_rate,direction from policy_rate_decisions where decision_date=?",[meeting["date"]]).fetchone()
            if expected is None or expected != (value,direction):
                raise ValueError(f"Official decision mismatch on {meeting['date']}.")
            observed = datetime.now(timezone.utc).isoformat()
            con.execute("insert into official_rate_decision_documents values(?,?,?,?,?,?,?,true) on conflict do nothing",
                [meeting["date"],content_hash,link,str(path),observed,value,direction])
            con.execute("update policy_rate_decisions set source_basis='official_decision_pdf_and_verified_ecos' where decision_date=?",[meeting["date"]])
            result.append({"date":meeting["date"],"value":str(value),"direction":direction,
                "canonical_url":link,"content_hash":content_hash,"raw_ref":str(path),"observed_at":observed})
            print(f"{meeting['date']}: official decision PDF verified ({direction})",flush=True)
        con.execute("copy policy_rate_decisions to ? (format parquet,compression zstd)",[str(HERE/"data/policy-rate-decisions.parquet")])
        con.execute("copy official_rate_decision_documents to ? (format parquet,compression zstd)",[str(output/"rate-decision-documents.parquet")])
    (output / "verified-rate-decisions.json").write_text(json.dumps({"rows":result},ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(f"Verified official decision PDFs: {len(result)}")


def collect(years, output):
    output.mkdir(parents=True, exist_ok=True)
    result = []
    with requests.Session() as session:
        for year in years:
            url = "https://www.bok.or.kr/portal/singl/crncyPolicyDrcMtg/listYear.do"
            response = session.get(url, params={"menuNo":"200755","mtgSe":"A","pYear":year}, timeout=(8,35))
            response.raise_for_status()
            (output / f"meetings-{year}.html").write_bytes(response.content)
            soup = BeautifulSoup(response.content, "html.parser")
            for tr in soup.select("tr"):
                text = tr.get_text(" ", strip=True)
                match = re.match(r"\s*(\d{1,2})월\s*(\d{1,2})일", text)
                if match:
                    day = date(year,int(match[1]),int(match[2])).isoformat()
                    result.append({"date":day,"text":text,"source_url":response.url,
                        "links":[{"text":a.get_text(" ",strip=True),"href":urljoin(response.url,a.get("href","")),"onclick":a.get("onclick")} for a in tr.select("a")]})
    (output / "meeting-links.json").write_text(json.dumps({"observed_at":datetime.now(timezone.utc).isoformat(),"rows":result},ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(result[:2],ensure_ascii=False,indent=2))
    print(f"Official meeting rows: {len(result)}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    parser=argparse.ArgumentParser()
    parser.add_argument("--years",nargs="+",type=int,default=list(range(2022,2027)))
    parser.add_argument("--output",type=Path,default=HERE/"data/official")
    parser.add_argument("--download-decisions",action="store_true")
    parser.add_argument("--macro-probe",action="store_true")
    parser.add_argument("--macro-discover",action="store_true")
    parser.add_argument("--macro-download",action="store_true")
    parser.add_argument("--inspect-annual",action="store_true")
    parser.add_argument("--inspect-benchmark",action="store_true")
    parser.add_argument("--inspect-housing-preview",action="store_true")
    parser.add_argument("--priority-times",action="store_true")
    parser.add_argument("--yonhap-probe",action="store_true")
    parser.add_argument("--yonhap-times",action="store_true")
    parser.add_argument("--time-download",action="store_true")
    parser.add_argument("--time-probe",choices=['RATE','TRADE','MOTIR'])
    parser.add_argument("--limit",type=int)
    parser.add_argument("--refresh",action="store_true")
    parser.add_argument("--families",nargs="+")
    args=parser.parse_args()
    try:
        if args.yonhap_times:
            from yonhap_rate_times import collect as collect_yonhap
            collect_yonhap(args.limit,args.refresh)
        elif args.yonhap_probe:
            from yonhap_rate_times import probe as probe_yonhap
            probe_yonhap()
        elif args.time_probe:
            from priority_release_times import probe as probe_times
            probe_times(args.time_probe)
        elif args.priority_times:
            from priority_release_times import collect as collect_times
            collect_times(download=args.time_download)
        elif args.inspect_housing_preview:
            from official_release_archive import inspect_housing_preview
            inspect_housing_preview()
        elif args.inspect_annual or args.inspect_benchmark:
            from official_release_archive import inspect_annual
            inspect_annual(args.inspect_benchmark)
        elif args.macro_download:
            from official_release_archive import download
            download(args.families,args.limit,args.refresh)
        elif args.macro_discover:
            from official_release_archive import discover
            discover(args.families)
        elif args.macro_probe:
            from official_release_archive import probe
            probe()
        elif args.download_decisions: download_decisions(args.output)
        else: collect(args.years,args.output)
    except requests.RequestException:raise SystemExit("Official public page fetch failed.") from None
