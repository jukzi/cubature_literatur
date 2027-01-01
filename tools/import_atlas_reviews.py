#!/usr/bin/env python3
"""Import explicit node/weight literature review evidence by stable publication ID."""
import argparse
from collections import Counter
from pathlib import Path
import re
import tempfile
from urllib.parse import urlsplit

from atlas_audit_data import (read_atlas_audit, merge_audit, stage_audit, RANK,
                              replace_audit, stage_other_data)
from common import (ROOT, publications, records, require, nonempty, norm, valid_url,
                    display_reviews, write_publications, replace_publications)
from validate import validate

REVIEW_STATES = {"already_used", "nodes_found", "no_nodes", "inaccessible",
                 "not_relevant", "duplicate_pending"}
# Not an assertion of an Atlas import. Notes and candidate rule IDs remain evidence.
STATUS = {"already_used": "reviewed", "nodes_found": "reviewed", "no_nodes": "reviewed"}
RULE_ID = re.compile(r"CA-[A-Z0-9]+-\d+-\d+-[A-Z]+-[A-Za-z0-9]+(?:-[A-Za-z0-9]+)?")


def rule_reference(value):
    """Retain public rule/family identifiers, never local scratch filenames."""
    if isinstance(value, dict):
        result = {k: v for k, v in value.items()
                  if k not in {"local", "local_path", "proof", "candidate_location"}}
        for key in ("file", "atlas_path"):
            if key in result:
                result[key] = rule_reference(result[key])
        return result
    if isinstance(value, str):
        match = RULE_ID.search(value)
        if match:
            return match.group()
        # A known literature family name or a repo-relative family directory.
        return value.rsplit("/", 1)[-1]
    raise ValueError(f"invalid rule reference {value!r}")


def evidence_item(review):
    status = review.get("status")
    require(status in REVIEW_STATES, f"invalid review status {status!r}")
    scope = review.get("checked_scope")
    require(nonempty(scope), "review needs checked_scope")
    urls = review.get("sources", review.get("source_urls", []))
    require(isinstance(urls, list) and urls and all(valid_url(u) for u in urls),
            "review needs valid source URLs")
    item = {"source": "manual literature review", "review_status": status,
            "usage": "node_data_review", "sources": list(dict.fromkeys(urls)),
            "checked_scope": scope}
    for key in ("atlas_commit", "license", "duplicate_of", "usage"):
        if review.get(key):
            # Preserve a specific reviewer usage label separately from the
            # importer classification; don't invent a documented-rule claim.
            field = "review_usage" if key == "usage" else key
            item[field] = review[key]
    if review.get("existing"):
        item["existing"] = [rule_reference(value) for value in review["existing"]]
    if review.get("atlas_used") is True:
        url = review.get("atlas_source")
        require(status == "already_used" and valid_url(url)
                and urlsplit(url).hostname == "github.com"
                and urlsplit(url).path.startswith("/jukzi/cubature_atlas/"),
                "atlas_used needs an explicit verified Atlas source URL and already_used status")
        item["atlas_used"] = True
        item["atlas_source"] = url
    checked = review.get("checked_at") or review.get("checked")
    if checked:
        item["checked_at"] = checked
    notes = []
    for key in ("finding", "note", "evidence"):
        value = review.get(key)
        if value and value not in notes:
            notes.append(value)
    if notes:
        item["finding"] = notes[0] if len(notes) == 1 else notes
    blockers = [review[k] for k in ("blockage", "blocker", "blocked_reason") if review.get(k)]
    if blockers:
        item["blocker"] = blockers[0] if len(blockers) == 1 else blockers
    rule_refs = []
    for value in review.get("rules", []):
        ref = rule_reference(value)
        if ref not in rule_refs:
            rule_refs.append(ref)
    if rule_refs:
        item["rules"] = rule_refs
    return item


def import_reviews(data, paths, dry_run=False):
    data = Path(data)
    rows = list(publications(data))
    by_id = {row["id"]: row for row in rows}
    previous = read_atlas_audit(data)
    excluded, _ = display_reviews(data)
    fresh = {}
    counts = Counter()
    for path in paths:
        for review in records(path):
            rid = review.get("id")
            require(rid in by_id, f"unknown publication ID {rid!r}")
            row = by_id[rid]
            title = norm(review.get("title", ""))
            titles = {norm(x) for x in [row.get("t", ""), row.get("o", ""), *row.get("alt", [])] if x}
            dois = {d.casefold() for d in review.get("doi", [])}
            existing_dois = {d.casefold() for d in row.get("doi", [])}
            require(bool(title and title in titles or dois & existing_dois),
                    f"{rid}: review title/DOI does not match publication")
            require(not (dois and existing_dois and not dois & existing_dois),
                    f"{rid}: conflicting review DOI")
            item = evidence_item(review)
            status = item["review_status"]
            proposed = "used" if item.get("atlas_used") else STATUS.get(status)
            if rid in excluded:
                require(proposed != "used", f"{rid}: review documents Atlas usage for hidden publication; resolve display review explicitly")
                # A scope-excluded publication can still be checked in detail
                # without turning it into an Atlas reference or unhiding it.
                proposed = None
            audit = fresh.setdefault(rid, {"id": rid, "evidence": []})
            if proposed:
                audit["ca"] = max((proposed, audit.get("ca")), key=RANK.__getitem__)
            audit["evidence"].insert(0, item)
            counts[status] += 1
    results = merge_audit(rows, previous, fresh)
    with tempfile.TemporaryDirectory(prefix="atlas-review-", dir=data) as tmp:
        staged = Path(tmp)
        stage_other_data(staged, data)
        (staged / "search_audit.jsonl").hardlink_to(data / "search_audit.jsonl")
        write_publications(staged, rows, data)
        stage_audit(staged, data, results.values())
        validate(staged)
        if not dry_run:
            replace_publications(staged, data)
            replace_audit(staged, data)
    print("Review records:", dict(counts), "audit IDs:", len(results),
          "(dry-run; no changes)" if dry_run else "")
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reviews", nargs="+", type=Path)
    parser.add_argument("--data", type=Path, default=ROOT / "data")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    import_reviews(args.data, args.reviews, args.dry_run)


if __name__ == "__main__":
    main()
