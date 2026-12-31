#!/usr/bin/env python3
"""Match Atlas references to stable bibliography IDs, retaining documented evidence."""
from __future__ import annotations
import argparse
from collections import Counter, defaultdict
import csv
import gzip
import json
from pathlib import Path
import re
import subprocess
import tempfile
from urllib.parse import unquote, urlsplit
from common import abstracts as abstract_records, dataset_paths, write_dataset, replace_dataset, HARD_BYTES, publications, publication_paths, write_publications, replace_publications, ROOT, compact, records, norm, valid_url, CA_STATES
from validate import validate

RANK = {"listed":1, "reviewed":2, "used":3}
DOI = re.compile(r"10\.\d{4,9}/[^\s<>]+",re.I)
YEAR = re.compile(r"\b(?:1[5-9]|20)\d{2}\b")
URL = re.compile(r"<(https?://[^>]+)>")


def keys(url):
    """Normalize DOI/arXiv identifiers and otherwise only exact URL aliases."""
    if not url:
        return set()
    result=set()
    parsed=urlsplit(url) if valid_url(url) else None
    if not parsed:
        if DOI.fullmatch(url):result.add(("doi",url.casefold()))
        return result
    host=(parsed.hostname or "").removeprefix("www.").casefold()
    path=unquote(parsed.path).rstrip("/")
    if host in {"doi.org","dx.doi.org"} and DOI.fullmatch(path.lstrip("/")):
        result.add(("doi",path.lstrip("/").casefold()))
    if host in {"arxiv.org","export.arxiv.org"} and path.startswith(("/abs/","/pdf/")):
        aid=re.sub(r"(?:v\d+)?(?:\.pdf)?$","",path.split("/",2)[2]);result.add(("arxiv",aid))
    if path or parsed.query:
        result.add(("url",host+path+("?"+parsed.query if parsed.query else "")))
    return result


def publication_keys(row):
    result={("doi",d.casefold()) for d in row.get("doi",[])}
    for url in row.get("u",[]):result.update(keys(url))
    for source in row.get("s",[]):
        provider,sep,identifier=source.partition(":")
        if not sep:continue
        if provider=="atlas":result.add(("atlas",identifier))
        elif provider=="arxiv":result.add(("arxiv",re.sub(r"v\d+$","",identifier)))
        result.update(keys(identifier))
    return result


def git(repo, *args):
    return subprocess.check_output(["git","-C",str(repo),*args],text=True,encoding="utf-8")


def atlas_entries(repo, ref):
    sha=git(repo,"rev-parse",ref).strip()
    refs=json.loads(git(repo,"show",sha+":content/references.json"))
    names=git(repo,"ls-tree","-r","--name-only",sha,"rules").splitlines()
    rule_dirs={str(folder) for p in names if re.search(r"/CA-[^/]+\.json$",p) for folder in (Path(p).parent,Path(p).parent.parent)}
    family_refs=defaultdict(list);family_ids=set()
    for path in names:
        if not path.endswith("/family.json"):continue
        try:f=json.loads(git(repo,"show",sha+":"+path))
        except (ValueError,subprocess.CalledProcessError):continue
        if str(Path(path).parent) not in rule_dirs:continue
        family_ids.add(f.get("id",""))
        for n in f.get("references",[]):
            if isinstance(n,int):family_refs[str(n)].append(f.get("id",path))
    entries=[]
    for r in refs:
        rid=str(r["n"]);families=sorted(set(family_refs[rid]));url=r.get("u", "")
        entries.append(dict(citation=r.get("t", ""),years=YEAR.findall(str(r.get("y", ""))),keys=keys(url)|{("atlas",rid)},url=url,ref=rid,source="content/references.json",status="used" if families else "listed",families=families,usage="family_reference" if families else "reference_list"))
    lines=git(repo,"show",sha+":literature.md").splitlines()
    status="listed"
    for i,line in enumerate(lines):
        if line.startswith("## 1."):status="used"
        elif line.startswith("## 2."):status="reviewed"
        elif line.startswith("## 3."):status="listed"
        if not line.startswith("### ") or ": " not in line:continue
        urls=URL.findall(line)
        if not urls:continue
        citation=URL.sub("",line[4:]).strip();url=urls[0]
        note=[]
        for nextline in lines[i+1:]:
            if nextline.startswith(("#",">")):break
            if nextline.strip():note.append(nextline.strip())
        text=" ".join(note)
        families=sorted({x for x in re.findall(r"`([^`]+)`",text) if x in family_ids})
        # A family citation or code/benchmark use alone does NOT prove that
        # this publication's complete node-and-weight tables were imported.
        explicit_rules=bool(families and re.search(r"\b(?:rules?|formulae|formulas?)\b",text,re.I) and re.search(r"\b(?:stored|included|imported|contains|holds|implemented)\b",text,re.I))
        usage="documented_rule_source" if status=="used" and explicit_rules else "documentation_method_or_counts" if status=="used" else "tried_not_worthwhile" if status=="reviewed" else "not_used_yet"
        entries.append(dict(citation=citation,years=YEAR.findall(citation),keys=set().union(*(keys(u) for u in urls)),url=url,source=f"literature.md:{i+1}",status=status,families=families,usage=usage))
    return sha,entries


