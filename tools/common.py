"""Shared, dependency-free bibliography validation and identity helpers."""
from __future__ import annotations
import json
from pathlib import Path
import re
import unicodedata
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
ID = re.compile(r"[A-Za-z0-9]{1,32}\Z")
TEX_DOCUMENT = re.compile(r"\\documentclass(?:\[|\s*\{)|\\usepackage\{amsmath\}.*\\begin\{document", re.S)
DOI = re.compile(r"10\.\d{4,9}/[^\s]+\Z", re.I)
PUB_KEYS = {"id", "t", "o", "a", "y", "l", "tr", "j", "doi", "u", "k", "kw", "msc", "s", "alt", "ca"}
# Match the visible table: identity, English title, year, authors, source,
# original title, then auxiliary metadata. Unknown optional keys are omitted.
PUB_ORDER = ("id", "t", "y", "a", "j", "doi", "u", "o", "l", "tr", "k", "kw", "msc", "s", "alt", "ca")
ABS_ORDER = ("id", "t", "l", "s", "lic")
ABS_KEYS = {"id", "t", "l", "s", "lic"}
CA_STATES = {"used", "reviewed", "listed"}
LIST_KEYS = {"a", "l", "doi", "u", "kw", "msc", "s", "alt"}
CC = re.compile(r"(?:https://creativecommons\.org/(?:licenses/(?:by|by-sa|by-nd|by-nc|by-nc-sa|by-nc-nd)/[1-4]\.\d(?:/[a-zA-Z-]+)?|publicdomain/zero/1\.0)/?|CC0-1\.0|CC-BY(?:-SA|-NC-SA|-NC-ND|-NC|-ND)?-[1-4]\.\d)\Z", re.I)


