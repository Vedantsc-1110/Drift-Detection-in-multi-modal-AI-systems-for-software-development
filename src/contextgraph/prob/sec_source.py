"""SEC public submissions and filing document transport."""

from __future__ import annotations

import json
import os
import re
import tempfile
import time
from dataclasses import dataclass
from datetime import date, datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

import httpx

SUBMISSIONS = "https://data.sec.gov/submissions/"
ARCHIVES = "https://www.sec.gov/Archives/edgar/data/"
_ACCESSION = re.compile(r"\d{10}-\d{2}-\d{6}")
_FILENAME = re.compile(r"[\w-][\w.-]*\.(?:html?|txt)", re.ASCII | re.IGNORECASE)


class EdgarSourceError(RuntimeError):
    """A source or configuration failure safe to include in a run report."""


class EdgarAccessBlocked(EdgarSourceError):
    """The caller should stop requesting filings for the rest of the run."""


class EdgarRateLimited(EdgarAccessBlocked):
    """The server asked the client to slow down."""


@dataclass(frozen=True)
class FilingSource:
    accession: str
    cik: str
    company: str
    filing_date: str
    period: str
    primary_url: str
    submissions_url: str
    content: bytes
    form: str = "10-K"
    tickers: tuple = ()
    sic: str = ""
    industry: str = ""


def _retry_delay(value):
    if value:
        try:
            return max(0, int(value))
        except ValueError:
            try:
                return max(0, (parsedate_to_datetime(value) - datetime.now(timezone.utc)).total_seconds())
            except (ValueError, TypeError, OverflowError):
                pass
    return None


class SECClient:
    def __init__(self, cache_dir, *, user_agent=None, transport=None, sleep=time.sleep):
        identity = user_agent if user_agent is not None else os.environ.get("SEC_USER_AGENT", "")
        identity = identity.strip()
        if not re.fullmatch(r"[^\r\n]+[ \t]+[^\s@]+@[^\s@]+\.[^\s@]+", identity):
            raise EdgarSourceError("set SEC_USER_AGENT to an organization or project name and monitored contact email")
        self.cache = Path(cache_dir)
        self.sleep = sleep
        self.next_request = 0.0
        self.client = httpx.Client(headers={"User-Agent": identity}, transport=transport, timeout=30.0)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.client.close()

    def _get(self, url):
        for attempt in range(3):
            delay = self.next_request - time.monotonic()
            if delay > 0:
                self.sleep(delay)
            self.next_request = time.monotonic() + 0.25
            try:
                response = self.client.get(url)
            except httpx.RequestError as exc:
                if attempt == 2:
                    raise EdgarSourceError(f"SEC network failure ({type(exc).__name__}) at {url}") from exc
                self.sleep(2 ** attempt)
                continue
            code = response.status_code
            if code == 200 and response.content:
                return response.content
            if code in {401, 403}:
                raise EdgarAccessBlocked(f"SEC denied access (HTTP {code}) at {url}; check identity and network access")
            if code not in {429, 500, 502, 503, 504}:
                raise EdgarSourceError(f"SEC returned HTTP {code} or empty content at {url}")
            retry_after = _retry_delay(response.headers.get("Retry-After"))
            if code == 429:
                # Also postpone requests to other CIKs if this operation fails.
                self.next_request = max(self.next_request, time.monotonic() + (retry_after or 0))
            if attempt == 2 or (retry_after is not None and retry_after > 60):
                error = EdgarRateLimited if code == 429 else EdgarSourceError
                raise error(f"SEC returned HTTP {code} at {url}; retry later")
            self.sleep(retry_after if retry_after is not None else (10 if code == 429 else 2 ** attempt))
        raise AssertionError("unreachable")

    def _cached(self, key, url, decode, *, max_age=None):
        path = self.cache / key
        try:
            if max_age is None or time.time() - path.stat().st_mtime < max_age:
                return decode(path.read_bytes())
        except (FileNotFoundError, ValueError):
            pass
        raw = self._get(url)
        try:
            value = decode(raw)
        except ValueError as exc:
            raise EdgarSourceError(f"invalid SEC source at {url}: {exc}") from exc
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            staged = Path(stream.name)
            try:
                stream.write(raw)
                stream.close()
                staged.replace(path)
            finally:
                staged.unlink(missing_ok=True)
        return value

    def fetch(self, cik, *, as_of=None, limit=1):
        raw_cik = str(cik)
        if not re.fullmatch(r"[0-9]{1,10}", raw_cik) or int(raw_cik) == 0 or limit < 1:
            raise ValueError("SEC ingestion requires a positive numeric CIK and filing limit")
        cik = raw_cik.zfill(10)
        key = f"CIK{cik}.json"
        url = SUBMISSIONS + key
        company = self._cached(f"submissions/{key}", url, _submissions, max_age=86400)
        cutoff = str(as_of or date.today())
        recent = company["filings"]["recent"]
        rows = _rows(recent, cutoff)
        if len(rows) < limit:
            history = company["filings"].get("files", [])
            for batch in sorted(history, key=lambda entry: entry.get("filingTo", ""), reverse=True):
                name = batch.get("name", "")
                if not re.fullmatch(fr"CIK{cik}-submissions-\d+\.json", name) or batch.get("filingFrom", "") > cutoff:
                    continue
                historic = self._cached(f"submissions/{name}", SUBMISSIONS + name, _history, max_age=86400)
                rows.extend(_rows(historic, cutoff))
                if len({row[1] for row in rows}) >= limit:
                    break
        if not rows:
            raise EdgarSourceError(f"CIK {cik}: no 10-K filing on or before {cutoff}")
        found = []
        unique = {row[1]: row for row in rows}
        for filed, accession, period, filename in sorted(unique.values(), reverse=True)[:limit]:
            primary = f"{ARCHIVES}{int(cik)}/{accession.replace('-', '')}/{filename}"
            content = self._cached(f"filings/{accession}/{filename}", primary, _document)
            found.append(FilingSource(accession, cik, company["name"], filed, period, primary, url, content,
                                      tickers=tuple(company.get("tickers", [])), sic=str(company.get("sic", "") or ""),
                                      industry=company.get("sicDescription", "")))
        return found