def title_match(row, entry):
    authors,separator,citation=entry["citation"].partition(": ")
    if not separator or str(row.get("y","")) not in entry["years"] or not row.get("a"):
        return False
    author_tokens={x for x in norm(authors).split() if len(x)>2}
    # Match at least one actual author surname token, not just initials.
    if not any(author_tokens.intersection(x for x in norm(author).split() if len(x)>2) for author in row["a"]):return False
    target=norm(citation)
    for title in [row.get("t"),row.get("o"),*row.get("alt",[])]:
        if not title:continue
        t=norm(title)
        if len(t)>=17 and len(t.split())>=3 and (target==t or target.startswith(t+" ")):
            # Require a full bibliographic title boundary (period or year), not
            # a common leading phrase of a different paper.
            normalized_title=norm(citation.split(". ",1)[0])
            if normalized_title==t or target==t or norm(citation.split(" (",1)[0])==t:
                return True
    return False


def match_atlas(rows, entries, sha):
    indexed=defaultdict(list)
    for index,e in enumerate(entries):
        for k in e["keys"]:indexed[k].append(index)
    results={};hit_entries=set()
    # Title fallback buckets by year, to avoid scanning all references for each publication.
    years=defaultdict(list)
    for index,e in enumerate(entries):
        for y in set(e["years"]):years[y].append(index)
    for row in rows:
        matches=defaultdict(set)
        pub_keys=publication_keys(row)
        for key in pub_keys:
            for i in indexed.get(key,[]):
                # Ambiguous collection URL is not sufficient by itself.
                if key[0]=="url" and len(indexed[key])>2:
                    if not title_match(row,entries[i]) and not (pub_keys & {k for k in entries[i]["keys"] if k[0] in {"atlas","doi","arxiv"}}):continue
                matches[i].add(key[0]+":"+key[1])
        for i in years.get(str(row.get("y","")),[]):
            if i not in matches and title_match(row,entries[i]):
                # Do not let a title fallback conflate distinct DOI-bearing editions.
                expected={k for k in entries[i]["keys"] if k[0]=="doi"};have={k for k in pub_keys if k[0]=="doi"}
                if expected and have and not expected&have:continue
                matches[i].add("exact normalized title + matching year + author")
        if not matches:continue
        hit_entries.update(matches)
        evidence=[]
        candidate=max((entries[i]["status"] for i in matches),key=RANK.get)
        ca=max((candidate,row.get("ca",candidate)),key=RANK.get)
        for i,why in sorted(matches.items()):
            e=entries[i]
            item={k:e[k] for k in ("source","status","usage","citation","url","families") if e.get(k)}
            if e.get("ref"):item["ref"]=e["ref"]
            item["match"]=sorted(why);item["atlas_commit"]=sha
            evidence.append(item)
        row["ca"]=ca
        results[row["id"]]=dict(id=row["id"],ca=ca,evidence=evidence)
    return results,hit_entries


def load_query_audit(data):
    path=data/"search_audit.jsonl"
    if path.exists():return list(records(path))
    with (data/"search_audit.csv").open(encoding="utf-8-sig",newline="") as f:
        numeric={"expected","last_expected","retrieved","raw_count","pages"}
        return [{k:int(v) if k in numeric and v.isdigit() else v for k,v in row.items() if k and v not in (None,"")} for row in csv.DictReader(f,delimiter=";")]


