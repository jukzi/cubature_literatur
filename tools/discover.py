#!/usr/bin/env python3
"""Discover recently registered quadrature/cubature publications; import metadata only.

No credentials, article downloads, abstracts, or translations. All remote query
results are candidates. Each bounded query must have an explicit audit outcome.
"""
from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
import importlib
from email.utils import parsedate_to_datetime
import json
from pathlib import Path
import re
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET

from common import DOI, HARD_BYTES, ROOT, compact, records, valid_url, validate_pub, publications
from normalize_titles import clean_title
from audit_atlas import query_counts

importer = importlib.import_module("import")
TERMS = (
    "cubature", "quadrature formula", "quadrature rule", "Gaussian quadrature",
    "equal weight quadrature", "numerical integration", "multivariate integration", "spherical design",
    "Kubaturformel", "Quadraturformel", "numerische Integration",
    "formule de quadrature", "intégration numérique", "cuadratura numérica", "integração numérica",
    "кубатурные формулы", "квадратурные формулы", "численное интегрирование",
    "求积公式", "数值积分", "数値積分", "求積公式", "quadrature",
)
# Broad API ranking is not proof of relevance. Retain only verbatim title
# terminology here. These are still bibliographic candidates, not vetted works.
TITLE_TERMS = re.compile(
    r"cubatur|quadratur|cuadratur|(?:numerical|multivariate)[\s-]+integrat|spherical\s+design|kubatur|numerisch\w*\s+integrat|"
    r"intégration\s+numérique|integración\s+numérica|integração\s+numérica|кубатур|квадратур|численн\w*\s+интегр|"
    r"求[积積]公式|数[值値]積?积分|数値積分", re.IGNORECASE
)
FIELDS = ("title", "authors", "year", "language", "doi", "arxiv", "url",
          "venue", "kind", "sources", "source_ids")
PAGE = 100
RESPONSE_BYTES = 16 * 1024 * 1024
HOSTS = {"api.crossref.org", "api.datacite.org", "export.arxiv.org"}
ATOM = "{http://www.w3.org/2005/Atom}"
OS = "{http://a9.com/-/spec/opensearch/1.1/}"
ARXIV = "{http://arxiv.org/schemas/atom}"
USER_AGENT = "CubatureLiteratureDiscovery/1.0 (+https://github.com/jukzi/cubature_literatur)"


def get(url, *, delay=1.0, deadline=None):
    """Bound retries and response size. Do not send credentials to providers."""
    if urlsplit(url).scheme != "https" or urlsplit(url).hostname not in HOSTS:
        raise ValueError("unexpected provider URL")
    for attempt in range(3):
        if deadline is not None and time.monotonic() + delay >= deadline:
            raise TimeoutError("discovery time budget exhausted")
        time.sleep(delay)
        try:
            request = Request(url, headers={"User-Agent": USER_AGENT})
            with urlopen(request, timeout=max(1, min(40, deadline - time.monotonic())) if deadline is not None else 40) as response:
                if urlsplit(response.geturl()).hostname not in HOSTS:
                    raise ValueError("unexpected provider redirect")
                payload = response.read(RESPONSE_BYTES + 1)
                if len(payload) > RESPONSE_BYTES:
                    raise ValueError("provider response exceeds 16 MiB")
                return payload
        except HTTPError as exc:
            if exc.code not in {429, 500, 502, 503, 504} or attempt == 2:
                raise
            try:
                pause = int(exc.headers.get("Retry-After", "0"))
            except ValueError:
                try:
                    pause = max(0, int((parsedate_to_datetime(exc.headers["Retry-After"]) - datetime.now(timezone.utc)).total_seconds()) + 1)
                except (KeyError, ValueError, TypeError, OverflowError):
                    pause = 0
            if pause > 60:
                raise TimeoutError("provider requested a longer retry delay") from exc
            pause = min(60, max(pause, 2 ** (attempt + 1)))
            if deadline is not None and time.monotonic() + pause >= deadline:
                raise TimeoutError("discovery time budget exhausted") from exc
            time.sleep(pause)
        except (URLError, TimeoutError):
            if attempt == 2:
                raise
            pause = 2 ** (attempt + 1)
            if deadline is not None and time.monotonic() + pause >= deadline:
                raise TimeoutError("discovery time budget exhausted")
            time.sleep(pause)
    raise RuntimeError("unreachable")


def endpoint(host, path, **params):
    return "https://" + host + path + "?" + urlencode(params)


def single(values):
    return values[0] if isinstance(values, list) and values and isinstance(values[0], str) else ""


def text(value):
    return " ".join(value.split()) if isinstance(value, str) else ""


