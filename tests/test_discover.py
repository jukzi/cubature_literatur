from datetime import date
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import sys
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import discover
from common import publications, records
from validate import validate

START, END = date(2026, 9, 1), date(2026, 9, 2)


def cross_item(index, title=None):
    return {"DOI": f"10.1234/c{index}", "title": [title or f"Quadrature formula {index}"],
            "author": [{"given": "Ada", "family": "Example"}],
            "issued": {"date-parts": [[2026, 9, 1]]}, "language": "en",
            "container-title": ["Journal"], "abstract": "Must not import"}


def datacite_item(index):
    return {"id": f"10.1234/d{index}", "attributes": {"doi": f"10.1234/d{index}",
            "titles": [{"title": f"Кубатурные формулы {index}", "lang": "ru"}],
            "creators": [{"name": "Иванова А."}], "publicationYear": 2026,
            "descriptions": [{"description": "Never store this abstract"}]}}


def payload(obj):
    return json.dumps(obj).encode()


def atom(entries, total):
    entries = "".join(f"""
      <entry><id>http://arxiv.org/abs/{aid}v2</id><title>{title}</title>
        <published>2026-09-01T00:00:00Z</published><author><name>Test Author</name></author>
        <summary>Do not copy this abstract</summary>
      </entry>""" for aid, title in entries)
    return (f'<feed xmlns="http://www.w3.org/2005/Atom" xmlns:os="http://a9.com/-/spec/opensearch/1.1/">'
            f'<os:totalResults>{total}</os:totalResults>{entries}</feed>').encode()


