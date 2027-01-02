#!/usr/bin/env python3
"""Optionally enrich missing English titles through the user-configured Chrome API.

The endpoint is fixed and receives only bounded batches of original titles.
Existing titles, originals, IDs, abstract files and attribution stay unchanged.
A provider failure never invents or overwrites a translation.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import importlib
import html
import json
import os
from pathlib import Path
import re
import tempfile
import time
import unicodedata
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from common import ROOT, TEX_DOCUMENT, compact, publications, validate_pub, write_publications, replace_publications
from normalize_titles import clean_title

ENDPOINT = "https://translate-pa.googleapis.com/v1/translateHtml"
SECRET = "GOOGLE_BROWSER_TRANSLATION_API_KEY"
PROVENANCE = "Chrome translation API"
MAX_BATCH = 30
MAX_BATCH_BYTES = 16_000
MAX_TITLE_CHARS = 1_500
MAX_RESPONSE_BYTES = 1_000_000
DEFAULT_SECONDS = 180
MAX_SECONDS = 600
# A monthly metadata query may omit source language. Let the API detect it
# rather than inventing a language based on Latin spelling or Han alone.
LANGUAGE = re.compile(r"[a-z]{2,3}(?:-[a-zA-Z]{2,4})?\Z")
BROKEN_TEXT = re.compile(r"[\u0000-\u001f\u007f-\u009f\ufffd]|[ÐÑ][\u0080-\u00bf]|(?:<!\[CDATA\[|<\/?(?:journal_article|publication_date|doi_data)\b)", re.I)
PLACEHOLDER = re.compile(
    r"^(?:\[?title in .{1,35}\]?|only japanese|open research online|"
    r"scholarworks(?:\s*@.*)?|institutional repository|"
    r"repository istituzionale|istituto nazionale di ricerca metrologica.*|"
    r"pii\s*:.*|doi\s*:.*|ices report\b.*|"
    r"symposium\s*\d+(?:-\d+)?|\d+[a-z]\d+(?:[-._]\d+)+|"
    r"using high[- ]order|a time[- ]fractional|hightech and)$", re.I
)
END_FRAGMENT = re.compile(r"\b(?:and|or|of|the|for|with)\s*$", re.I)
MATH = re.compile(r"\$[^$]+\$|\\\([^)]*\\\)|\\\[[^]]*\\\]")
NUMBER = re.compile(r"\d+")
# A changed Latin-script result can still contain obvious non-English
# function words. This is intentionally conservative and does not reject
# accents or individual foreign proper names.
FOREIGN_FUNCTIONS = re.compile(
    r"\b(?:eine|einer|eines|einem|über|für|und|zur|zum|"
    r"numérique|numérisées|numériques|lorsque|ainsi|"
    r"obliczania|numeryczne|cuadratura|integración|"
    r"integração|numérica|cinquenta|"
    r"численное|кубатурные)\b", re.I
)
looks_english = importlib.import_module("import").looks_english


class NoRedirect(HTTPRedirectHandler):
    """Do not forward the API key to a redirected endpoint."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def genuine_title(value, venue=None):
    if not isinstance(value, str) or not 1 <= len(value) <= MAX_TITLE_CHARS:
        return False
    if (BROKEN_TEXT.search(value) or TEX_DOCUMENT.search(value)
            or PLACEHOLDER.fullmatch(value.strip())
            or re.search(r"</?(?:script|style|iframe|img|a|div|html|body|meta|link|input|button)(?:[\s>])", value, re.I)):
        return False
    if venue and value.strip().casefold() == venue.strip().casefold():
        return False
    if len(re.findall(r"\b[A-Z]\b", value)) >= 5:
        return False
    if END_FRAGMENT.search(value) or re.fullmatch(r"[A-Z0-9._:/-]+", value) and any(c.isdigit() for c in value):
        return False
    if re.search(r"\b(?:IOPP_[A-Za-z0-9_]+|report\s+\d+[-.]\d+)\b", value, re.I):
        return False
    if re.search(r"(?:[’']s)\s+[\u3400-\u9fff]+\s*$", value):
        return False
    if len(NUMBER.findall(value)) > 8 and re.search(r"[\u3040-\u30ff]", value):
        return False
    return sum(c.isalpha() for c in value) >= 3