def join_authors(values):
    return "; ".join(dict.fromkeys(text(v).replace("; ", ", ") for v in values if text(v)))


def normalized_record(title, **fields):
    title = clean_title(text(title))
    if not title:
        raise ValueError("missing title")
    if not TITLE_TERMS.search(title):
        return None
    if len(title) > 1600:
        raise ValueError("oversized title")
    # Use the established importer to reject contaminated titles before corpus
    # replacement. The source title is never manufactured or translated here.
    row = dict(title=title, **{k: str(v) for k, v in fields.items() if v})
    validate_pub({"id": "testID0", **importer.convert(row)})
    return row


def doi_value(value):
    doi = text(value).lower().removeprefix("https://doi.org/")
    if not DOI.fullmatch(doi):
        raise ValueError("invalid DOI")
    return doi


def crossref_record(item):
    doi = doi_value(item.get("DOI"))
    people = item.get("author") or []
    authors = join_authors(
        text(p.get("name")) or " ".join(filter(None, (text(p.get("given")), text(p.get("family")))))
        for p in people
    )
    year = ""
    for key in ("published", "published-print", "published-online", "issued"):
        parts = (item.get(key) or {}).get("date-parts") or []
        if parts and parts[0] and isinstance(parts[0][0], int):
            year = parts[0][0]
            break
    return normalized_record(single(item.get("title")), authors=authors, year=year,
                             language=text(item.get("language")), doi=doi,
                             url="https://doi.org/" + doi,
                             venue=single(item.get("container-title")),
                             kind=text(item.get("type")), sources="crossref",
                             source_ids="crossref:" + doi)


def datacite_record(item):
    attrs = item["attributes"]
    doi = doi_value(attrs.get("doi") or item.get("id"))
    titles = attrs.get("titles") or []
    title = next((t for t in titles if not t.get("titleType")), titles[0] if titles else {})
    authors = join_authors(text(a.get("name")) or " ".join(filter(None, (text(a.get("givenName")), text(a.get("familyName")))))
                           for a in attrs.get("creators", []))
    url = attrs.get("url") or ""
    if not valid_url(url):
        url = "https://doi.org/" + doi
    return normalized_record(title.get("title"), authors=authors, year=attrs.get("publicationYear"),
                             language=title.get("lang") or attrs.get("language"), doi=doi,
                             url=url, venue=text(attrs.get("publisher")),
                             kind=text((attrs.get("types") or {}).get("resourceTypeGeneral")),
                             sources="datacite", source_ids="datacite:" + doi)


def arxiv_identity(entry):
    url = entry.findtext(ATOM + "id", "")
    match = re.fullmatch(r"https?://(?:export\.)?arxiv\.org/abs/([\w.\-/]+?)(?:v\d+)?", url)
    if not match:
        raise ValueError("invalid arXiv identifier")
    return match.group(1)


def arxiv_record(entry):
    aid = arxiv_identity(entry)
    doi = entry.findtext(ARXIV + "doi", "")
    doi = doi_value(doi) if doi else ""
    return normalized_record(entry.findtext(ATOM + "title", ""),
                             authors=join_authors(a.findtext(ATOM + "name", "") for a in entry.findall(ATOM + "author")),
                             year=entry.findtext(ATOM + "published", "")[:4],
                             doi=doi, arxiv=aid, url="https://arxiv.org/abs/" + aid,
                             kind="preprint", sources="arxiv", source_ids="arxiv:" + aid)


@dataclass
class Result:
    source: str
    query: str
    expected: int | None = None
    latest_expected: int | None = None
    raw_count: int = 0
    pages: int = 0
    duplicates: int = 0
    rejected: int = 0
    invalid: int = 0
    entries: list = field(default_factory=list)
    seen: set = field(default_factory=set)
    error: str = ""

    def process(self, items, identifier, converter):
        self.raw_count += len(items)
        self.pages += 1
        for item in items:
            try:
                key = identifier(item)
                if key in self.seen:
                    self.duplicates += 1
                    continue
                self.seen.add(key)
                row = converter(item)
                if row is None:
                    self.rejected += 1
                else:
                    self.entries.append(row)
            except (ValueError, KeyError, TypeError, AttributeError):
                self.invalid += 1

    def audit(self):
        complete = (not self.error and self.expected is not None
                    and self.latest_expected == self.expected
                    and self.expected == len(self.seen) and not self.invalid and not self.duplicates)
        data = dict(source=self.source, query=self.query, status="complete" if complete else "partial",
                    retrieved=len(self.seen), raw_count=self.raw_count, pages=self.pages,
                    accepted=len(self.entries), title_filtered=self.rejected, invalid=self.invalid,
                    duplicates=self.duplicates, updated=datetime.now(timezone.utc).isoformat())
        if self.expected is not None:
            data.update(expected=self.expected, last_expected=self.latest_expected)
        if not complete:
            data["error"] = self.error or "coverage changed, duplicate pages, or invalid source records"
        return data


