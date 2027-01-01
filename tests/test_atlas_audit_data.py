"""Regression tests for large, evidence-preserving Atlas audit ledgers."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from atlas_audit_data import read_atlas_audit, merge_audit, unique_evidence, stage_audit, replace_audit, copy_audit
from import_atlas_reviews import import_reviews
from common import compact, write_dataset, write_publications, dataset_paths, publications, HARD_BYTES
from validate import validate
from audit_atlas import run, keys


class AtlasAuditDataTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.data = self.root / "data"
        self.data.mkdir()
        self.stage = self.root / "stage"
        self.stage.mkdir()
        self.pubs = [{"id": f"Book{i:03}", "t": f"Paper {i}", "tr": "source"}
                     for i in range(6)]
        write_publications(self.data, self.pubs)
        write_dataset(self.data, [], "abstracts")
        (self.data / "search_audit.jsonl").write_text("")

    def tearDown(self):
        self.temp.cleanup()

    def test_exact_evidence_dedup_without_losing_same_commit_variants(self):
        old = {"source": "literature.md:1", "citation": "A", "atlas_commit": "old"}
        new = {**old, "atlas_commit": "new"}
        distinct_same_commit = {**new, "status": "reviewed"}
        manual = {"source": "review", "review_status": "nodes_found", "checked_scope": "numeric data"}
        self.assertEqual(unique_evidence([new, old, distinct_same_commit, manual, manual]),
                         [new, distinct_same_commit, manual])
        self.assertEqual(unique_evidence([new, manual]), [new, manual])

    def test_status_never_downgraded_and_manual_evidence_retained(self):
        rows = [dict(id="Book000", ca="reviewed"), dict(id="Book001")]
        strong = {"id": "Book000", "ca": "used", "evidence": [{"source": "old"}]}
        old = {"Book000": strong, "Book001": {"id": "Book001", "evidence": [{"review_status": "inaccessible"}]}}
        fresh = {"Book000": {"id": "Book000", "ca": "listed", "evidence": [{"source": "new"}]}}
        merged = merge_audit(rows, old, fresh)
        self.assertEqual(rows[0]["ca"], "used")
        self.assertEqual(merged["Book000"]["evidence"], [{"source": "new"}, {"source": "old"}])
        self.assertNotIn("ca", merged["Book001"])
        self.assertNotIn("ca", rows[1])

    def test_legacy_to_sequential_shards_preserves_ids_and_sizes(self):
        old = [{"id": row["id"], "evidence": [{"review_status": "inaccessible", "checked_scope": "x"*60000}]}
               for row in self.pubs]
        legacy = self.data / "atlas_audit.jsonl"
        legacy.write_text("".join(compact(row)+"\n" for row in old))
        self.assertGreater(legacy.stat().st_size, HARD_BYTES)
        self.assertEqual(len(read_atlas_audit(self.data)), len(old))
        validate(self.data)  # Legacy oversized file remains readable until migration.
        stage_audit(self.stage, self.data, old)
        replace_audit(self.stage, self.data)
        self.assertFalse(legacy.exists())
        paths = dataset_paths(self.data, "atlas_audit")
        self.assertEqual(len(paths), len(old))  # max one >4096-byte line each
        self.assertTrue(all(path.stat().st_size <= HARD_BYTES for path in paths))
        self.assertEqual(list(read_atlas_audit(self.data).values()), old)
        validate(self.data)
        copy_audit(self.stage, self.data)
        self.assertEqual(read_atlas_audit(self.stage), read_atlas_audit(self.data))
        (self.stage / "atlas_audit.jsonl").write_text("")
        with self.assertRaisesRegex(ValueError, "mixed legacy"):
            read_atlas_audit(self.stage)

    def test_staged_manual_review_is_idempotent_and_preserves_pending_status(self):
        rows = []
        for i, status in enumerate(("already_used", "nodes_found", "no_nodes", "inaccessible", "duplicate_pending", "not_relevant")):
            rows.append(dict(id=self.pubs[i]["id"], title=self.pubs[i]["t"], status=status,
                             sources=["https://example.org/article"], checked_scope="Reviewed scope",
                             rules=[{"id": "CA-T2-04-6-PI-XG", "local_path": "/tmp/private/file"}]
                             if i < 2 else [], blocker="Not published" if i==3 else None))
        rows[0].update(atlas_used=True, atlas_source="https://github.com/jukzi/cubature_atlas/blob/main/literature.md")
        review = self.root / "review.jsonl"
        review.write_text("".join(compact(row)+"\n" for row in rows))
        import_reviews(self.data, [review], dry_run=True)
        self.assertEqual(read_atlas_audit(self.data), {})
        self.assertTrue(all("ca" not in row for row in publications(self.data)))
        import_reviews(self.data, [review])
        audit = read_atlas_audit(self.data)
        self.assertEqual(audit["Book000"]["ca"], "used")
        self.assertEqual(audit["Book001"]["ca"], "reviewed")
        self.assertEqual(audit["Book002"]["ca"], "reviewed")
        for i in range(3, 6):
            self.assertNotIn("ca", audit[f"Book{i:03}"])
        self.assertNotIn("local_path", audit["Book001"]["evidence"][0]["rules"][0])
        import_reviews(self.data, [review])
        self.assertEqual(read_atlas_audit(self.data), audit)
        validate(self.data)

    def test_automatic_snapshot_refresh_does_not_accumulate_duplicate_evidence(self):
        self.pubs[0]["doi"] = ["10.1234/abc"]
        write_publications(self.data, self.pubs, existing=self.data)
        entry = dict(citation="Example: Paper 0. (2000)", years=["2000"],
                     keys=keys("https://doi.org/10.1234/abc"),
                     source="content/references.json", status="used",
                     families=["example"], usage="family_reference",
                     url="https://doi.org/10.1234/abc")
        for sha in ("old", "new"):
            with patch("audit_atlas.atlas_entries", return_value=(sha, [entry])):
                run(self.data, self.root, "HEAD", None)
        ledger = read_atlas_audit(self.data)
        self.assertEqual(len(ledger["Book000"]["evidence"]), 1)
        self.assertEqual(ledger["Book000"]["evidence"][0]["atlas_commit"], "new")
        # A distinct item in a later snapshot must not be discarded.
        changed = {**entry, "citation": "Example: Paper 0, corrected reference. (2000)"}
        with patch("audit_atlas.atlas_entries", return_value=("latest", [changed])):
            run(self.data, self.root, "HEAD", None)
        ledger = read_atlas_audit(self.data)
        self.assertEqual(len(ledger["Book000"]["evidence"]), 2)
        self.assertEqual(ledger["Book000"]["ca"], "used")
        self.assertEqual(ledger["Book000"]["evidence"][1]["atlas_commit"], "new")
        validate(self.data)

    def test_equivalent_rule_is_reviewed_not_used(self):
        review = self.root / "review.jsonl"
        row = dict(id="Book000", title="Paper 0", status="already_used",
                   checked_scope="Same construction from different publication",
                   sources=["https://example.org"], existing=["rules/literature/CA-T2-04-6-PI-XG.json"])
        review.write_text(compact(row)+"\n")
        import_reviews(self.data, [review])
        self.assertEqual(read_atlas_audit(self.data)["Book000"]["ca"], "reviewed")
        row["atlas_used"] = True
        review.write_text(compact(row)+"\n")
        with self.assertRaisesRegex(ValueError, "explicit verified Atlas source"):
            import_reviews(self.data, [review])
        self.assertEqual(read_atlas_audit(self.data)["Book000"]["ca"], "reviewed")

    def test_review_wrong_publication_fails_without_writes(self):
        review = self.root / "review.jsonl"
        review.write_text(compact(dict(id="Book000", title="Not Paper 0", status="nodes_found",
                                       checked_scope="Scope", sources=["https://example.org"]))+"\n")
        with self.assertRaisesRegex(ValueError, "does not match"):
            import_reviews(self.data, [review])
        self.assertEqual(read_atlas_audit(self.data), {})


if __name__ == "__main__":
    unittest.main()