def english_script(value):
    """Accept Latin letters/accents and retained Greek mathematical symbols."""
    latin = 0
    for char in value:
        if not char.isalpha():
            continue
        name = unicodedata.name(char, "")
        if "LATIN" in name:
            latin += 1
        elif "GREEK" not in name:
            return False
    return latin >= 3


def existing_english(row):
    """Prefer a clearly identified source title over a machine translation."""
    original = row.get("o", "")
    langs = {x.casefold() for x in row.get("l", []) if x.casefold() != "und"}
    if langs == {"en"} and genuine_title(original, row.get("j")) and english_script(original):
        return original
    if "en" in langs:
        candidates = [
            t for t in [original, *row.get("alt", [])]
            if genuine_title(t, row.get("j")) and english_script(t) and looks_english(t)
        ]
        candidates = list(dict.fromkeys(candidates))
        if len(candidates) == 1:
            return candidates[0]
    return None


def source_language(row):
    langs = {x.casefold() for x in row.get("l", []) if x.casefold() not in {"en", "und"}}
    if len(langs) == 1:
        lang = next(iter(langs))
        if LANGUAGE.fullmatch(lang):
            # Preserve the API's conventional Chinese variant spelling.
            return {"zh-cn": "zh-CN", "zh-tw": "zh-TW"}.get(lang, lang)
    return "auto"


def valid_translation(original, value):
    if not isinstance(value, str) or len(value) > MAX_TITLE_CHARS * 4:
        return None
    cleaned = clean_title(value)
    if not genuine_title(cleaned) or not english_script(cleaned):
        return None
    if cleaned.casefold() == clean_title(original).casefold():
        # A provider may simply echo an unknown or untranslatable title.
        return None
    if len(cleaned) > 4 * len(original) + 60:
        return None
    if len(cleaned) < 0.2 * len(original) and english_script(original):
        return None
    if Counter(NUMBER.findall(original)) - Counter(NUMBER.findall(cleaned)):
        return None
    if any(formula not in cleaned for formula in MATH.findall(original)):
        return None
    greek = lambda text: Counter(c for c in text if c.isalpha() and "GREEK" in unicodedata.name(c, ""))
    if greek(original) - greek(cleaned):
        return None
    # More than one obvious foreign word is a strong failed-target signal;
    # do not reject single foreign names or mathematical terminology.
    if len(FOREIGN_FUNCTIONS.findall(cleaned)) > 1:
        return None
    return cleaned


def translate_batch(titles, language, key, timeout):
    """Make one bounded HTTPS POST. No credentials in errors or output."""
    if not 1 <= len(titles) <= MAX_BATCH:
        raise ValueError("invalid translation batch size")
    # JSON body shape matches the captured Chrome browser translation API,
    # but contains only the supplied titles and language codes.
    escaped = [html.escape(title, quote=False) for title in titles]
    payload = json.dumps([[escaped, language, "en"], "te_lib", None, 1],
                         ensure_ascii=False).encode("utf-8")
    if len(payload) > MAX_BATCH_BYTES:
        raise ValueError("translation batch exceeds byte limit")
    request = Request(ENDPOINT, data=payload, method="POST",
                      headers={"Content-Type": "application/json",
                               "X-Goog-Api-Key": key})
    with build_opener(NoRedirect()).open(request, timeout=timeout) as response:
        if response.status != 200:
            raise OSError("translation HTTP status not successful")
        raw = response.read(MAX_RESPONSE_BYTES + 1)
    if len(raw) > MAX_RESPONSE_BYTES:
        raise ValueError("translation response exceeds byte limit")
    return json.loads(raw)


def batches(candidates):
    by_language = defaultdict(list)
    for row in candidates:
        by_language[source_language(row)].append(row)
    for language, group in by_language.items():
        current = []
        size = 0
        for row in group:
            title_size = len(json.dumps(html.escape(row["o"], quote=False), ensure_ascii=False).encode("utf-8")) + 2
            if current and (len(current) >= MAX_BATCH or size + title_size > MAX_BATCH_BYTES - 128):
                yield language, current
                current, size = [], 0
            current.append(row)
            size += title_size
        if current:
            yield language, current


