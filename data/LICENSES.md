# Rights and attribution for bibliography data

The project's root CC0 1.0 dedication applies only to original material for which the project can give that dedication. It does **not** override or relicense third-party data or publication rights.

- **zbMATH Open:** material derived from the [zbMATH Open API](https://static.zbmath.org/legal/api-terms-and-conditions.html) retains its **CC BY-SA 4.0** terms. Attribution is provided by the source IDs (`s`) on individual records and by the site footer. The derived bibliography database material to which these terms apply is distributed under CC BY-SA 4.0. Other rights remain with their holders.
- **arXiv:** descriptive API metadata, including abstracts, is made available under CC0 1.0 according to the [arXiv API Terms of Use](https://info.arxiv.org/help/api/tou.html). This does not license paper full text. Thank you to arXiv for use of its open access interoperability.
- **J-STAGE:** bibliographic metadata provided by JST; [J-STAGE WebAPI](https://www.jstage.jst.go.jp/static/pages/JstageServices/TAB3/-char/en), linked and credited on the site.
- **NUMDAM:** bibliographic metadata from the archive is available under its [use conditions](https://www.numdam.org/conditions/) (CC0 metadata). Source-item links and credits are retained; no article scans or full text are redistributed.
- **DML-CZ:** individually cited bibliographic metadata, credited to the [Czech Digital Mathematics Library](https://dml.cz/use). No bulk reproduction of its database, abstracts or full text.
- **Other sources:** OpenAlex, Crossref, DataCite, Semantic Scholar, HAL, CiNii Research, OpenAIRE and Cubature Atlas are credited in `s` and the website footer. Their applicable data and document rights remain in force; inclusion does not imply a new blanket license.
- **Abstracts:** each `abstracts.jsonl` record includes the original metadata provider (`s`), specific `lic` and, where verified by exact text match, a source evidence URL. The importer refuses generic "CC license indicated" claims without a verified specific license. It preserves the exact abstract text; no full articles or source PDFs are included. Author and publication attribution is provided through the linked publication record with the same `id`.
- **Translations:** English titles that are AI translations are labeled in `tr`. Source titles and translations from providers retain attribution.

See `search_audit.jsonl` for provenance and coverage of searches and the individual bibliographic record for source identifiers.
