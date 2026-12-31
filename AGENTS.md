# Bibliography maintenance

Read this file, `README.md`, `schema.json`, and `data/LICENSES.md` before changing data or code. This is the separate Cubature Literature bibliography, not the Cubature Atlas rule repository. Do not import numerical rules into the Atlas as part of bibliography work unless explicitly requested.

## Metadata and identity

- Preserve existing randomly assigned publication IDs across imports, corrections and file moves. New IDs are seven cryptographically random Base62 characters with uniqueness checked. Never derive identifiers from DOI, title, content hash or shard number.
- Keep one publication per JSONL line in sequential numbered files under `data/`; keep abstracts in separate similarly numbered files. Target 250 KiB per shard, hard maximum 300 KiB, at most one line over 4096 bytes. Append to the final shard until the target is exceeded; edits retain their original file unless it overflows. Do not renumber or repack existing shards wholesale. Guard audit files against growing beyond these limits too.
- Import exact bibliographic metadata from primary or authoritative records: title, authors, year, persistent identifiers, source URLs and provenance. Never guess missing metadata. Omit unknown optional fields; distinguish original titles, existing English titles and AI translations. Retain source IDs, title variants and explicit translation provenance. Correct a known error only with evidence.
- Check DOI, authoritative source IDs, normalized title/author/year and conflicting editions before merging. Never silently merge distinct source identities or drop uncertain/relevant entries; preserve existing records and IDs. Separate verified entries from candidates and unresolved duplicates. No destructive changes to records without a justified scoped correction.

## Research and reuse rights

- Maintain `data/search_audit.jsonl` with actual query, database/source, expected and retrieved counts, date, pages/status and blockers. Fetch all pages of bounded relevant queries, including multilingual queries. Do not mistake the first few ranked hits or a top-N sample for complete research; trace references and backward/forward citations and log unresolved sources. Never claim global completeness without evidence.
- Retain source/rights evidence; respect third-party dataset attribution and licenses. No redistribution of copyrighted articles or abstracts without a specific grant. Store abstract text, its source and verified license together; match license evidence to the exact abstract when available. Do not manufacture an abstract or infer a license from an open-access link.
- Preserve the per-publication `ca` status and corresponding `data/atlas_audit.jsonl` evidence between imports. Distinguish genuine Atlas usage, review and merely listed references; a citation or documented method is not evidence that numerical nodes were imported. Refresh query counts with `tools/audit_atlas.py` when extending the corpus. Preserve negative review results and evidence so future reviewers can avoid unnecessary repeated work.

## Website and CI

- Build the entire plain HTML table in `all.html` and a small `index.html` containing the newest dated records (at most 1.8 MB uncompressed), with prominent manual links labeled **Recent publications** and **All publications**. No automatic redirect. Keep both pages readable without JavaScript and search existing DOM rows with JS (no separate duplicate search index or pagination).
- The static table columns are English title, year, authors, linked source, original title. Where verified licensed abstracts exist, JS adds a link and fetches only the corresponding shared ~100 kB build-generated block on demand. Escape untrusted metadata as text; never inject untrusted HTML or JS.
- Run `python tools/validate.py`, `python -m unittest discover -s tests`, `node tests/test_search.js`, and `python tools/build.py` before requesting review. Keep generated HTML, output directories, temporary data and raw harvested data out of Git.
- Keep CI sequential; do not introduce parallel jobs. Make focused PRs; no merge commits, direct pushes to main or self-merges. Preserve the repository's existing license and applicable third-party rights.