def query_counts(audit,queries,rows):
    by_source={identifier:row["id"] for row in rows for identifier in row.get("s",[])}
    states={row["id"]:row.get("ca") for row in rows}
    files=defaultdict(set)
    for p in queries.glob("*.json"):
        try:meta=json.loads(p.read_text(encoding="utf-8"))
        except ValueError:continue
        if not isinstance(meta,dict) or not meta.get("source") or not meta.get("query"):continue
        stem=p.stem.removesuffix("-status")
        for ext in (".jsonl",".jsonl.gz"):
            f=queries/(stem+ext)
            if f.exists():files[(meta["source"],meta["query"])].add(f)
    for row in audit:
        key=(row["source"],row["query"])
        matched=set();raw_ids=set()
        paths=files[key]
        if not paths and row.get("retrieved",0)!=0:
            row["atlas_scope"]="query records unavailable; not counted"
            continue
        for path in paths:
            opener=gzip.open if path.suffix==".gz" else open
            with opener(path,"rt",encoding="utf-8") as file:
                for line in file:
                    try:r=json.loads(line)
                    except ValueError:continue
                    if r.get("id") is None:continue
                    source_id=f"{r.get('source')}:{r['id']}"
                    raw_ids.add(source_id)
                    rid=by_source.get(source_id)
                    if rid:matched.add(rid)
        counts=Counter(states[rid] for rid in matched)
        row.update(atlas_used=counts["used"],atlas_reviewed=counts["reviewed"],atlas_listed=counts["listed"],atlas_matched=len(matched))
        row["atlas_scope"]="unique current bibliography publications among recorded query IDs"
        if row.get("retrieved") not in (None,len(raw_ids)):
            row["atlas_scope"]+="; current raw records differ from audit snapshot"
    return audit


def run(data, repo, ref, queries):
    data=Path(data);rows=list(publications(data))
    previous={r["id"]:r for r in records(data/"atlas_audit.jsonl")} if (data/"atlas_audit.jsonl").exists() else {}
    sha,entries=atlas_entries(repo,ref)
    results,hits=match_atlas(rows,entries,sha)
    # Preserve prior manual evidence and never downgrade an existing review.
    for rid,old in previous.items():
        if rid in results:
            existing=results[rid]["evidence"]
            for e in old.get("evidence",[]):
                if e not in existing and e.get("atlas_commit")!=sha:existing.append(e)
        else:results[rid]=old
    audit=load_query_audit(data)
    if queries:audit=query_counts(audit,Path(queries),rows)
    with tempfile.TemporaryDirectory(prefix="atlas-audit-",dir=data) as temp:
        temp=Path(temp)
        write_publications(temp,rows,data)
        for name,content in (("atlas_audit.jsonl",results.values()),("search_audit.jsonl",audit)):
            with (temp/name).open("w",encoding="utf-8",newline="\n") as f:
                for row in content:f.write(compact(row)+"\n")
        # The abstracts are unchanged. Link only inside this safe temporary staging directory.
        for source in dataset_paths(data,"abstracts"):
            (temp/source.name).hardlink_to(source)
        validate(temp)
        replace_publications(temp,data)
        for name in ("atlas_audit.jsonl","search_audit.jsonl"):
            (temp/name).replace(data/name)
    print("Atlas snapshot",sha,"refs/notes",len(entries),"matched entries",len(hits),"publication statuses",Counter(row.get("ca","unreviewed") for row in rows),"rule-source evidence",sum(any(e.get("usage")=="documented_rule_source" for e in r["evidence"]) for r in results.values()))
    print("query audit",len(audit),"counted",sum("atlas_used" in r for r in audit),"unmatched Atlas refs/notes",len(entries)-len(hits))


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--data",type=Path,default=ROOT/"data");p.add_argument("--atlas-repo",type=Path,required=True);p.add_argument("--ref",default="origin/main");p.add_argument("--queries",type=Path);args=p.parse_args();run(args.data,args.atlas_repo,args.ref,args.queries)


if __name__=="__main__":main()