def run(data, key="", *, limit=None, seconds=DEFAULT_SECONDS,
        transport=translate_batch, clock=time.monotonic):
    data = Path(data)
    if (limit is not None and limit < 0) or not 1 <= seconds <= MAX_SECONDS:
        raise ValueError("invalid title translation limits")
    rows = list(publications(data))
    summary = Counter(missing=sum(not r.get("t") for r in rows))
    if limit == 0:
        return dict(summary, status="disabled")
    candidates = []
    updates = {}
    deadline = clock() + seconds
    # The most recent genuine missing titles are preferred, regardless of
    # provider. Unresolved placeholders are skipped, not sent repeatedly.
    for row in sorted(rows, key=lambda x: (-(x.get("y") or 0), x["id"])):
        if row.get("t"):
            continue
        original = row.get("o", "")
        if not genuine_title(original, row.get("j")):
            summary["placeholder_or_invalid"] += 1
            continue
        source = existing_english(row)
        if source:
            updates[row["id"]] = (source, "source title (English identified)")
            summary["source_english"] += 1
        else:
            candidates.append(row)
        if limit is not None and len(candidates) + len(updates) >= limit:
            break

    summary["eligible_selected"] = len(candidates) + len(updates)
    if not key:
        summary["api_missing_key"] += 1
        status = "source-only"
    elif not re.fullmatch(r"[A-Za-z0-9_-]{20,200}", key):
        summary["api_invalid_key_format"] += 1
        status = "source-only"
    else:
        status = "complete"
        for language, group in batches(candidates):
            remaining = deadline - clock()
            if remaining <= 1:
                summary["api_time_budget_exhausted"] += 1
                status = "partial"
                break
            original = [row["o"] for row in group]
            summary["api_batches"] += 1
            summary["api_attempted"] += len(group)
            try:
                reply = transport(original, language, key, min(20, remaining))
                # Atomic index correspondence: any malformed response or count
                # mismatch leaves this entire batch untranslated.
                if (not isinstance(reply, list) or not reply
                        or not isinstance(reply[0], list)
                        or len(reply[0]) != len(group)
                        or not all(isinstance(t, str) for t in reply[0])):
                    raise ValueError("invalid translation response shape")
            except HTTPError:
                summary["api_http_error"] += 1
                status = "partial"
                break
            except Exception:  # provider failures must not abort metadata discovery
                summary["api_failure"] += 1
                status = "partial"
                break
            for row, value in zip(group, reply[0]):
                try:
                    result = valid_translation(row["o"], value)
                except Exception:  # malformed individual provider text
                    result = None
                if result is None:
                    summary["api_rejected_title"] += 1
                    continue
                try:
                    validate_pub({**row, "t": result, "tr": PROVENANCE})
                except ValueError:
                    summary["api_rejected_title"] += 1
                    continue
                updates[row["id"]] = (result, PROVENANCE)
                summary["api_translated"] += 1
    if updates:
        for row in rows:
            if row["id"] in updates:
                assert not row.get("t")
                row["t"], row["tr"] = updates[row["id"]]
                validate_pub(row)
        with tempfile.TemporaryDirectory(prefix="browser-title-translation-", dir=data) as tmp:
            stage = Path(tmp)
            write_publications(stage, rows, data)
            replace_publications(stage, data)
    summary["enriched"] = len(updates)
    summary["remaining"] = summary["missing"] - len(updates)
    return dict(summary, status=status)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=ROOT / "data")
    parser.add_argument("--limit", type=int, help="Optional maximum titles; by default attempt all eligible titles until the time budget")
    parser.add_argument("--seconds", type=int, default=DEFAULT_SECONDS)
    parser.add_argument("--summary", type=Path, required=True)
    args = parser.parse_args()
    if (args.limit is not None and args.limit < 0) or not 1 <= args.seconds <= MAX_SECONDS:
        parser.error("limit must be nonnegative; seconds must be 1–600")
    # This variable is exposed by the schedule/manual-main translation step
    # only. Never echo the key or provider response.
    summary = run(args.data, os.environ.get(SECRET, ""), limit=args.limit,
                  seconds=args.seconds)
    args.summary.write_text(compact(summary) + "\n", encoding="utf-8")
    print(compact(summary))


if __name__ == "__main__":
    main()
