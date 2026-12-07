import unittest
from datetime import datetime

from index_documents import build_chunks, split_text
from publish_quotes import parse_flows, parse_quotes

ROW = {"subject_kind": "instrument", "subject_code": "005930", "session": "regular",
       "as_of": "2026-12-08T12:20:00+09:00", "price": "70900", "prev_close": "71800", "change_pct": "",
       "volume": "", "avg_volume_20d": "", "unit": "KRW", "is_provisional": "true", "source": "kiwoom"}


class PublishTest(unittest.TestCase):
    def test_change_pct_filled_from_prev_close(self):
        rows, errors = parse_quotes([ROW])
        self.assertEqual(errors, [])
        self.assertAlmostEqual(rows[0]["change_pct"], -1.2535, places=3)

    def test_naive_time_and_provisional_close_rejected(self):
        _, e1 = parse_quotes([{**ROW, "as_of": "2026-12-08T12:20:00"}])
        _, e2 = parse_quotes([{**ROW, "session": "close", "is_provisional": "true"}])
        self.assertTrue(e1 and "시간대" in e1[0])
        self.assertTrue(e2 and "종가" in e2[0])

    def test_flow_investor_checked(self):
        _, errors = parse_flows([{"subject_kind": "market", "subject_code": "KOSPI", "trade_date": "2026-12-08",
                                  "as_of": "2026-12-08T12:20:00+09:00", "investor": "pension", "net_value": "1",
                                  "net_volume": "", "unit": "KRW_100M", "is_provisional": "1", "source": "x"}])
        self.assertTrue(errors)


class IndexTest(unittest.TestCase):
    def test_chunk_from_event_without_body(self):
        row = {"event_version_id": "ev1", "type_code": "OPERATIONS.CONTRACT", "label_ko": "계약·수주",
               "scope_kind": "issuer", "title": "단일판매ㆍ공급계약체결", "summary": None,
               "available_at": datetime(2026, 12, 4), "known_from": None, "document_id": "d1",
               "source_kind": "disclosure", "publisher": "DART", "canonical_url": "u", "raw_ref": None,
               "instrument_ids": ["i1"], "facts": "계약금액 100억원"}
        chunks = build_chunks(row, None)
        self.assertEqual(len(chunks), 1)
        self.assertIn("사실: 계약금액 100억원", chunks[0]["body"])
        self.assertEqual(chunks, build_chunks(row, None))  # 같은 입력 → 같은 해시 (재실행 중복 없음)

    def test_split_overlaps(self):
        parts = split_text("가" * 2000, size=900, overlap=150)
        self.assertEqual(len(parts), 3)
        self.assertEqual(sum(len(p) for p in parts), 2000 + 150 * 2)


if __name__ == "__main__":
    unittest.main()
