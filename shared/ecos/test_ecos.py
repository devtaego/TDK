"""Offline contract and policy-rate regression tests; no real credentials."""

from datetime import date
from decimal import Decimal
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import requests

import air_ecos_collect as rate
from ecos_client import configured_api_key, fetch_pages


KEY = "synthetic-credential-for-tests"


def response(rows, total=None, operation="StatisticSearch"):
    payload = {operation: {"list_total_count": len(rows) if total is None else total, "row": rows}}
    return Mock(status_code=200, content=json.dumps(payload).encode(), json=lambda: payload)


def row(day="20261125", value="2.5"):
    return {"STAT_CODE": "722Y001", "ITEM_CODE1": "0101000", "TIME": day, "DATA_VALUE": value}


class TransportTests(unittest.TestCase):
    def test_pagination(self):
        session = Mock()
        session.get.side_effect = [response([row()], 2), response([row("20261126")], 2)]
        rows, pages = fetch_pages(session, KEY, "StatisticSearch", ["722Y001", "D"], page_size=1)
        self.assertEqual(len(rows), 2)
        self.assertEqual(len(pages), 2)
        self.assertIn("/1/1/722Y001/D", session.get.call_args_list[0].args[0])
        self.assertIn("/2/2/722Y001/D", session.get.call_args_list[1].args[0])
        self.assertFalse(session.get.call_args.kwargs["allow_redirects"])

    def test_metadata_uses_same_transport(self):
        session = Mock()
        session.get.return_value = response([{"ITEM_CODE": "0101000"}], operation="StatisticItemList")
        rows, _ = fetch_pages(session, KEY, "StatisticItemList", ["722Y001"])
        self.assertEqual(rows[0]["ITEM_CODE"], "0101000")

    def test_count_change_rejected(self):
        session = Mock()
        session.get.side_effect = [response([row()], 2), response([row()], 3)]
        with self.assertRaisesRegex(RuntimeError, "changed between pages"):
            fetch_pages(session, KEY, "StatisticSearch", [], page_size=1)

    def test_partial_page_rejected(self):
        session = Mock()
        session.get.return_value = response([row()], 2)
        with self.assertRaisesRegex(RuntimeError, "partial page"):
            fetch_pages(session, KEY, "StatisticSearch", [])

    @patch('ecos_client.time.sleep')
    def test_network_exception_is_sanitized(self, sleep):
        session = Mock()
        session.get.side_effect = requests.ConnectionError("https://example/" + KEY)
        with self.assertRaises(RuntimeError) as caught:
            fetch_pages(session, KEY, "StatisticSearch", [])
        self.assertNotIn(KEY, str(caught.exception))
        self.assertTrue(caught.exception.__suppress_context__)
        self.assertEqual(session.get.call_count,4)

    @patch('ecos_client.time.sleep')
    def test_rate_limit_retries_respect_header(self, sleep):
        session=Mock()
        session.get.side_effect=[Mock(status_code=429,headers={'Retry-After':'7'}),response([row()])]
        fetch_pages(session,KEY,'StatisticSearch',[])
        sleep.assert_called_once_with(7.0)

    def test_error_message_is_not_echoed(self):
        session = Mock()
        payload = {"RESULT": {"CODE": "INFO-100", "MESSAGE": "server details"}}
        session.get.return_value = Mock(status_code=200, content=json.dumps(payload).encode(), json=lambda: payload)
        with self.assertRaisesRegex(RuntimeError, "INFO-100") as caught:
            fetch_pages(session, KEY, "StatisticSearch", [])
        self.assertNotIn("server details", str(caught.exception))

    def test_credentials_in_response_rejected(self):
        session = Mock()
        session.get.return_value = response([{"url": KEY}])
        with self.assertRaisesRegex(RuntimeError, "discarded"):
            fetch_pages(session, KEY, "StatisticSearch", [])

    def test_invalid_response_rejected(self):
        session = Mock()
        session.get.return_value = Mock(status_code=200, content=b"[]", json=lambda: [])
        with self.assertRaisesRegex(RuntimeError, "invalid or empty"):
            fetch_pages(session, KEY, "StatisticSearch", [])

    def test_local_env_precedence_and_duplicates(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = Path(tmp) / ".env"
            env.write_text('ECOS_API_KEY="local-test"\n', encoding="utf-8-sig")
            self.assertEqual(configured_api_key(env), "local-test")
            env.write_text('ECOS_API_KEY=a\nECOS_API_KEY=b\n', encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "only once"):
                configured_api_key(env)


class RateRegressionTests(unittest.TestCase):
    start = date(2026, 11, 25)
    end = date(2026, 11, 26)

    def test_rate_contract_and_duplicate_date(self):
        session = Mock()
        session.get.return_value = response([row(), row()])
        with self.assertRaisesRegex(RuntimeError, "duplicate"):
            rate.fetch_ecos(session, KEY, self.start, self.end)

    def test_wrong_item_and_nonfinite_rejected(self):
        for bad in [dict(row(), ITEM_CODE1="other"), row(value="NaN"), row(value="Infinity")]:
            session = Mock()
            session.get.return_value = response([bad])
            with self.assertRaisesRegex(RuntimeError, "invalid rate row"):
                rate.fetch_ecos(session, KEY, self.start, self.end)

    def test_rate_result(self):
        session = Mock()
        session.get.return_value = response([row(), row("20261126")])
        rows, pages = rate.fetch_ecos(session, KEY, self.start, self.end)
        self.assertEqual(rows, {self.start: Decimal("2.5"), self.end: Decimal("2.5")})
        self.assertEqual(len(pages), 1)

    def test_only_trailing_day_can_be_missing(self):
        expected = {self.start: Decimal("2.5"), self.end: Decimal("2.5")}
        self.assertEqual(rate.validate({self.start: Decimal("2.5")}, expected, self.start, self.end), self.start)
        for actual in [{self.end: Decimal("2.5")}, {}, {self.start: Decimal("3")}]:
            with self.assertRaisesRegex(RuntimeError, "validation failed"):
                rate.validate(actual, expected, self.start, self.end)

    def test_official_reference_publish_and_repeat(self):
        reference_bytes = Path(rate.__file__).with_name("bok-reference.json").read_bytes()
        expected, meetings = rate.expected_data(json.loads(reference_bytes), self.start, self.end)
        rates = {day: expected[day] for day in rate.daily_dates(self.start, self.end)}
        with tempfile.TemporaryDirectory() as tmp:
            first = rate.publish(Path(tmp), self.start, self.end, rates, meetings, reference_bytes, [])
            second = rate.publish(Path(tmp), self.start, self.end, rates, meetings, reference_bytes, [])
            self.assertEqual(first, second)
            self.assertEqual(len(list(Path(tmp).iterdir())), 1)
            manifest = json.loads((first / "manifest.json").read_text())
            self.assertFalse(manifest["ecos_verified"])
            self.assertEqual(manifest["daily_rows"], 2)


if __name__ == "__main__":
    unittest.main()
