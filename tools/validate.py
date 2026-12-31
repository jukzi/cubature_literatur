#!/usr/bin/env python3
"""Validate the JSONL corpus, including cross-record identity integrity."""
import argparse
from pathlib import Path
from common import abstracts as abstract_records, dataset_paths, write_dataset, replace_dataset, HARD_BYTES, publications, publication_paths, write_publications, replace_publications, ROOT, records, validate_pub, validate_abstract, identities, require, CA_STATES


def validate(data):
    data = Path(data)
    ids = set()
    known = {}
    atlas_states = {}
    for row in publications(data):
        validate_pub(row)
        rid = row["id"]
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
        require(rid in ids, f"orphan abstract: {rid}")
        require(rid not in abstracts, f"duplicate abstract: {rid}")
        abstracts.add(rid)
    require((data/"search_audit.jsonl").stat().st_size <= HARD_BYTES, "search audit exceeds shard size; split before adding queries")
    for row in records(data / "search_audit.jsonl"):
        require(all(isinstance(row.get(key), str) and row[key] for key in ("source", "query", "status")), "search_audit.jsonl missing audit fields")
        for key in ("atlas_used", "atlas_reviewed", "atlas_listed", "atlas_matched"):
            if key in row:
                require(type(row[key]) is int and row[key] >= 0, f"search audit: invalid {key}")
        if "atlas_matched" in row:
            require(sum(row.get(k,0) for k in ("atlas_used","atlas_reviewed","atlas_listed")) <= row["atlas_matched"], "search audit: Atlas statuses exceed matched publications")
    audit = data / "atlas_audit.jsonl"
    if audit.exists():
        seen = set()
        for row in records(audit):
            rid = row.get("id")
            require(rid in ids and rid not in seen, f"unknown or duplicate Atlas audit ID {rid!r}")
            seen.add(rid)
            require(row.get("ca") in CA_STATES and row["ca"] == atlas_states.get(rid), f"{rid}: Atlas audit status mismatch")
            require(isinstance(row.get("evidence"), list) and bool(row["evidence"]), f"{rid}: missing Atlas audit evidence")
    return len(ids), len(abstracts)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=ROOT / "data")
    args = parser.parse_args()
    pubs, abstracts = validate(args.data)
    print(f"Validated {pubs:,} publications and {abstracts:,} licensed abstracts")


if __name__ == "__main__":
    main()
