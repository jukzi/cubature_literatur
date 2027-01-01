#!/usr/bin/env python3
"""Import the semicolon-delimited UTF-8 bibliography CSV, keeping stable IDs."""
import argparse
from collections import defaultdict, Counter
import csv
import html
import hashlib
import secrets
import re
import unicodedata
import string
import tempfile
from pathlib import Path
import shutil
from atlas_audit_data import copy_audit
from common import abstracts as abstract_records, dataset_paths, write_dataset, replace_dataset, HARD_BYTES, publications, publication_paths, write_publications, replace_publications, ROOT, DOI, CC, compact, records, validate_pub, validate_abstract, valid_url, identities, fallback_keys, unique_list, norm
from validate import validate
from normalize_titles import clean_title, normalize_record

ALPHABET = string.ascii_letters + string.digits
LANG = {"english":"en", "german":"de", "french":"fr", "russian":"ru", "japanese":"ja", "chinese":"zh", "spanish":"es", "italian":"it", "portuguese":"pt", "polish":"pl", "czech":"cs", "korean":"ko", "dutch":"nl", "dutch; flemish":"nl", "spanish; castilian":"es", "catalan; valencian":"ca", "romanian":"ro", "danish":"da", "bulgarian":"bg", "ukrainian":"uk", "catalan":"ca", "latin":"la", "undetermined":"und"}


def clean(value):
    return html.unescape((value or "").strip())


def split(value, separator=" | "):
    return unique_list(clean(x) for x in (value or "").split(separator))


def looks_english(title):
    words = set(norm(title).split())
    if not words:
        return False
    letters = [c for c in title if c.isalpha()]
    if not letters or sum("LATIN" not in unicodedata.name(c, "") for c in letters) > .12 * len(letters):
        return False
    foreign = {"der", "die", "das", "und", "für", "von", "zur", "zum", "mit", "über", "auf", "des", "une", "les", "le", "la", "du", "et", "pour", "sur", "dans", "avec", "aux", "formules", "numérique", "nicht", "deutsch", "delle", "della", "dell", "degli", "sulla", "sulle", "para", "del", "los", "las", "una", "una", "método", "métodos", "numérica", "numérico", "integración", "integração", "obliczania", "metody", "numeryczne", "formuły"}
    if words & foreign:
        return False
    functions = {"the", "and", "with", "for", "from", "using", "based", "some", "new", "are", "by", "an", "their", "its", "on", "of", "into", "between", "without", "via"}
    terms = {"numerical", "integration", "formulae", "formulas", "rules", "nodes", "weights", "functions", "approximation", "approximations", "construction", "computing", "methods", "multidimensional", "symmetric", "error", "adaptive", "convergence", "point", "points", "sphere", "triangle", "cubature", "quadrature", "integrals", "efficient", "accuracy", "weighted", "polynomial", "polynomials"}
    phrases = re.compile(r"\b(?:numerical integration|quadrature rules?|quadrature formulae?|quadrature formulas?|cubature rules?|cubature formulae?|cubature formulas?|gaussian quadrature|equal.weight quadrature|spherical designs?)\b", re.I)
    f, t = len(words & functions), len(words & terms)
    return bool(phrases.search(title)) or (f >= 2 and t >= 1) or (f >= 1 and t >= 2) or f >= 4


def eng_title(title, row, langs):
    # Explicit source language, alternate original + a genuinely English
    # source title in zbMATH, or explicitly bilingual J-STAGE metadata.
    given = clean(row.get("original_title"))
    sources = split(row.get("sources"))
    if given and norm(given) != norm(title):
        if "jstage" in sources:
            return title, "J-STAGE bilingual metadata"
        if "zbmath" in sources and looks_english(title):
            return title, "zbMATH translated-title metadata"
    if "en" in langs and set(langs) <= {"en", "und"}:
        return title, "source English-language metadata"
    if not langs and looks_english(title):
        return title, "source title, English inferred"
    return "", ""