def compact(record):
    return json.dumps(record, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def ordered_record(row, stem):
    order = PUB_ORDER if stem == "publications" else ABS_ORDER if stem == "abstracts" else ()
    result = {key: row[key] for key in order if key in row}
    result.update((key, row[key]) for key in row if key not in result and not (stem == "publications" and key == "q"))
    return result


def no_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON field {key!r}")
        result[key] = value
    return result


def records(path):
    with Path(path).open(encoding="utf-8-sig") as file:
        for number, line in enumerate(file, 1):
            if not line.strip():
                continue
            try:
                value = json.loads(line, object_pairs_hook=no_duplicate_keys)
                if not isinstance(value, dict):
                    raise ValueError("a line must contain one object")
                yield value
            except (ValueError, TypeError) as error:
                raise ValueError(f"{path}:{number}: {error}") from error


def valid_url(url):
    if not isinstance(url, str) or any(c.isspace() or ord(c) < 32 for c in url):
        return False
    try:
        parsed = urlsplit(url)
        return parsed.scheme in {"https", "http"} and bool(parsed.hostname) and not parsed.username and not parsed.password and "\\" not in url
    except ValueError:
        return False


def nonempty(value):
    return isinstance(value, str) and bool(value.strip()) and not any(ord(c) < 32 and c not in "\r\n\t" for c in value)


def unique_list(items):
    return list(dict.fromkeys(x for x in items if x))


def require(ok, message):
    if not ok:
        raise ValueError(message)


def validate_pub(row):
    rid = row.get("id", "?")
    require(isinstance(rid, str) and bool(ID.fullmatch(rid)), f"invalid publication ID {rid!r}")
    require(not (set(row) - PUB_KEYS), f"{rid}: unknown fields {set(row) - PUB_KEYS}")
    require(nonempty(row.get("t")) or nonempty(row.get("o")), f"{rid}: missing title")
    require("ca" not in row or row.get("ca") in CA_STATES, f"{rid}: invalid Cubature Atlas status")
    require(not row.get("tr") or bool(row.get("t")), f"{rid}: translation provenance without English title")
    require(not row.get("t") or nonempty(row.get("tr")), f"{rid}: missing English-title provenance")
    for key, value in row.items():
        if key in LIST_KEYS:
            require(isinstance(value, list) and bool(value) and all(nonempty(x) for x in value) and len(value) == len(set(value)), f"{rid}: invalid {key} list")
        elif key == "y":
            require(type(value) is int and 1 <= value <= 9999, f"{rid}: invalid year")
        else:
            require(nonempty(value), f"{rid}: empty/invalid {key}")
    for title in [row.get("t", ""), row.get("o", ""), *row.get("alt", [])]:
        require(not TEX_DOCUMENT.search(title), f"{rid}: full LaTeX document template in title; retrieve clean publisher metadata")
    for value in row.get("doi", []):
        require(bool(DOI.fullmatch(value)), f"{rid}: invalid DOI {value!r}")
    for value in row.get("u", []):
        require(valid_url(value), f"{rid}: unsafe URL {value!r}")
    return row


def validate_abstract(row):
    rid = row.get("id", "?")
    require(isinstance(rid, str) and bool(ID.fullmatch(rid)), f"invalid abstract ID {rid!r}")
    require(set(row) <= ABS_KEYS, f"{rid}: unknown abstract fields {set(row) - ABS_KEYS}")
    require(all(nonempty(row.get(key)) for key in ("t", "s", "lic")), f"{rid}: abstract text, source and license required")
    require(all(nonempty(v) for v in row.values()), f"{rid}: invalid abstract value")
    require(bool(CC.fullmatch(row["lic"])), f"{rid}: abstract requires explicit CC license")
    return row


def norm(value):
    return " ".join(re.findall(r"\w+", unicodedata.normalize("NFKC", value).casefold(), re.UNICODE))


def identities(row):
    """Strong IDs independent of spelling of publisher URLs."""
    for doi in row.get("doi", []):
        yield "doi", doi.casefold()
    for identifier in row.get("s", []):
        yield "source", identifier


def fallback_keys(row):
    if not row.get("a") or not row.get("y"):
        return
    authors = tuple(norm(x) for x in row["a"])
    for title in unique_list([row.get("t"), row.get("o"), *row.get("alt", [])]):
        yield norm(title), row["y"], authors


# Sequential file numbers deliberately have no connection with publication IDs.
SOFT_BYTES = 250 * 1024
HARD_BYTES = 300 * 1024
LONG_LINE_BYTES = 4096


def shard_name(stem, number):
    return f"{stem}-{number:06d}.jsonl"


def dataset_paths(path, stem):
    path = Path(path)
    if path.is_file():
        return (path,)
    legacy = path / f"{stem}.jsonl"
    numbered = sorted(path.glob(f"{stem}-*.jsonl"))
    if numbered:
        require(not legacy.exists(), f"mixed legacy and sharded {stem}")
        require(all(p.name == shard_name(stem, i) for i, p in enumerate(numbered, 1)),
                f"missing or invalid {stem} shard number")
        return tuple(numbered)
    return (legacy,) if legacy.exists() else ()


def dataset_records(path, stem):
    paths = dataset_paths(path, stem)
    require(bool(paths), f"no {stem} files in {path}")
    for source in paths:
        if re.fullmatch(rf"{stem}-[0-9]{{6}}\.jsonl", source.name):
            require(source.stat().st_size <= HARD_BYTES, f"oversized shard: {source}")
            with source.open("rb") as f:
                require(sum(len(line.rstrip(b'\r\n')) > LONG_LINE_BYTES for line in f) <= 1,
                        f"more than one long line in {source}")
        yield from records(source)


def publication_paths(path):
    return dataset_paths(path, "publications")


def publications(path):
    return dataset_records(path, "publications")


def abstracts(path):
    return dataset_records(path, "abstracts")


def duplicate_aliases(path):
    """Explicit, evidence-backed aliases only; no heuristic row suppression."""
    alias_file = Path(path) / "duplicate_aliases.jsonl"
    if not alias_file.exists():
        return {}
    require(alias_file.stat().st_size <= HARD_BYTES, "duplicate alias audit exceeds shard limit")
    aliases = {}
    for entry in records(alias_file):
        require(set(entry) == {"alias", "canonical", "reason", "evidence"}, "invalid duplicate alias audit fields")
        alias, canonical = entry["alias"], entry["canonical"]
        require(isinstance(alias, str) and ID.fullmatch(alias) and isinstance(canonical, str) and ID.fullmatch(canonical)
                and alias != canonical and alias not in aliases, "invalid or repeated duplicate alias")
        require(nonempty(entry["reason"]) and nonempty(entry["evidence"]), "missing duplicate evidence")
        aliases[alias] = canonical
    require(not (set(aliases) & set(aliases.values())), "duplicate aliases must point directly to canonical IDs")
    return aliases


def display_reviews(path):
    """Apply reviewed scope and related-work decisions only to the viewer."""
    ledger = Path(path) / "display_reviews.jsonl"
    excluded = set()
    grouped = {}
    if ledger.exists():
        require(ledger.stat().st_size <= HARD_BYTES, "display reviews exceed shard limit")
        for entry in records(ledger):
            rid = entry["id"]
            require(rid not in excluded and rid not in grouped, "duplicate display review")
            require(nonempty(entry.get("reason")), "missing display review reason")
            if entry.get("action") == "exclude":
                require("primary" not in entry, "exclusion cannot have a primary")
                excluded.add(rid)
            else:
                require(entry.get("action") == "group" and nonempty(entry.get("primary")), "invalid display group")
                grouped[rid] = entry["primary"]
    require(not (set(grouped.values()) & (excluded | set(grouped))), "display groups require visible primaries")
    return excluded, grouped


def alias_metadata(path, aliases):
    """Collect just the small number of verified alias source records."""
    extras = {}
    if aliases:
        for row in publications(path):
            if row["id"] in aliases:
                extras.setdefault(aliases[row["id"]], []).append(row)
    return extras


def display_publications(path, aliases, extras):
    """Consolidate only vetted aliases in the display, retaining raw data."""
    for row in publications(path):
        if row["id"] in aliases:
            continue
        if row["id"] in extras:
            others = extras[row["id"]]
            row = dict(row)
            for key in ("doi", "u", "s", "l"):
                values = unique_list([v for item in [row, *others] for v in item.get(key, [])])
                if values:
                    row[key] = values
            venues = unique_list([item.get("j") for item in [row, *others]])
            if venues:
                row["j"] = " · ".join(venues)
            row["aliases"] = [item["id"] for item in others]
        yield row


def write_dataset(path, rows, stem, existing=None):
    """Retain existing record locations; append new IDs, split only overflow.

    Existing shards may grow to HARD_BYTES. New/overflow shards are filled up
    to SOFT_BYTES, and at most one >4096-byte line per shard is permitted.
    IDs are never derived from file numbers and are never changed.
    """
    path = Path(path)
    old = dataset_paths(existing, stem) if existing is not None else ()
    owners = {}
    count = 0
    if old and old[0].name == shard_name(stem, 1):
        count = len(old)
        for i, source in enumerate(old, 1):
            for row in records(source):
                owners[row["id"]] = i
    buckets = {i: [] for i in range(1, count+1)}
    append = []
    for row in rows:
        number = owners.get(row["id"])
        line = (compact(ordered_record(row, stem)) + "\n").encode("utf-8")
        require(len(line) <= HARD_BYTES, f"{row['id']}: record exceeds {HARD_BYTES} bytes")
        if number is not None:
            buckets[number].append(line)
        else:
            append.append(line)
    def long(line):
        return len(line.rstrip(b"\r\n")) > LONG_LINE_BYTES
    overflow = []
    for i, lines in buckets.items():
        size = 0
        nlong = 0
        kept = []
        for line in lines:
            if size + len(line) > HARD_BYTES or nlong + long(line) > 1:
                overflow.append(line)
            else:
                kept.append(line); size += len(line); nlong += long(line)
        buckets[i] = kept
    if not count:
        count = 1
        buckets[count] = []
    size = sum(map(len, buckets[count]))
    nlong = sum(map(long, buckets[count]))
    for line in [*overflow, *append]:
        if (buckets[count] and size + len(line) > SOFT_BYTES) or nlong + long(line) > 1:
            count += 1
            buckets[count] = []
            size = nlong = 0
        buckets[count].append(line)
        size += len(line)
        nlong += long(line)
    for i, lines in buckets.items():
        (path / shard_name(stem, i)).write_bytes(b"".join(lines))


def write_publications(path, rows, existing=None):
    write_dataset(path, rows, "publications", existing)


def replace_dataset(staged, destination, stem):
    staged, destination = Path(staged), Path(destination)
    for source in dataset_paths(staged, stem):
        target = destination / source.name
        if target.exists() and source.read_bytes() == target.read_bytes():
            continue
        source.replace(target)
    (destination / f"{stem}.jsonl").unlink(missing_ok=True)


def replace_publications(staged, destination):
    replace_dataset(staged, destination, "publications")
