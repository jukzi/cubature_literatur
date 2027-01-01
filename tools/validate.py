#!/usr/bin/env python3
"""Validate the JSONL corpus, including cross-record identity integrity."""
import argparse
from atlas_audit_data import read_atlas_audit
from pathlib import Path
from common import abstracts as abstract_records, dataset_paths, write_dataset, replace_dataset, HARD_BYTES, publications, publication_paths, write_publications, replace_publications, ROOT, records, validate_pub, validate_abstract, identities, require, CA_STATES, PUB_ORDER, ABS_ORDER, display_reviews, duplicate_aliases


def validate(data):
    data = Path(data)
    ids = set()
    known = {}
    atlas_states = {}
    for row in publications(data):
        validate_pub(row)
        rid = row["id"]
        require(list(row) == [key for key in PUB_ORDER if key in row], f"{rid}: noncanonical publication field order")
        require(all(value == " ".join(value.split()) for value in [row.get("t", ""), row.get("o", ""), *row.get("alt", [])]), f"{rid}: title whitespace must be normalized")
        require(rid not in ids, f"duplicate publication ID: {rid}")
        ids.add(rid)
        if row.get("ca"):
            atlas_states[rid] = row["ca"]
        for identity in identities(row):
            require(known.setdefault(identity, rid) == rid, f"identity {identity!r} is assigned to two publications")
    abstracts = set()
    for row in abstract_records(data):
        validate_abstract(row)
        rid = row["id"]
        require(list(row) == [key for key in ABS_ORDER if key in row], f"{rid}: noncanonical abstract field order")
        require(rid in ids, f"orphan abstract: {rid}")
        require(rid not in abstracts, f"duplicate abstract: {rid}")
        abstracts.add(rid)
    aliases = duplicate_aliases(data)
    excluded, grouped = display_reviews(data)
    reviewed = excluded | set(grouped) | set(grouped.values())
    require(reviewed <= ids, "unknown display review ID")
    require(not reviewed.intersection(aliases) and not reviewed.intersection(aliases.values()), "display review conflicts with duplicate")
    require(not excluded.intersection(atlas_states), "cannot hide Atlas references")
    require(set(aliases) | set(aliases.values()) <= ids, "unknown duplicate alias or canonical ID")
    require(not (set(aliases) & abstracts), "duplicate alias has a licensed abstract; resolve without losing it")
    require((data/"search_audit.jsonl").stat().st_size <= HARD_BYTES, "search audit exceeds shard size; split before adding queries")
    for row in records(data / "search_audit.jsonl"):
        require(all(isinstance(row.get(key), str) and row[key] for key in ("source", "query", "status")), "search_audit.jsonl missing audit fields")
        for key in ("atlas_used", "atlas_reviewed", "atlas_listed", "atlas_matched"):
            if key in row:
                require(type(row[key]) is int and row[key] >= 0, f"search audit: invalid {key}")
        if "atlas_matched" in row:
            require(sum(row.get(k,0) for k in ("atlas_used","atlas_reviewed","atlas_listed")) <= row["atlas_matched"], "search audit: Atlas statuses exceed matched publications")
    for rid, row in read_atlas_audit(data).items():
        require(rid in ids, f"unknown Atlas audit ID {rid!r}")
        require(row.get("ca") == atlas_states.get(rid)
                and ("ca" not in row or row["ca"] in CA_STATES), f"{rid}: Atlas audit status mismatch")
        evidence = row.get("evidence")
        require(isinstance(evidence, list) and bool(evidence)
                and all(isinstance(item, dict) and bool(item) for item in evidence),
                f"{rid}: missing Atlas audit evidence")
        if "ca" not in row:
            require(any(item.get("review_status") for item in evidence),
                    f"{rid}: unclassified Atlas audit needs explicit review evidence")
    return len(ids), len(abstracts)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=ROOT / "data")
    args = parser.parse_args()
    pubs, abstracts = validate(args.data)
    print(f"Validated {pubs:,} publications and {abstracts:,} licensed abstracts")


if __name__ == "__main__":
    main()