def convert(row, translations=None):
    title = clean(row.get("title")) or clean(row.get("original_title"))
    if not title:
        raise ValueError("CSV record missing title")
    original = clean(row.get("original_title"))
    langs = unique_list(LANG.get(x.casefold(), x.casefold()) for x in split(row.get("language")))
    langs = [x for x in langs if x != "und"]
    english, provenance = eng_title(title, row, langs)
    if not english and translations:
        translated = translations.get(original or title)
        if translated:
            english, provenance = translated
    result = {}
    if english:
        result.update(t=english, tr=provenance)
    if original and norm(original) != norm(english):
        result["o"] = original
    elif not english or norm(title) != norm(english):
        result["o"] = title
    alts = split(row.get("alternative_titles"))
    if title != english and title != result.get("o"):
        alts.insert(0, title)
    alts = [x for x in unique_list(alts) if x not in {result.get("t"), result.get("o")}]
    year = clean(row.get("year"))
    if year and year.isdigit() and 1 <= int(year) <= 9999:
        result["y"] = int(year)
    authors = split(row.get("authors"), "; ")
    doi = unique_list(d.removeprefix("https://doi.org/").casefold() for d in split(row.get("doi")) if DOI.fullmatch(d.removeprefix("https://doi.org/")))
    urls = [u for u in split(row.get("url")) if valid_url(u)]
    arxiv = split(row.get("arxiv"))
    urls.extend(f"https://arxiv.org/abs/{v}" for v in arxiv if valid_url(f"https://arxiv.org/abs/{v}"))
    zbl = split(row.get("zbmath"))
    urls.extend(f"https://zbmath.org/?q=an:{v}" for v in zbl if valid_url(f"https://zbmath.org/?q=an:{v}"))
    ids = split(row.get("source_ids"))
    ids.extend(f"arxiv:{v}" for v in arxiv)
    # Data source labels are retained even if a legacy record lacks a source ID.
    # Do not use bare provider names as identities.
    for key, value in (("a",authors),("l",langs),("doi",doi),("u",unique_list(urls)),("kw",split(row.get("keywords"))),("msc",split(row.get("msc"))),("s",unique_list(ids)),("alt",alts)):
        if value:
            result[key] = value
    for key, field in (("j","venue"),("k","kind")):
        if clean(row.get(field)):
            result[key] = clean(row.get(field))
    return normalize_record(result)


def abstract_for(row, rid, licenses=None):
    text = row.get("abstract") or ""
    if not text:
        return None, "no abstract"
    source = clean(row.get("abstract_source"))
    license_value = clean(row.get("abstract_license"))
    if source == "arXiv API bibliographic metadata":
        license_value = "CC0-1.0"
    elif licenses:
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        for doi in split(row.get("doi")):
            evidence = licenses.get((doi.casefold(), source, digest))
            if evidence:
                license_value = evidence["license_url"]
                source += " · " + evidence["evidence_url"]
                break
    if not source or not CC.fullmatch(license_value):
        return None, "abstract lacks verified specific redistribution license"
    abstract = dict(id=rid, t=text, s=source, lic=license_value)
    language = clean(row.get("abstract_language"))
    if language:
        abstract["l"] = language
    return abstract, "licensed abstract"


def merge_record(old, new):
    for key, value in new.items():
        if isinstance(value, list):
            old[key] = unique_list([*old.get(key, []), *value])
        elif key not in old:
            old[key] = value
    # Preserve curated title and provenance; only fill English title if missing.
    if new.get("t") and not old.get("t"):
        old["t"], old["tr"] = new["t"], new["tr"]
    for key in ("t", "o"):
        if new.get(key) and new[key] not in {old.get("t"), old.get("o")}:
            old["alt"] = unique_list([*old.get("alt", []), new[key]])
    old.pop("q", None)
    return old