def crossref(term, start, end, cap, fetch=get):
    # Crossref date filters are inclusive: a date-only range covers both
    # entire boundary days. The /works select list does not support language
    # (HTTP 400 select-not-available). Missing language remains unknown.
    # https://www.crossref.org/documentation/retrieve-metadata/rest-api/rest-api-filters/
    params = {"query.title": term, "filter": f"from-created-date:{start.isoformat()},until-created-date:{end.isoformat()}",
              "rows": PAGE, "select": "DOI,title,author,published,issued,published-print,published-online,container-title,type"}
    r = Result("crossref", endpoint("api.crossref.org", "/works", **params))
    cursor = "*"
    try:
        for _ in range(cap):
            message = json.loads(fetch(r.query + "&" + urlencode({"cursor": cursor})))["message"]
            total = int(message["total-results"])
            if r.expected is None:
                r.expected = total
            r.latest_expected = total
            items = message["items"]
            before = len(r.seen)
            r.process(items, lambda item: doi_value(item.get("DOI")), crossref_record)
            if len(items) < PAGE or len(r.seen) >= total:
                break
            cursor = message.get("next-cursor")
            if not cursor or len(r.seen) == before:
                r.error = "missing cursor or repeated page"
                break
        else:
            r.error = f"page limit {cap}; use narrower dates"
    except (OSError, ValueError, KeyError, TypeError) as exc:
        r.error = f"provider error: HTTP {exc.code}" if isinstance(exc, HTTPError) else f"provider error: {type(exc).__name__}"
    return r


def datacite(start, end, cap, fetch=get):
    phrases = " OR ".join('"' + term + '"' for term in TERMS)
    query = f"titles.title:({phrases}) AND created:[{start}T00:00:00Z TO {end}T23:59:59Z]"
    url = endpoint("api.datacite.org", "/dois", query=query, **{"page[size]": PAGE, "page[cursor]": "1", "disable-facets": "true"})
    r = Result("datacite", url)
    try:
        for _ in range(cap):
            payload = json.loads(fetch(url))
            total = int(payload["meta"]["total"])
            if r.expected is None:
                r.expected = total
            r.latest_expected = total
            before = len(r.seen)
            r.process(payload["data"], lambda item: doi_value(item.get("id")), datacite_record)
            if len(r.seen) >= total:
                break
            url = (payload.get("links") or {}).get("next")
            if (not url or urlsplit(url).scheme != "https"
                    or urlsplit(url).hostname != "api.datacite.org"
                    or len(r.seen) == before):
                r.error = "missing/invalid next link or repeated page"
                break
        else:
            r.error = f"page limit {cap}; use narrower dates"
    except (OSError, ValueError, KeyError, TypeError) as exc:
        r.error = f"provider error: HTTP {exc.code}" if isinstance(exc, HTTPError) else f"provider error: {type(exc).__name__}"
    return r


def arxiv(start, end, cap, fetch=get):
    # arXiv query supports submittedDate UTC precision to the minute.
    query = "(" + " OR ".join(f'ti:"{term}"' for term in TERMS) + ") AND submittedDate:[" + start.strftime("%Y%m%d0000") + " TO " + end.strftime("%Y%m%d2359") + "]"
    params = dict(search_query=query, sortBy="submittedDate", sortOrder="ascending", max_results=PAGE)
    r = Result("arxiv", endpoint("export.arxiv.org", "/api/query", **params))
    try:
        for i in range(cap):
            root = ET.fromstring(fetch(r.query + "&" + urlencode({"start": i * PAGE}), delay=3.0))
            total = int(root.findtext(OS + "totalResults", ""))
            if r.expected is None:
                r.expected = total
            r.latest_expected = total
            before = len(r.seen)
            r.process(root.findall(ATOM + "entry"), arxiv_identity, arxiv_record)
            if len(r.seen) >= total:
                break
            if len(r.seen) == before:
                r.error = "empty or repeated page"
                break
        else:
            r.error = f"page limit {cap}; use narrower dates"
    except (OSError, ValueError, ET.ParseError, KeyError, TypeError) as exc:
        r.error = f"provider error: HTTP {exc.code}" if isinstance(exc, HTTPError) else f"provider error: {type(exc).__name__}"
    return r


def discover(start, end, cap, providers, fetch=get):
    results = []
    if "arxiv" in providers:
        results.append(arxiv(start, end, cap, fetch))
    if "datacite" in providers:
        results.append(datacite(start, end, cap, fetch))
    if "crossref" in providers:
        for term in TERMS:
            results.append(crossref(term, start, end, cap, fetch))
    return results


