"""Translation tests always mock the transport; no service credentials required."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from common import publications, write_publications
import translate_titles as tr

TEST_KEY = "test-key-not-a-real-credential-000000000"


class TranslationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.data = Path(self.temp.name)
        self.abstract = self.data / "abstracts-000001.jsonl"
        self.abstract.write_text("unchanged fixture\n")

    def tearDown(self):
        self.temp.cleanup()

    def fixture(self, rows):
        write_publications(self.data, rows)
        return {r["id"]: r for r in publications(self.data)}

    def rows(self):
        return {r["id"]: r for r in publications(self.data)}

    def test_api_missing_key_and_existing_english(self):
        before = self.fixture([
            {"id": "a", "o": "Quadrature formulae", "l": ["en"]},
            {"id": "b", "o": "数値積分法", "l": ["ja"]},
            {"id": "c", "t": "Known title", "tr": "source English", "o": "原文"},
            {"id": "d", "o": "Open Research Online", "l": ["en"]},
            {"id": "e", "o": "Formules de quadrature", "alt": ["Quadrature formulas on triangles"], "l": ["en", "fr"]},
        ])
        transport = Mock(side_effect=AssertionError("network not allowed in tests"))
        result = tr.run(self.data, "", transport=transport)
        transport.assert_not_called()
        after = self.rows()
        self.assertEqual(result["source_english"], 2)
        self.assertEqual(result["api_missing_key"], 1)
        self.assertEqual(after["a"]["t"], "Quadrature formulae")
        self.assertEqual(after["e"]["t"], "Quadrature formulas on triangles")
        self.assertEqual(after["a"]["o"], before["a"]["o"])
        self.assertEqual(after["e"]["alt"], before["e"]["alt"])
        self.assertEqual(after["b"], before["b"])
        self.assertEqual(after["c"], before["c"])
        self.assertEqual(after["d"], before["d"])
        self.assertEqual(self.abstract.read_text(), "unchanged fixture\n")

    def test_batch_result_count_and_original_fields(self):
        before = self.fixture([
            {"id": "a", "o": "Кубатурная формула степени 5", "l": ["ru"], "y": 2025, "a": ["А. Автор"]},
            {"id": "b", "o": "Формула степени 7", "l": ["ru"], "y": 2024, "doi": ["10.1234/abc"]},
        ])
        transport = Mock(return_value=[["Cubature formula of degree 5", "Quadrature &amp; formula of degree 7"]])
        result = tr.run(self.data, TEST_KEY, transport=transport)
        self.assertEqual(result["api_translated"], 2)
        self.assertEqual(transport.call_args.args[:3],
                         ([before["a"]["o"], before["b"]["o"]], "ru", TEST_KEY))
        for rid, title in [("a", "Cubature formula of degree 5"), ("b", "Quadrature & formula of degree 7")]:
            self.assertEqual(self.rows()[rid], {**before[rid], "t": title, "tr": tr.PROVENANCE})

    def test_wrong_count_or_non_string_rejects_entire_batch(self):
        before = self.fixture([{"id": "a", "o": "数値積分法"},
                               {"id": "b", "o": "立方体の求積法"}])
        for response in ([["Numerical integration"]],
                         [["Numerical integration", None]],
                         {"error": "unexpected shape"}):
            result = tr.run(self.data, TEST_KEY, transport=Mock(return_value=response))
            self.assertEqual(result["status"], "partial")
            self.assertEqual(result["api_failure"], 1)
            self.assertEqual(result["enriched"], 0)
            self.assertEqual(self.rows(), before)

    def test_api_error_caught_and_retry_possible(self):
        before = self.fixture([{"id": "a", "o": "Методы интегрирования", "l": ["ru"]}])
        for exc in (URLError("not available"),
                    HTTPError(tr.ENDPOINT, 429, "rate limited", {}, None),
                    TimeoutError("request timeout"),
                    RuntimeError("unexpected provider failure")):
            transport = Mock(side_effect=exc)
            result = tr.run(self.data, TEST_KEY, transport=transport)
            self.assertEqual(result["status"], "partial")
            self.assertEqual(result["enriched"], 0)
            self.assertEqual(self.rows(), before)
        result = tr.run(self.data, TEST_KEY, transport=Mock(return_value=[["Integration methods"]]))
        self.assertEqual(result["enriched"], 1)

    def test_individual_rejected_results(self):
        before = self.fixture([
            {"id": "a", "o": "数値積分法"},
            {"id": "b", "o": "立方体の求積法 17"},
            {"id": "c", "o": "球体の積分法"},
            {"id": "d", "o": "台形公式の誤差"},
        ])
        transport = Mock(return_value=[["数値積分法", "Cube cubature 71",
                                      "Integration over the ball 積分", "Error of the trapezoidal rule"]])
        result = tr.run(self.data, TEST_KEY, transport=transport)
        self.assertEqual(result["api_rejected_title"], 3)
        after = self.rows()
        for rid in "abc":
            self.assertEqual(after[rid], before[rid])
        self.assertEqual(after["d"]["t"], "Error of the trapezoidal rule")

    def test_placeholder_math_and_bounded_selection(self):
        self.assertFalse(tr.genuine_title("PII: S0377-0427(02)00656-8"))
        self.assertFalse(tr.genuine_title("[title in Japanese]"))
        self.assertFalse(tr.genuine_title("Ocean Engineering", "Ocean Engineering"))
        self.assertFalse(tr.genuine_title("A GPU A D G A C L S"))
        self.assertFalse(tr.genuine_title("Using High-order"))
        self.assertTrue(tr.genuine_title("intégration,"))
        self.assertIsNone(tr.valid_translation("Formule $x^2$ de degré 3", "Formula of degree 3"))
        self.assertIsNone(tr.valid_translation("Formule pour θ", "Formula for theta"))
        self.assertIsNone(tr.valid_translation("数値積分法", "<script>arbitrary text</script>"))
        self.assertEqual(tr.valid_translation("Formule $x^2$ de degré 3", "Formula $x^2$ of degree 3"),
                         "Formula $x^2$ of degree 3")
        before = self.fixture([{"id": "a", "o": "数値積分法", "y": 2026},
                               {"id": "b", "o": "立方体求積法", "y": 2025}])
        transport = Mock(return_value=[["Numerical integration"]])
        result = tr.run(self.data, TEST_KEY, limit=1, transport=transport)
        self.assertEqual(result["eligible_selected"], 1)
        self.assertEqual(result["remaining"], 1)
        self.assertEqual(self.rows()["b"], before["b"])
        self.assertEqual(transport.call_args.args[1], "auto")

    def test_fixed_endpoint_only_key_no_redirect(self):
        response = Mock(status=200)
        response.read.return_value = b'[["Integration methods"]]'
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        opener = Mock()
        opener.open.return_value = response
        with patch.object(tr, "build_opener", return_value=opener) as factory:
            result = tr.translate_batch(["A < B & C"], "auto", TEST_KEY, 3)
        self.assertEqual(result, [["Integration methods"]])
        self.assertIsInstance(factory.call_args.args[0], tr.NoRedirect)
        request = opener.open.call_args.args[0]
        self.assertEqual(request.full_url, tr.ENDPOINT)
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual({k.lower() for k in request.headers},
                         {"content-type", "x-goog-api-key"})
        self.assertEqual(json.loads(request.data),
                         [[["A &lt; B &amp; C"], "auto", "en"], "te_lib", None, 1])
        self.assertEqual(opener.open.call_args.kwargs["timeout"], 3)
        self.assertIsNone(tr.NoRedirect().redirect_request(request, None, 302, "", {}, "https://other.invalid"))

    def test_disabled_invalid_secret_and_time_limit(self):
        before = self.fixture([{"id": "a", "o": "数値積分法"}])
        transport = Mock(side_effect=AssertionError("no API allowed"))
        self.assertEqual(tr.run(self.data, TEST_KEY, limit=0, transport=transport)["status"], "disabled")
        self.assertEqual(tr.run(self.data, "bad\nkey", transport=transport)["api_invalid_key_format"], 1)
        clock = Mock(side_effect=[0, 3])
        self.assertEqual(tr.run(self.data, TEST_KEY, seconds=2, transport=transport, clock=clock)["api_time_budget_exhausted"], 1)
        self.assertEqual(self.rows(), before)
        transport.assert_not_called()

    def test_default_attempts_more_than_500_titles(self):
        before = self.fixture([{"id": f"row{i}", "o": f"Formule de quadrature {i}", "l": ["fr"]}
                               for i in range(505)])
        transport = Mock(side_effect=lambda titles, *_: [[t.replace("Formule de quadrature", "Quadrature formula")
                                                         for t in titles]])
        result = tr.run(self.data, TEST_KEY, transport=transport, clock=lambda: 0)
        self.assertEqual(result["eligible_selected"], len(before))
        self.assertEqual(result["enriched"], len(before))
        self.assertEqual(result["remaining"], 0)
        self.assertTrue(all(len(call.args[0]) <= tr.MAX_BATCH for call in transport.call_args_list))

    def test_batch_size_and_utf8_limit(self):
        candidates = [{"id": str(i), "o": "数値積分法" * 100} for i in range(60)]
        groups = list(tr.batches(candidates))
        self.assertEqual(sum(len(g) for _, g in groups), len(candidates))
        for lang, group in groups:
            self.assertLessEqual(len(group), tr.MAX_BATCH)
            payload = json.dumps([[ [r["o"] for r in group], lang, "en"], "te_lib", None, 1], ensure_ascii=False).encode()
            self.assertLessEqual(len(payload), tr.MAX_BATCH_BYTES)


if __name__ == "__main__":
    unittest.main()
