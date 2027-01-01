"""Size-bounded per-publication Atlas audit records and evidence merging."""
import json
from pathlib import Path
from common import dataset_paths, dataset_records, write_dataset, replace_dataset, require

STEM = "atlas_audit"
RANK = {None: 0, "listed": 1, "reviewed": 2, "used": 3}


def read_atlas_audit(data):
    """Legacy single files are readable; numbered shards get normal size checks."""
    result = {}
    if dataset_paths(data, STEM):
        for row in dataset_records(data, STEM):
            rid = row["id"]
            require(rid not in result, f"duplicate Atlas audit ID {rid}")
            result[rid] = row
    return result


def unique_evidence(items):
    """Newest-first evidence: ignore only the snapshot SHA in comparisons.

    Keep the first (latest) complete item, including its commit, and every
    distinct item. A changed citation, URL, source, status, or review result
    is different evidence, even when it came from the same Atlas snapshot.
    """
    seen = set()
    result = []
    for item in items:
        key = json.dumps({k: v for k, v in item.items() if k != "atlas_commit"},
                         ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        if key not in seen:
            seen.add(key)
            result.append(item)
    return result


def merge_audit(rows, previous, fresh):
    """Combine old and new audit evidence without downgrading a publication."""
    remaining = set(previous) | set(fresh)
    result = {}
    for row in rows:
        rid = row["id"]
        if rid not in remaining:
            continue
        remaining.remove(rid)
        old = previous.get(rid, {})
        new = fresh.get(rid, {})
        status = max((row.get("ca"), old.get("ca"), new.get("ca")), key=RANK.__getitem__)
        entry = {"id": rid}
        if status is not None:
            row["ca"] = status
            entry["ca"] = status
        entry["evidence"] = unique_evidence([*new.get("evidence", []), *old.get("evidence", [])])
        require(bool(entry["evidence"]), f"{rid}: missing audit evidence")
        result[rid] = entry
    require(not remaining, f"unknown Atlas audit IDs: {sorted(remaining)}")
    return result


def stage_audit(staged, data, rows):
    write_dataset(staged, rows, STEM, existing=data)


def replace_audit(staged, data):
    replace_dataset(staged, data, STEM)


def copy_audit(staged, data):
    """Unchanged files (e.g. metadata-only import): preserve exact bytes."""
    for source in dataset_paths(data, STEM):
        (Path(staged) / source.name).hardlink_to(source)


def stage_other_data(staged, data):
    """Preserve immutable auxiliary files during validation of staged changes."""
    for stem in ("abstracts", "display_reviews"):
        for source in dataset_paths(data, stem):
            (Path(staged) / source.name).hardlink_to(source)
    for name in ("duplicate_aliases.jsonl",):
        source = Path(data) / name
        if source.exists():
            (Path(staged) / name).hardlink_to(source)