class DiscoveryTests(unittest.TestCase):
    @patch.object(discover, "PAGE", 2)
    def test_crossref_follows_every_cursor_and_filters_title(self):
        requests = []
        def fetch(url):
            params = parse_qs(urlsplit(url).query)
            cursor = params["cursor"][0]
            self.assertEqual(params["filter"], ["from-created-date:2026-09-01,until-created-date:2026-09-02"])
            self.assertEqual(params["query.title"], ["quadrature formula"])
            self.assertEqual(params["rows"], ["2"])
            self.assertEqual(set(params["select"][0].split(",")),
                             {"DOI", "title", "author", "published", "issued",
                              "published-print", "published-online", "container-title", "type"})
            requests.append(cursor)
            items = [cross_item(1), cross_item(2, "Unrelated astrophysics")] if cursor == "*" else [cross_item(3)]
            return payload({"message": {"total-results": 3, "items": items, "next-cursor": "next"}})
        result = discover.crossref("quadrature formula", START, END, 5, fetch)
        self.assertEqual(requests, ["*", "next"])
        self.assertEqual(result.audit()["status"], "complete")
        self.assertEqual(result.audit()["retrieved"], 3)
        self.assertEqual(result.audit()["accepted"], 2)
        self.assertEqual(result.audit()["title_filtered"], 1)
        self.assertNotIn("abstract", result.entries[0])

    def test_crossref_single_day_inclusive_and_missing_language(self):
        def fetch(url):
            params = parse_qs(urlsplit(url).query)
            self.assertEqual(params["filter"], ["from-created-date:2026-09-01,until-created-date:2026-09-01"])
            item = cross_item(1)
            item.pop("language")
            return payload({"message": {"total-results": 1, "items": [item]}})
        result = discover.crossref("cubature", START, START, 2, fetch)
        self.assertEqual(result.audit()["status"], "complete")
        self.assertEqual(result.audit()["retrieved"], 1)
        self.assertNotIn("language", result.entries[0])

    def test_crossref_http_400_is_partial(self):
        def fetch(url):
            raise HTTPError(url, 400, "validation-failure", None, None)
        result = discover.crossref("cubature", START, END, 2, fetch)
        audit = result.audit()
        self.assertEqual(audit["status"], "partial")
        self.assertEqual(audit["retrieved"], 0)
        self.assertEqual(audit["pages"], 0)
        self.assertNotIn("expected", audit)
        self.assertEqual(audit["error"], "provider error: HTTP 400")

    @patch.object(discover, "PAGE", 2)
    def test_partial_when_page_cap_or_repeated_page(self):
        def fetch(url):
            return payload({"message": {"total-results": 3, "items": [cross_item(1), cross_item(2)], "next-cursor": "next"}})
        limited = discover.crossref("quadrature formula", START, END, 1, fetch)
        self.assertEqual(limited.audit()["status"], "partial")
        self.assertIn("page limit", limited.audit()["error"])
        repeated = discover.crossref("quadrature formula", START, END, 4, fetch)
        self.assertEqual(repeated.audit()["status"], "partial")
        self.assertIn("repeated page", repeated.audit()["error"])
        self.assertEqual(repeated.audit()["raw_count"], 4)
        self.assertEqual(repeated.audit()["retrieved"], 2)

    @patch.object(discover, "PAGE", 1)
    def test_datacite_next_link_and_foreign_title(self):
        next_url = "https://api.datacite.org/dois?page%5Bcursor%5D=abc"
        requests = []
        def fetch(url):
            requests.append(url)
            item = datacite_item(len(requests))
            return payload({"meta": {"total": 2}, "data": [item],
                            "links": {"next": next_url if len(requests) == 1 else None}})
        result = discover.datacite(START, END, 5, fetch)
        self.assertEqual(requests[-1], next_url)
        self.assertEqual(result.audit()["status"], "complete")
        converted = discover.importer.convert(result.entries[0])
        self.assertIn("o", converted)
        self.assertNotIn("t", converted)
        self.assertNotIn("descriptions", result.entries[0])

    @patch.object(discover, "PAGE", 1)
    def test_arxiv_pagination_delay_and_stable_versionless_identity(self):
        requests = []
        def fetch(url, delay):
            requests.append((url, delay))
            return atom([(f"2609.0000{len(requests)}", "Cubature on the sphere")], 2)
        result = discover.arxiv(START, END, 4, fetch)
        self.assertEqual(result.audit()["status"], "complete")
        self.assertEqual([parse_qs(urlsplit(u).query)["start"][0] for u, _ in requests], ["0", "1"])
        self.assertTrue(all(delay >= 3 for _, delay in requests))
        self.assertEqual(result.entries[0]["arxiv"], "2609.00001")
        self.assertNotIn("abstract", result.entries[0])

    def test_invalid_source_metadata_marks_partial(self):
        invalid = cross_item(9, "Quadrature \\documentclass{article}")
        r = discover.Result("crossref", "mock", expected=1, latest_expected=1)
        r.process([invalid], lambda i: i["DOI"], discover.crossref_record)
        self.assertEqual(r.audit()["status"], "partial")
        self.assertEqual(r.audit()["invalid"], 1)

    def test_provider_failure_logged(self):
        def fetch(url):
            raise OSError("network unavailable")
        result = discover.crossref("cubature", START, END, 3, fetch)
        self.assertEqual(result.audit()["status"], "partial")
        self.assertIn("OSError", result.audit()["error"])

    def test_import_preserves_ids_and_prior_audit(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            data = path / "data"
            data.mkdir()
            (data / "search_audit.jsonl").write_text('{"source":"existing","query":"old","status":"complete"}\n')
            row = discover.Result("crossref", "first", expected=1, latest_expected=1)
            row.process([cross_item(1)], lambda i: i["DOI"], discover.crossref_record)
            summary = path / "summary.jsonl"
            self.assertEqual(discover.import_results(data, [row], summary), 1)
            ids = [r["id"] for r in publications(data)]
            self.assertEqual(discover.import_results(data, [row], summary), 0)
            self.assertEqual([r["id"] for r in publications(data)], ids)
            self.assertEqual(validate(data), (1, 0))
            self.assertEqual({r["query"] for r in records(data / "search_audit.jsonl")}, {"old", "first"})
            self.assertEqual(list(records(summary))[0]["retrieved"], 1)

