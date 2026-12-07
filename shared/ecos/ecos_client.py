"""Shared ECOS transport. Never persist authenticated request URLs or errors."""

import json
import os
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import quote

import requests
from requests.adapters import HTTPAdapter

API_ROOT = "https://ecos.bok.or.kr/api"
PAGE_SIZE = 500
OPERATIONS = {"StatisticSearch", "StatisticItemList", "StatisticTableList"}


def configured_api_key(env_file):
    """The adjacent .env takes precedence over the process environment."""
    try:
        lines = env_file.read_text(encoding="utf-8-sig").splitlines()
    except FileNotFoundError:
        lines = []
    except (OSError, UnicodeError):
        raise RuntimeError("Could not read the local .env file as UTF-8.") from None
    values = []
    for line in lines:
        name, separator, value = line.partition("=")
        if separator and name.strip() == "ECOS_API_KEY":
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
                value = value[1:-1].strip()
            values.append(value)
    if len(values) > 1:
        raise RuntimeError("Define ECOS_API_KEY only once in the local .env file.")
    return values[0] if values else os.environ.get("ECOS_API_KEY", "").strip()


def make_session():
    session = requests.Session()
    # urllib3 retries can log authenticated URL paths. Retry here with fixed messages.
    session.mount("https://", HTTPAdapter(max_retries=0))
    return session


def safe_get(session, endpoint):
    for attempt in range(4):
        try:
            response = session.get(endpoint, timeout=(8,35), allow_redirects=False)
        except requests.RequestException:
            if attempt == 3:
                raise RuntimeError("Unable to reach ECOS. Check network access.") from None
            time.sleep(2 ** attempt)
            continue
        if response.status_code not in (429,500,502,503,504) or attempt == 3:
            return response
        header = response.headers.get("Retry-After")
        delay = 2 ** attempt
        if header:
            try:
                delay = max(0,float(header)) if header.isdigit() else max(0,(parsedate_to_datetime(header)-datetime.now(timezone.utc)).total_seconds())
            except (TypeError,ValueError,OverflowError):
                delay = 60 if response.status_code == 429 else delay
        elif response.status_code == 429:
            delay = 60
        if delay > 60:
            raise RuntimeError("ECOS requested a retry delay longer than one minute; retry later.")
        time.sleep(delay)


def fetch_pages(session, key, operation, parameters, *, page_size=PAGE_SIZE):
    """Return rows and raw pages only after a complete, consistent response."""
    if not key:
        raise RuntimeError("Set ECOS_API_KEY in the local .env or process environment before fetching.")
    if operation not in OPERATIONS or not 1 <= page_size <= PAGE_SIZE:
        raise ValueError("Unsupported ECOS operation or page size.")
    parameters = "/".join(quote(str(part), safe="") for part in parameters)
    pages, rows, total, offset = [], [], None, 1
    while total is None or offset <= total:
        endpoint = (f"{API_ROOT}/{operation}/{quote(key, safe='')}/json/kr/"
                    f"{offset}/{offset + page_size - 1}/{parameters}")
        response = safe_get(session, endpoint)
        if response.status_code != 200:
            raise RuntimeError(f"ECOS HTTP status {response.status_code}.")
        payload = response.content
        # Check encoded and JSON-escaped forms as well as the literal key.
        forms = (key, quote(key, safe=""), json.dumps(key)[1:-1])
        if any(form.encode() in payload for form in forms):
            raise RuntimeError("ECOS response contains the credential and was discarded.")
        try:
            parsed = response.json()
            if not isinstance(parsed, dict):
                raise ValueError
            if "RESULT" in parsed:
                error = parsed["RESULT"]
                code = error.get("CODE") if isinstance(error, dict) else None
                tag = code if isinstance(code, str) and len(code) <= 20 and code.startswith(("ERROR-", "INFO-")) and code.replace("-", "").isalnum() else "unknown"
                if tag == "INFO-100":
                    raise RuntimeError("ECOS rejected the API key (INFO-100). Use the authentication key from the ECOS Open API portal.")
                raise RuntimeError(f"ECOS reported {tag}. Check credentials and request range.")
            result = parsed[operation]
            reported = int(result["list_total_count"])
            batch = result["row"]
            if not isinstance(batch, list) or not batch or reported <= 0 or not all(isinstance(row, dict) for row in batch):
                raise ValueError
        except (ValueError, KeyError, TypeError):
            raise RuntimeError("ECOS returned an invalid or empty response.") from None
        if total is not None and reported != total:
            raise RuntimeError("ECOS row count changed between pages. Retry the full range.")
        total = reported
        if len(batch) != min(page_size, total - offset + 1):
            raise RuntimeError("ECOS returned a partial page.")
        rows.extend(batch)
        pages.append(payload)
        offset += len(batch)
    if len(rows) != total:
        raise RuntimeError("ECOS row count does not match the API total.")
    return rows, pages