def _history(content):
    data = json.loads(content)
    required = ("form", "filingDate", "accessionNumber", "reportDate", "primaryDocument")
    if not isinstance(data, dict) or any(not isinstance(data.get(key), list) for key in required):
        raise ValueError("missing SEC filing metadata arrays")
    if len({len(data[key]) for key in required}) != 1:
        raise ValueError("SEC filing metadata arrays have different lengths")
    if any(not isinstance(item, str) for key in required for item in data[key]):
        raise ValueError("SEC filing metadata arrays must contain strings")
    return data


def _submissions(content):
    data = json.loads(content)
    if not isinstance(data, dict) or not isinstance(data.get("name"), str) or not data["name"].strip():
        raise ValueError("missing SEC company name")
    filings = data.get("filings")
    if not isinstance(filings, dict) or not isinstance(filings.get("recent"), dict):
        raise ValueError("missing SEC recent filings")
    files = filings.get("files", [])
    if not isinstance(files, list) or any(not isinstance(item, dict) for item in files):
        raise ValueError("invalid SEC filing history")
    if any(any(not isinstance(entry.get(key), str) for key in ("name", "filingFrom", "filingTo")) for entry in files):
        raise ValueError("invalid SEC filing history entry")
    if not isinstance(data.get("tickers", []), list) or any(
        not isinstance(ticker, str) for ticker in data.get("tickers", [])
    ):
        raise ValueError("invalid SEC ticker list")
    _history(json.dumps(filings["recent"]))
    return data


def _rows(data, cutoff):
    return [(filed, accession, period, filename)
            for form, filed, accession, period, filename in zip(
                *(data[key] for key in ("form", "filingDate", "accessionNumber", "reportDate", "primaryDocument")))
            if form == "10-K" and filed and filed <= cutoff and _ACCESSION.fullmatch(accession)
            and _FILENAME.fullmatch(filename)]


def _document(content):
    prefix = content[:2048].lower()
    if len(content.strip()) < 100 or any(marker in prefix for marker in
                                         (b"request rate threshold exceeded", b"undeclared automated tool",
                                          b"<title>access denied", b"<title>file not found")):
        raise ValueError("SEC primary document is empty or an access error")
    return content