def write_input(path, results):
    # Distinct provider records can share a DOI; retain both source IDs through
    # the established importer, not a local title-only deduplication pass.
    seen = set()
    with path.open("w", encoding="utf-8-sig", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=FIELDS, delimiter=";")
        writer.writeheader()
        for result in results:
            for row in result.entries:
                key = row["source_ids"]
                if key not in seen:
                    seen.add(key)
                    writer.writerow(row)
    return len(seen)


def import_results(data, results, summary):
    audit = [r.audit() for r in results]
    summary.write_text("\n".join(compact(row) for row in audit) + "\n", encoding="utf-8")
    with tempfile.TemporaryDirectory(prefix="bibliography-discovery-") as directory:
        tmp = Path(directory)
        csv_path = tmp / "metadata.csv"
        count = write_input(csv_path, results)
        if not count:
            return 0
        # The importer replaces the audit file, so preserve all prior records
        # and update only today's exact matching query keys.
        existing = {(r["source"], r["query"]): r for r in records(data / "search_audit.jsonl")}
        for row in audit:
            existing[row["source"], row["query"]] = row
        audit_path = tmp / "audit.jsonl"
        audit_path.write_text("".join(compact(r) + "\n" for r in existing.values()), encoding="utf-8")
        if audit_path.stat().st_size + 500 * len(audit) > HARD_BYTES:
            raise ValueError("search audit exceeds 300 KiB; partition it before importing")
        count_new = importer.import_csv(csv_path, data, audit=audit_path).get("new publications", 0)
        # Reuse the repository query-to-Atlas status matcher. The raw temporary
        # records contain IDs only, never provider abstracts. Count the *current*
        # ca values; discovery does not assert that new papers were reviewed.
        for i, result in enumerate(results):
            stem = tmp / f"query-{i}"
            stem.with_suffix(".json").write_text(compact({"source": result.source, "query": result.query}), encoding="utf-8")
            stem.with_suffix(".jsonl").write_text("".join(compact({"source": result.source, "id": key}) + "\n"
                                                          for key in sorted(result.seen)), encoding="utf-8")
        query_counts(audit, tmp, list(publications(data)))
        for row in audit:
            existing[row["source"], row["query"]] = row
        final = "".join(compact(row) + "\n" for row in existing.values())
        if len(final.encode("utf-8")) > HARD_BYTES:
            raise ValueError("search audit exceeds 300 KiB; partition it before importing")
        # Update only query audit after the validated metadata import.
        pending = data / "search_audit.discovery.tmp"
        pending.write_text(final, encoding="utf-8")
        pending.replace(data / "search_audit.jsonl")
        summary.write_text("".join(compact(row) + "\n" for row in audit), encoding="utf-8")
        return count_new


def parse_date(value):
    return date.fromisoformat(value)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    yesterday = datetime.now(timezone.utc).date() - timedelta(days=1)
    parser.add_argument("--start", type=parse_date)
    parser.add_argument("--end", type=parse_date, default=yesterday)
    parser.add_argument("--max-pages", type=int, default=10)
    parser.add_argument("--providers", nargs="+", choices=("crossref", "datacite", "arxiv"), default=("crossref", "datacite", "arxiv"))
    parser.add_argument("--data", type=Path, default=ROOT / "data")
    parser.add_argument("--summary", type=Path, required=True)
    args = parser.parse_args()
    if args.start is None:
        args.start = args.end - timedelta(days=39)
    if not args.start <= args.end <= yesterday or (args.end - args.start).days >= 93:
        parser.error("inclusive dates must end before today and span at most 93 days")
    if not 1 <= args.max_pages <= 25:
        parser.error("max-pages must be between 1 and 25")
    deadline = time.monotonic() + 600  # leave time for corpus validation and build
    def bounded_fetch(url, **kwargs):
        return get(url, deadline=deadline, **kwargs)
    results = discover(args.start, args.end, args.max_pages, args.providers, bounded_fetch)
    if not any(r.audit()["status"] == "complete" for r in results):
        args.summary.write_text("".join(compact(r.audit()) + "\n" for r in results), encoding="utf-8")
        raise SystemExit("No complete query; inspect summary before opening any review PR")
    added = import_results(args.data, results, args.summary)
    for result in results:
        a = result.audit()
        print(f"{a['source']}: {a['status']}; {a['retrieved']}/{a.get('expected', '?')} distinct, {a['accepted']} accepted, {a['pages']} pages")
    print(f"New publications: {added}")


if __name__ == "__main__":
    main()