def import_csv(path, data, audit=None, license_map=None, translation_map=None):
    licenses = {}
    if license_map:
        for entry in records(license_map):
            if entry.get("verified") is True and CC.fullmatch(entry.get("license_url", "")) and valid_url(entry.get("evidence_url", "")):
                key = (entry["doi"].casefold(), entry["abstract_source"], entry["abstract_sha256"])
                licenses[key] = entry
    translations = {}
    if translation_map:
        for entry in records(translation_map):
            if entry.get("original") and entry.get("english") and entry.get("provenance"):
                key = clean(entry["original"])
                value = (clean(entry["english"]), clean(entry["provenance"]))
                if key in translations and translations[key] != value:
                    raise ValueError(f"Conflicting translations for {key!r}")
                translations[key] = value
    data = Path(data)
    data.mkdir(parents=True, exist_ok=True)
    pub_path = data
    abs_path = data
    pubs = {r["id"]: r for r in publications(pub_path)} if publication_paths(pub_path) else {}
    abstracts = {r["id"]: r for r in abstract_records(abs_path)} if dataset_paths(abs_path,"abstracts") else {}
    if publication_paths(pub_path) and dataset_paths(abs_path,"abstracts") and (data / "search_audit.jsonl").exists():
        validate(data)
    strong = {}
    weak = defaultdict(set)
    def index(r):
        rid = r["id"]
        for key in identities(r):
            if strong.setdefault(key, rid) != rid:
                raise ValueError(f"Conflicting stable identifier {key!r}; manual review required")
        for key in fallback_keys(r):
            weak[key].add(rid)
    for row in pubs.values():
        index(row)
    counts = Counter()
    with Path(path).open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file, delimiter=";")
        if "title" not in (reader.fieldnames or []):
            raise ValueError("CSV must have title header and semicolon delimiters")
        for number, raw in enumerate(reader, 2):
            try:
                new = convert(raw, translations)
                matches = {strong[k] for k in identities(new) if k in strong}
                if not matches:
                    candidates = set().union(*(weak[k] for k in fallback_keys(new)))
                    # Do not collapse different DOI-bearing editions solely by title.
                    doi = set(new.get("doi", []))
                    compatible = {rid for rid in candidates if not doi or not pubs[rid].get("doi") or doi.intersection(pubs[rid]["doi"])}
                    # If both records carry different strong source identities,
                    # keep them separate; same-title editions require review.
                    matches = {rid for rid in compatible if not tuple(identities(new)) or not tuple(identities(pubs[rid]))}
                    if compatible - matches:
                        counts["possible duplicates retained for review"] += 1
                if len(matches) > 1:
                    raise ValueError(f"ambiguous matches: {sorted(matches)}")
                if matches:
                    rid = matches.pop()
                    old = pubs[rid]
                    merge_record(old, new)
                    counts["matched existing"] += 1
                else:
                    rid = "".join(secrets.choice(ALPHABET) for _ in range(7))
                    while rid in pubs:
                        rid = "".join(secrets.choice(ALPHABET) for _ in range(7))
                    old = {"id":rid, **new}
                    pubs[rid] = old
                    counts["new publications"] += 1
                validate_pub(old)
                index(old)
                abstract, status = abstract_for(raw, rid, licenses)
                counts[status] += 1
                if abstract and rid not in abstracts:
                    validate_abstract(abstract)
                    abstracts[rid] = abstract
            except ValueError as error:
                raise ValueError(f"{path}:{number}: {error}") from error
    # Validate in a staging directory before replacing anything.
    with tempfile.TemporaryDirectory(prefix="import-", dir=data) as directory:
        tmp = Path(directory)
        write_publications(tmp, pubs.values(), data)
        write_dataset(tmp, abstracts.values(), "abstracts", data)
        audit_source = Path(audit) if audit else data / "search_audit.jsonl"
        prior_audit = {(r["source"],r["query"]):r for r in records(data / "search_audit.jsonl")} if (data / "search_audit.jsonl").exists() else {}
        numeric = {"expected", "last_expected", "retrieved", "raw_count", "pages"}
        with (tmp / "search_audit.jsonl").open("w", encoding="utf-8", newline="\n") as file:
            if audit_source.exists():
                if audit_source.suffix.lower() == ".csv":
                    with audit_source.open(encoding="utf-8-sig", newline="") as old:
                        query_rows = [{k:(int(v) if k in numeric and v.isdigit() else v) for k,v in row.items() if k and v not in (None, "")} for row in csv.DictReader(old,delimiter=";")]
                else:
                    query_rows = list(records(audit_source))
                for row in query_rows:
                    previous = prior_audit.get((row["source"], row["query"]))
                    if previous and all(previous.get(k)==row.get(k) for k in ("retrieved","updated","status")):
                        for k,v in previous.items():
                            if k.startswith("atlas_"):
                                row.setdefault(k,v)
                    file.write(compact(row)+"\n")
        copy_audit(tmp, data)
        for source in dataset_paths(data, "display_reviews"):
            (tmp / source.name).hardlink_to(source)
        if (data / "duplicate_aliases.jsonl").exists():
            shutil.copyfile(data / "duplicate_aliases.jsonl", tmp / "duplicate_aliases.jsonl")
        validate(tmp)
        replace_publications(tmp, data)
        replace_dataset(tmp,data,"abstracts")
        (tmp / "search_audit.jsonl").replace(data / "search_audit.jsonl")
    print(dict(counts), f"total={len(pubs):,}, abstracts={len(abstracts):,}")
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    parser.add_argument("--data", type=Path, default=ROOT / "data")
    parser.add_argument("--audit", type=Path)
    parser.add_argument("--license-map", type=Path, help="verified exact abstract license evidence JSONL")
    parser.add_argument("--translation-map", type=Path, help="reviewed original/english/provenance JSONL")
    args = parser.parse_args()
    import_csv(args.csv, args.data, args.audit, args.license_map, args.translation_map)


if __name__ == "__main__":
    main()
