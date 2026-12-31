#!/usr/bin/env python3
"""Normalize one-line bibliographic titles without changing publication identity."""
import argparse
import html
import re
import tempfile
from collections import Counter
import datetime
import xml.etree.ElementTree as ET
from pathlib import Path
from common import ROOT, publications, abstracts, write_publications, replace_publications, write_dataset, replace_dataset, dataset_paths, unique_list, compact

# Only bibliographic formatting markup; do not strip arbitrary <...> in math.
TAG = re.compile(r"</?(?:i|b|em|strong|italic|bold|scp|small|span|roman|named-content|title|p|tex|formula|special|inline-formula|tex-math)(?:\s[^<>]*)?\s*/?>", re.I)
MATH = re.compile(r"<(?:mml:)?math(?:\s[^<>]*)?>.*?</(?:mml:)?math\s*>",re.I|re.S)
INLINE = re.compile(r"<inline-formula(?:\s[^<>]*)?>\s*(.*?)\s*</inline-formula\s*>",re.I|re.S)
TEX = re.compile(r"<tex-math(?:\s[^<>]*)?>\s*(.*?)\s*</tex-math\s*>",re.I|re.S)
SUB = re.compile(r"<(sub|sup|inf)(?:\s[^<>]*)?>\s*(.*?)\s*</\1\s*>",re.I|re.S)
BR = re.compile(r"<br\s*/?>",re.I)
XML_SPILL = re.compile(r"<(?:/?journal_article|/?publication_date|/?doi_data)\b",re.I)

def compact_space(value):
    return " ".join(value.split())

def math_text(node):
    tag=node.tag.rsplit("}",1)[-1].split(":")[-1]
    children=[math_text(child) for child in node]
    if tag=="semantics":
        return children[0] if children else compact_space(node.text or "")
    if tag=="annotation" or tag=="annotation-xml":
        return ""
    if tag=="msup" and len(children)==2:
        return children[0]+"^{"+children[1]+"}"
    if tag=="msub" and len(children)==2:
        return children[0]+"_{"+children[1]+"}"
    if tag=="msubsup" and len(children)==3:
        return children[0]+"_{"+children[1]+"}^{"+children[2]+"}"
    if tag=="mfrac" and len(children)==2:
        return "("+children[0]+")/("+children[1]+")"
    if tag=="msqrt":
        return "√("+ "".join(children)+")"
    if tag=="mroot" and len(children)==2:
        return "root("+children[0]+","+children[1]+")"
    if tag=="mfenced":
        return node.get("open","(")+node.get("separators",",").join(children)+node.get("close",")")
    out=compact_space(node.text or "")
    for child,value in zip(node,children):
        out+=value+compact_space(child.tail or "")
    return out

def math_repl(match):
    value=match.group(0)
    try:
        # Some feeds omit the inherited namespace on a title fragment.
        if "<mml:" in value and "xmlns:mml=" not in value:
            value=value.replace("<mml:math",'<mml:math xmlns:mml="http://www.w3.org/1998/Math/MathML"',1)
        return math_text(ET.fromstring(value))
    except ET.ParseError:
        # Preserve text from broken markup, never erase the formula.
        return compact_space(re.sub(r"</?(?:mml:)?(?:math|mrow|mi|mo|mn|msup|msub|msubsup|mstyle|mfrac|msqrt|mtext)(?:\s[^<>]*)?\s*/?>","",value,flags=re.I))

def clean_title(value):
    value=html.unescape(value or "")
    # Prefer the source's TeX expression when the same inline formula also
    # contains a MathML representation. Keep the formula tightly joined to '-Band'.
    def inline_repl(match):
        content=match.group(1)
        tex=TEX.search(content)
        return compact_space(tex.group(1)) if tex else compact_space(MATH.sub(math_repl,content))
    value=INLINE.sub(inline_repl,value)
    value=TEX.sub(lambda m:compact_space(m.group(1)),value)
    value=MATH.sub(math_repl,value)
    value=SUB.sub(lambda m: ("^" if m.group(1).lower()=="sup" else "_")+"{"+compact_space(m.group(2))+"}",value)
    value=BR.sub(" ",value)
    value=TAG.sub("",value)
    return compact_space(value)

def normalize_record(row):
    row=dict(row)
    row.pop("q", None)
    # A rare broken Crossref title contains neighboring XML records. Prefer an
    # exact clean alternative already recorded for this identity, matching its tail.
    for key in ("t","o"):
        if key not in row:
            continue
        value=row[key]
        if XML_SPILL.search(value):
            tail=value.rsplit("<![CDATA[",1)[-1].strip()
            matches=[x for x in row.get("alt",[]) if x.strip()==tail and not XML_SPILL.search(x)]
            if matches:
                value=matches[0]
        row[key]=clean_title(value)
    alts=[]
    for value in row.get("alt",[]):
        if "<![CDATA[" in value and (XML_SPILL.search(value) or re.search(r"https?://",value)):
            tail=value.rsplit("<![CDATA[",1)[-1].strip()
            if tail in [row.get("t"),row.get("o"),*row.get("alt",[])]:
                value=tail
        alts.append(clean_title(value))
    alts=unique_list(x for x in alts if x not in {row.get("t"),row.get("o")})
    if alts:row["alt"]=alts
    else:row.pop("alt",None)
    if row.get("t") and row.get("t")==row.get("o"):
        row.pop("o")
    return row

def run(data):
    changed=0
    classifications=Counter()
    def rows():
        nonlocal changed
        for row in publications(data):
            if row.get("q"):
                classifications[row["q"]]+=1
            new=normalize_record(row)
            changed+=new!=row
            yield new
    with tempfile.TemporaryDirectory(prefix="title-cleanup-",dir=data) as tmp:
        write_publications(Path(tmp), rows(), data)
        replace_publications(Path(tmp),data)
        if dataset_paths(data,"abstracts"):
            write_dataset(Path(tmp),abstracts(data),"abstracts",data)
            replace_dataset(Path(tmp),data,"abstracts")
    if classifications and (data/"search_audit.jsonl").exists():
        audit={"source":"legacy screening","query":"Remove per-publication heuristic search classifications","status":"complete","date":datetime.date.today().isoformat(),"retrieved":sum(classifications.values()),"classification_counts":dict(classifications)}
        with (data/"search_audit.jsonl").open("a",encoding="utf-8") as file:
            file.write(compact(audit)+"\n")
    print(f"Normalized {changed:,} publication records")
    return changed

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--data",type=Path,default=ROOT/"data")
    run(p.parse_args().data)
