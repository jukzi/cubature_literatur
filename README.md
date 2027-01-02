# Quadrature and cubature bibliography

A growing multilingual bibliography of research on quadrature, cubature and numerical integration.

- **[Bibliography website](https://jukzi.github.io/cubature_literatur/)** — browse and search publications.
- **[Cubature Atlas](https://jukzi.github.io/cubature_atlas/)** — explore cubature formulas.

The complete bibliographic table is built into a single static `all.html`. The small `index.html` displays the newest dated records (newest year first, deterministic title/ID order) up to 1.8 MB uncompressed including CSS and JavaScript. Navigation in either direction carries the current search and year bounds in `q`, `from` and `to`. On narrow screens each title spans the row above the authors, year and Details button. The count line links to **Load all**, followed by the unlinked actual year range and uncompressed full HTML size `(Years first–last: size)`. The link opens the complete corpus, including undated records. There are exactly two HTML pages, both readable without JavaScript and searchable and sortable by clicking applicable column headings with JavaScript. No separate title/search index, pagination or framework is used. One Details button fetches source links, venue, original title (only when an English title is shown) and licensed abstracts together from content-addressed JSON blocks of at most 100,000 UTF-8 bytes. Each row uses one short numeric data-d index into the shared table-level block-ID list. The static table contains the English title when available, otherwise the original, plus authors and years. Search uses only static displayed titles, authors and years. Keywords, MSC codes, alternate titles, and DOI identifiers remain in the source dataset; no hidden search attribute is generated. Unloaded source details are not part of search or sorting. A full table necessarily has a larger download and rendering cost as the collection grows. Filtering hides the table body during computation and reveals all matches together. Use the filter immediately while the HTML is streaming; the count shows loaded versus expected publications and, when filtered, the current number of matches. A prematurely completed load reports an incomplete dataset. Sorting becomes available after loading completes.

## Data

Each line of `data/publications-000001.jsonl`, `publications-000002.jsonl`, and so on is one publication JSON object. Shard numbering is independent of the stable random IDs. Existing records stay in their files; new records append to the final shard until the soft cap of 250 KiB, then open a fresh shard. Edits may grow a shard to 300 KiB; only excess records move to newly numbered shards. We permit at most one line exceeding 4096 bytes per shard. GitHub code search excludes files over 350 KiB or with multiple lines longer than 4096 bytes, and may truncate long lines to 1024 characters: site search remains complete. Legacy single-file inputs remain readable for migration. The imported collection includes automatically discovered candidates: a search match does not establish relevance, correctness or global completeness. Unknown optional fields are omitted. Heuristic search classifications belong in the search audit rather than the publication records. `data/search_audit.jsonl` records the queries, source counts, fetch status, date and failures; an incomplete query is not represented as fully exhausted.

Publication fields have a fixed display-oriented order: `id,t,y,a,j,doi,u,o,l,tr,k,kw,msc,s,alt,ca`. Missing optional fields are omitted.

| Key | Meaning |
|---|---|
| `id` | Stable, case-sensitive random Base62 identifier (initially seven characters, collision-checked, not derived from title/DOI). |
| `t` | English title when available. |
| `tr` | Origin/provenance of the English title, including explicitly marked AI translations. |
| `o` | Original title, when different or English unavailable. |
| `a` | Author names as an array, preserving source order. |
| `y` | Year as integer. |
| `l` | Language codes (array). |
| `j` | Journal or publisher. |
| `doi` | DOI identifiers (array, since some source records describe multiple versions). |
| `u` | Source URLs, in addition to generated DOI links. |
| `k` | Publication type. |
| `kw`, `msc`, `alt` | Keywords, MSC codes and alternate source titles (arrays). |
| `s` | Provider-qualified source IDs (array). |
| `ca` | Cubature Atlas status: `used`, `reviewed`, or `listed`; absent means not yet classified against the Atlas. |

The similarly numbered `data/abstracts-000001.jsonl`, … files use `id`, `t` (abstract), optional `l` (abstract language), `s` (source and evidence) and `lic` (specific redistribution license). The text and license stay with the abstract. When an English title is unavailable, the original is displayed directly; the importer does not invent translations. English source titles and AI translations are filled progressively, starting with relevant and recent publications. Translation provenance is preserved in the JSONL field `tr` rather than repeated in each HTML row; the introduction notes that English titles may be AI translations. Direct DOI, publisher and archive links take precedence over discovery-service links; underlying source identifiers and URLs remain stored in JSONL; the website avoids duplicating suppressed intermediary URLs. Exact existing bilingual source metadata and an optional separately supplied translation map populate `t` and `tr`.

See `schema.json` and `tools/validate.py` for record and cross-record constraints. The Git repository keeps only source data and software; `dist/` is generated and ignored. Neither full-paper PDF files nor raw provider results are published.

The numbered `data/display_reviews-*.jsonl` files record scope and grouping decisions by stable ID. `exclude` hides an off-topic record from both tables. `group` displays related records under a visible `primary` with separate DOI links and original anchors. These records retain distinct identities in the source data. Each decision requires a reason.

The one-time AI-assisted review of snapshot `6c916d9` screened 121,882 source records. It combined multilingual title patterns with a local character n-gram classifier trained on candidate topics and mathematical examples. The classifier served as a consistency check on those candidates. Topic reasons are screening judgments, not independent human verification. Atlas records were protected. Related-work groups required matching normalized titles, author names and year plus supporting repository or journal metadata. Journal abbreviations were reconciled for AMS and JSTOR. The snapshot decisions are reversible by removing the corresponding review lines. No classifier runs on new imports or in the browser.

Verified duplicate publications are listed in `data/duplicate_aliases.jsonl` with a canonical ID and source evidence. The website merges only these explicit aliases, combining source links and preserving old fragment anchors. Raw records, distinct editions, licensed abstracts and provenance remain intact. Viewer counts refer to the displayed publications; source validation counts the underlying records.

## Cubature Atlas review tracking

The optional `ca` field and sequential `data/atlas_audit-000001.jsonl`, etc. track whether a publication is already used by the Cubature Atlas, explicitly tried/reviewed, or merely listed. The audit uses the same 250 KiB target / 300 KiB hard shard limit as publication metadata; existing numbered locations are retained, and the legacy single file remains readable until the next audit write. Identical evidence from different Atlas snapshots retains the latest complete item instead of accumulating history. The audit is keyed by the stable publication ID and records Atlas commit, literature/metadata evidence, matching method, family names and documented usage. `used` means cited/used by the Atlas in documentation, algorithms, counts or rule sources; it **does not** mean every node-and-weight table was inspected/imported. Only explicit `documented_rule_source` evidence identifies an already included source; `family_reference` alone is not proof of imported rules. `reviewed` is an explicit recorded try/review; record node-data review evidence before skipping future detailed article inspections. `listed` and absent records remain candidates for inspection.

Import detailed numerical-node review records by their stable publication IDs using:

```sh
python tools/import_atlas_reviews.py reviews.jsonl --dry-run
python tools/import_atlas_reviews.py reviews.jsonl
```

Each input needs `id`, a matching `title` or DOI, `status`, `sources` (URLs), and `checked_scope`. Review statuses are `already_used`, `nodes_found`, `no_nodes`, `inaccessible`, `not_relevant`, and `duplicate_pending`. Include the actual finding, rule IDs and blocker when known. A found candidate or an equivalent already-known rule is reviewed, not a confirmed new Atlas import. Only set `atlas_used: true` together with an explicit verified `atlas_source` URL in the Atlas repository when the publication itself is documented as used. Inaccessible and unresolved records retain their existing status (or remain unclassified); negative review evidence can also be recorded without changing the displayed corpus. Existing higher statuses are never downgraded. Source URLs and distinct review evidence are preserved; temporary candidate paths are not published.

Each `search_audit.jsonl` record describes a query, not an article. The `atlas_used`, `atlas_reviewed`, and `atlas_listed` counts refer to distinct current bibliography records among that query's recorded source IDs; `atlas_matched` and `atlas_scope` specify coverage and any raw/snapshot discrepancy. Counts are not interpreted as the total number of publications in a database. Refresh them from local raw query records and a fetched Atlas checkout:

```sh
python tools/audit_atlas.py --atlas-repo /path/to/cubature_atlas --ref origin/main --queries /path/to/raw/queries
```

Matching uses exact Atlas reference IDs, DOIs, normalized source URLs/arXiv identifiers, or conservative complete normalized title + publication year + author matching. Evidence is not manufactured for ambiguous cases; keep unmatched or merely cited entries open for later review. The importer preserves existing `ca` and associated review evidence. Its external `--audit` input still accepts semicolon UTF-8 CSV; it is converted to the repository's JSONL format. Re-run the audit after adding new literature or updating the raw query results.

## Adding or correcting records

The importer accepts semicolon-delimited UTF-8 CSV using the bibliography's `title`, `authors`, `year`, `original_title`, `alternative_titles`, `language`, `doi`, `arxiv`, `zbmath`, `url`, `venue`, `kind`, `msc`, `keywords`, `abstract`, `abstract_source`, `relevance`, `sources`, and `source_ids` headers (only `title` is mandatory in CSV). It generates random IDs only for new records; matching DOI/provider IDs preserve existing IDs and metadata. Exact title/year/author fallback applies if either record lacks strong IDs. Distinct strong identities with matching titles are retained for review rather than silently discarding an edition. Conflicting IDs abort import without replacing existing data. Title markup and embedded line breaks are normalized to one-line plain text while preserving mathematical notation. Provider-injected full LaTeX document templates must be replaced with complete verified publisher titles; `data/title_corrections.jsonl` records correction evidence, and validation rejects such scaffolds in publication titles. The importer merges additive metadata and preserves manually curated titles/translation provenance; edit the JSONL record directly for corrections to existing nonempty fields.

```sh
python tools/import.py /path/to/bibliography.csv --audit /path/to/query_audit.csv
python tools/validate.py
python -m unittest discover -s tests
node tests/test_search.js
python tools/build.py
python -m http.server 8000 --directory dist
```

Optional `--translation-map path.jsonl` accepts exact `original`, `english`, `provenance` objects. `--license-map path.jsonl` accepts verified rows keyed by DOI, `abstract_source`, exact SHA-256 of the UTF-8 original CSV abstract text, `license_url`, `evidence_url`, and `verified: true`; only exact matches with specific CC rights are imported. Alternatively a CSV may explicitly include `abstract_license` (specific CC URL/SPDX identifier), when verified from the original metadata. Missing or generic license claims are skipped and counted. arXiv descriptive API metadata (including abstracts) is explicitly CC0 under its [API terms](https://info.arxiv.org/help/api/tou.html); this does not extend to article full text. No external API requests are made by build/validate or by browser filters.

The Pages workflow validates, runs the tests, builds, and deploys a single sequential job. Set GitHub Pages source to **GitHub Actions**. Pull requests validate/build but never deploy. `--data`, `--out` and `--base-url` allow local staging. The output directory must be new or carry the generator marker; unrelated contents are not deleted. Each publication has a stable fragment URL `/all.html#id` independent of table ordering; the year cell contains plain text. Source language metadata remains in JSONL and is not included in the static table or search filters.

GitHub's file-size and Pages limits still apply. The schema supports growth but a future corpus exceeding these limits requires source file partitioning or different hosting, not silent truncation.

## Source attribution and licenses

The repository's [CC0 1.0 dedication](LICENSE) applies to original project material only where the project can lawfully dedicate it; it does not relicense third-party contributions. See [data/LICENSES.md](data/LICENSES.md) for source-specific terms and abstract licenses. In particular, [zbMATH Open API terms](https://static.zbmath.org/legal/api-terms-and-conditions.html) require CC BY-SA 4.0 attribution, and J-STAGE metadata is provided by JST. Further sources: [OpenAlex](https://openalex.org/), [Crossref](https://www.crossref.org/), [DataCite](https://datacite.org/), [Semantic Scholar](https://www.semanticscholar.org/), [CiNii](https://cir.nii.ac.jp/), [HAL](https://hal.science/), [OpenAIRE](https://www.openaire.eu/), and [Cubature Atlas](https://github.com/jukzi/cubature_atlas). Thank you to arXiv for use of its open access interoperability. See [LICENSE](LICENSE).

To enrich existing titles from an audited ID-keyed mapping without changing publication IDs, use `python tools/enrich_titles.py /path/to/title-map.jsonl`. Each mapping specifies `id`, `english`, optional exact `original`, and `provenance`. Source-title enrichment checks that the English text already appears among the publication's recorded source titles; AI translations must be explicitly identified as such. Existing English titles are preserved. Missing English fields remain explicitly marked as pending rather than guessed.

## Monthly source discovery

The **Discover bibliography sources** Action runs once per month (2nd day, 03:27 UTC) and can also be started under Actions → Run workflow on main. It searches three public metadata APIs: Crossref (newly deposited DOI metadata, not necessarily publication date), DataCite (DOI registration date), and arXiv (initial submission date). Title queries cover English and a selection of other languages; all pages of each date-bounded query are requested, with explicit per-query page/time/size guards. The default 40-day UTC lookback overlaps adjacent monthly runs. Manual runs can specify inclusive start and end dates (up to 93 days), provider, and page cap. A partial query is recorded as partial, never treated as exhausted; rerun narrow date ranges if the cap or provider failure prevented full retrieval. This is a reproducible candidate-discovery pass rather than a global completeness claim; provider coverage, query scope, and publication relevance still need review.

Local example (no API keys; network access required):

    python tools/discover.py --start 2026-10-01 --end 2026-10-31 --providers crossref datacite arxiv --summary /tmp/discovery-audit.jsonl

The Action uses the existing importer and validates IDs, metadata, licensed abstract preservation and schema. It adds only actual metadata deltas to a review PR; audit-only runs are reported in the Action summary and open no PR. Provider-specific audit entries contain the real endpoint/query, UTC date, known expected totals, unique and raw results, accepted/filtered/invalid counts, pages and partial status. The action never downloads article text, copies abstracts, guesses translations, or pushes to main. Existing source IDs, title provenance, IDs and Atlas review evidence are preserved; new records remain unclassified against the Atlas until tools/audit_atlas.py is run. Existing source terms remain applicable. A pending discovery PR blocks a second automated discovery PR; use the manual date inputs after review to catch up a skipped interval. The full validation/test/build runs sequentially before publishing the branch, and new PRs target main only.

### Optional English title translation

To fill missing English titles during each monthly or manual discovery, add a repository Actions secret named `GOOGLE_BROWSER_TRANSLATION_API_KEY` under **Settings → Secrets and variables → Actions → New repository secret**. Set its value to only the `x-goog-api-key` header value from the user-authorized Chrome browser translation API capture. Do not copy the full request, account cookies, access tokens, browser validation headers, or the key itself into Git, workflow files, or logs.

This optional integration sends only original publication title strings in batches of at most 30 to a fixed HTTPS endpoint (`translate-pa.googleapis.com/v1/translateHtml`). It is a browser service rather than a guaranteed supported Cloud Translation API, so it may fail or change. No alternative translation service is used. Already identified English titles and existing original titles/IDs are retained. The API result must have the expected count and valid plain-text title content; failed, unchanged, malformed or still non-English results remain untranslated for a future run. By default it attempts all eligible missing titles until the three-minute wall-clock budget, with no arbitrary title-count cap. Manual runs can optionally set a maximum title count (0 disables), and the CLI exposes the bounded time budget as well. Placeholder records are not sent, and no title is guessed. Translations are labeled `Chrome translation API` in the data. Missing/invalid secrets and service failures are reported without revealing authorization values; metadata discovery still proceeds. The secret is exposed only to this main-branch scheduled/manual translation step, not PR validation. Tests mock the service and do not make real translation requests.

GitHub setup: by default, the Action uses the built-in `GITHUB_TOKEN` (`contents: write`, `pull-requests: write`). Under Settings → Actions → General → Workflow permissions, enable **Allow GitHub Actions to create and approve pull requests** for this fallback. GitHub may require explicit maintainer approval for workflows on a PR created by the built-in token; validation also runs before creating the PR.

To run the normal PR workflows automatically, optionally add a repository Actions secret named `AUTO_SEARCH_TOKEN` (the same name as in Cubature Atlas, but configured separately in this repository). Prefer a [fine-grained personal access token](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/managing-your-personal-access-tokens) restricted to `jukzi/cubature_literatur`, with repository permissions **Contents: Read and write** and **Pull requests: Read and write**. No Workflows or administration write permission is needed for data-only commits. Set an expiry and rotate the token when necessary. Add it under Settings → Secrets and variables → Actions → New repository secret; do not put it in files or logs. An appropriately scoped GitHub App installation access token is also supported by GitHub; if using a GitHub App for recurring runs, generate its short-lived token at runtime instead of storing an expired installation token. App token generation is not configured by this workflow.

The optional token is used only for pushing the review branch and opening its PR, never for public metadata queries, checkout or read-only GitHub checks. If no secret exists, the fallback remains available. If a configured secret is invalid, the Action fails rather than silently switching credentials. It does **not** approve or merge PRs, regardless of credential. See [GitHub's GITHUB_TOKEN behavior](https://docs.github.com/en/actions/concepts/security/github_token). If PR creation fails after the branch has been pushed, the validated feature branch remains visible for manual review.

Provider API details: [Crossref REST API pagination](https://www.crossref.org/documentation/retrieve-metadata/rest-api/tips-for-using-the-crossref-rest-api/), [DataCite query syntax](https://support.datacite.org/docs/queries), [DataCite cursor pagination](https://support.datacite.org/docs/pagination), [arXiv API guide](https://info.arxiv.org/help/api/user-manual.html). No claim of global completeness is made.
