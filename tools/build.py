#!/usr/bin/env python3
"""Build two static HTML pages and lazily loaded 100 kB abstract blocks."""
import argparse
import hashlib
import heapq
import re
from html import escape
from pathlib import Path
import shutil
import tempfile
from collections import Counter
from urllib.parse import quote, urlsplit
from common import abstracts as abstract_records, dataset_paths, write_dataset, replace_dataset, HARD_BYTES, publications, publication_paths, write_publications, replace_publications, ROOT, compact, records, valid_url, unique_list
from validate import validate
from normalize_titles import clean_title

BLOCK_BYTES = 100_000
HOME_BYTES = 1_800_000
SOURCE_NAMES = {"arxiv":"arXiv", "crossref":"Crossref", "openalex":"OpenAlex", "zbmath":"zbMATH Open", "datacite":"DataCite", "semantic_scholar":"Semantic Scholar", "jstage":"J-STAGE (JST)", "cinii":"CiNii Research", "openaire":"OpenAIRE", "hal":"HAL", "atlas":"Cubature Atlas"}


def abstract_blocks(rows, output, size=BLOCK_BYTES):
    """Use UTF-8 bytes, including JSON punctuation, rather than row count."""
    output.mkdir(parents=True, exist_ok=True)
    mapping = {}
    entries = []
    nbytes = 2
    def write():
        if not entries:
            return
        content = b"{" + b",".join(entry for _, entry in entries) + b"}"
        block = hashlib.sha256(content).hexdigest()[:20]
        filename = output / f"{block}.json"
        if filename.exists() and filename.read_bytes() != content:
            raise ValueError("abstract block identifier collision")
        filename.write_bytes(content)
        mapping.update((rid, block) for rid, _ in entries)
    for row in rows:
        entry = (compact(row["id"]) + ":" + compact({key:value for key,value in row.items() if key != "id"})).encode("utf-8")
        if len(entry)+2 > size:
            raise ValueError(f"Abstract {row['id']} alone exceeds the {size}-byte block size")
        if entries and nbytes + len(entry) + 1 > size:
            write()
            entries = []
            nbytes = 2
        nbytes += len(entry) + bool(entries)
        entries.append((row["id"], entry))
    write()
    return mapping


def attr(name, value):
    """Use compact unquoted values only where HTML permits them."""
    value = str(value)
    escaped = escape(value, quote=True)
    return f" {name}={escaped}" if value and not re.search(r"[\s\"'`=<>]", value) else f' {name}="{escaped}"'


def provider_links(row):
    """Prefer direct publication / full-text links over discovery intermediaries.

    Return rendered anchors, source names without a link, and source identifiers
    not recoverable from a displayed URL. The JS search reads link hrefs directly.
    """
    links = {}
    represented = set()
    covered_ids = set()
    def add(label, url, provider=None, identifier=None):
        if not valid_url(url):
            return
        if url not in links:
            links[url] = [label, []]
        if provider:
            represented.add(provider)
            if provider not in links[url][1]:
                links[url][1].append(provider)
        if identifier and identifier.partition(":")[0] in SOURCE_NAMES:
            covered_ids.add(identifier)
    doi_links = {}
    for doi in row.get("doi", []):
        url = "https://doi.org/" + quote(doi, safe="/:;()[]-._~")
        add("DOI", url)
        doi_links[doi.casefold()] = url
    for url in row.get("u", []):
        host = urlsplit(url).hostname or "Source"
        label = "arXiv" if host.endswith("arxiv.org") else "zbMATH" if host.endswith("zbmath.org") else host.removeprefix("www.")
        # Preserve the existing canonical DOI-link policy.
        if host == "doi.org" and row.get("doi"):
            continue
        add(label, url)
    sources = []
    for source in row.get("s", []):
        provider, sep, identifier = source.partition(":")
        label = SOURCE_NAMES.get(provider, provider)
        if label not in sources:
            sources.append(label)
        if not sep:
            continue
        if valid_url(identifier):
            add(label, identifier, label, source)
        elif provider == "arxiv":
            add(label, "https://arxiv.org/abs/" + quote(identifier, safe="/.-"), label, source)
        elif provider == "semantic_scholar" and identifier.isalnum():
            add(label, "https://www.semanticscholar.org/paper/" + quote(identifier), label, source)
        elif provider in ("crossref", "datacite") and identifier.casefold() in doi_links:
            add("DOI", doi_links[identifier.casefold()], label, source)
    # Bibliographic discovery services are not alternate access to a paper.
    # Retain them only when no direct DOI, publisher or archive URL is known.
    # Original URLs and provider identifiers remain in the data and searchable.
    intermediaries = {
        "semanticscholar.org", "openalex.org", "api.openalex.org",
        "crossref.org", "api.crossref.org", "zbmath.org",
        "openaire.eu", "explore.openaire.eu", "search.crossref.org",
        "api.datacite.org", "commons.datacite.org",
    }
    def indirect(url):
        host = (urlsplit(url).hostname or "").removeprefix("www.")
        return any(host == h or host.endswith("." + h) for h in intermediaries)
    direct = any(not indirect(url) for url in links)
    rendered = []
    suppressed = []
    for url, (label, providers) in links.items():
        if direct and indirect(url):
            suppressed.append(url)
            for provider in providers:
                represented.discard(provider)
            # Do not lose the provider-qualified searchable identifier.
            covered_ids.difference_update(source for source in row.get("s", [])
                                          if source.partition(":")[2] == url
                                          or source.startswith("semantic_scholar:") and
                                          url.rstrip("/").endswith("/" + source.partition(":")[2]))
            continue
        if providers:
            label = ("DOI (" + ", ".join(providers) + ")") if label == "DOI" else ", ".join(providers)
        rendered.append(f'<a{attr("href",url)}>{escape(label)}</a>')
    return " · ".join(rendered), " · ".join(label for label in sources if label not in represented), unique_list([*[source for source in row.get("s",[]) if source not in covered_ids], *suppressed])


def render_row(row, block, status_codes=None, permalink_base=""):
    rid = row["id"]
    year = str(row.get("y", ""))
    langs = row.get("l", [])
    status = row.get("q", "unclassified")
    title = clean_title(row.get("t", ""))
    original = clean_title(row.get("o", ""))
    translation = row.get("tr", "")
    authors = "; ".join(row.get("a", []))
    link_html, source_text, remaining_ids = provider_links(row)
    src = link_html + (f'<small>{escape(source_text)}</small>' if source_text else "")
    if row.get("j"):
        src += f'<small>{escape(row["j"])}</small>'
    # DOI and linked source identifiers are already in real anchor hrefs.
    # Preserve otherwise undisplayed identifiers, subjects and alternate titles.
    extras = unique_list([*row.get("alt", []), *row.get("kw", []), *row.get("msc", []), *remaining_ids, row.get("k", "")])
    extra = " ".join(x for x in extras if x not in {title, original, row.get("j")})
    attributes = attr("id", rid) + attr("data-q", status_codes[status] if status_codes is not None else status)
    if not title:
        attributes += attr("data-missing-en", "1")
    if langs:
        attributes += attr("data-l", " ".join(langs))
    if extra:
        attributes += attr("data-k", extra)
    if block:
        attributes += attr("data-b", block)
    english = escape(title) if title else '<small class="missing">Translation pending</small>'
    if translation.lower().startswith("ai translation"):
        english += '<small>AI translation</small>'
    # The HTML standard permits omission of td end tags when followed by a td
    # or the end of the row. This saves five repeated tags per publication.
    # Year text is the single source of truth for the year filter.
    return (f'<tr{attributes}><td>{english}<td><a href={permalink_base}#{rid}>{year or "—"}</a><td>{escape(authors)}'
            f'<td>{src}<td>{escape(original)}</tr>\n')


def options(values, codes=None):
    return "".join(f'<option{attr("value",value)}{attr("data-q",codes[value]) if codes is not None else ""}>{escape(value)} ({count:,})</option>' for value,count in sorted(values.items()))


def page_parts(template, count, languages, statuses, codes, canonical, all_count, recent):
    page_title = "Recent publications" if recent else "All publications"
    navigation = ('<a class="nav-link" href="all.html">All publications</a>' if recent
                  else '<a class="nav-link" href="./">Recent publications</a>')
    scope = (f"Showing {count:,} recent dated records, newest publication year first. "
             "The selection may include only part of a year; search here is limited to this selection. "
             "Open All publications to search the complete collection, including undated records." if recent else
             f"The complete collection of {all_count:,} records, including undated entries. Search the entire table here.")
    replacements = {
        "{{COUNT}}":f"{count:,}", "{{BASE_URL}}":escape(canonical,quote=True),
        "{{LANGUAGES}}":options(languages), "{{STATUSES}}":options(statuses,codes),
        "{{PAGE_TITLE}}":page_title, "{{NAVIGATION}}":navigation, "{{SCOPE}}":scope,
    }
    for key,value in replacements.items():
        template = template.replace(key,value)
    return template.split("{{ROWS}}")


def recent_key(row):
    return (-row["y"], (row.get("t") or row.get("o") or "").casefold(), row["id"])


def build(data, out, base_url, home_budget=HOME_BYTES):
    count, abstract_count = validate(data)
    if not valid_url(base_url):
        raise ValueError("base-url must be a public HTTP(S) URL")
    base_url = base_url.rstrip("/") + "/"
    pub_path = Path(data)
    out = Path(out).absolute()
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists() and not (out / ".generated-bibliography").is_file():
        raise ValueError(f"Refusing to overwrite unmanaged output directory {out}")
    with tempfile.TemporaryDirectory(prefix="bibliography-build-", dir=out.parent) as temp:
        site = Path(temp) / "site"
        site.mkdir()
        mapping = abstract_blocks(abstract_records(data), site / "abstracts")
        languages, statuses = Counter(), Counter()
        for row in publications(pub_path):
            languages.update(row.get("l", ["unknown"]))
            statuses[row.get("q", "unclassified")] += 1
        status_codes = {value: str(index) for index,value in enumerate(sorted(statuses),1)}
        template = (ROOT / "web/index.template.html").read_text(encoding="utf-8")
        before, after = page_parts(template,count,languages,statuses,status_codes,base_url+"all.html",count,False)
        with (site / "all.html").open("w", encoding="utf-8", newline="\n") as file:
            file.write(before)
            # All records remain visible HTML on one page, without a JS index.
            for row in publications(pub_path):
                file.write(render_row(row, mapping.get(row["id"]), status_codes))
            file.write(after)
        # Bounded top-k selection, stable title/id ordering within each year.
        # Every row requires more than 40 bytes of markup, so no successful
        # 1.8 MB index could contain more than this many rows. Undated entries
        # stay accessible in all.html, not the recent-by-year selection.
        recent_candidates = heapq.nsmallest(home_budget//40+1, (row for row in publications(pub_path) if row.get("y")), key=recent_key)
        recent_rows = []
        recent_languages, recent_statuses = Counter(), Counter()
        row_bytes = 0
        # Reserve a conservative upper bound for header/footer including every
        # available language and status option, even if not on the home page.
        b,a = page_parts(template,count,languages,statuses,status_codes,base_url,count,True)
        overhead = len(b.encode("utf-8")) + len(a.encode("utf-8"))
        for row in recent_candidates:
            rendered = render_row(row, mapping.get(row["id"]), status_codes, "all.html")
            size = len(rendered.encode("utf-8"))
            if row_bytes + size + overhead > home_budget:
                break
            recent_rows.append(rendered)
            row_bytes += size
            recent_languages.update(row.get("l", ["unknown"]))
            recent_statuses[row.get("q", "unclassified")] += 1
        recent_count = len(recent_rows)
        before, after = page_parts(template,recent_count,recent_languages,recent_statuses,status_codes,base_url,count,True)
        with (site / "index.html").open("w",encoding="utf-8",newline="\n") as file:
            file.write(before)
            file.writelines(recent_rows)
            file.write(after)
        if (site / "index.html").stat().st_size > home_budget:
            raise ValueError(f"Recent publications page exceeds the {home_budget:,}-byte limit")
        for asset in ("style.css", "search.js"):
            shutil.copyfile(ROOT / "web" / asset, site / asset)
        (site / "sitemap.xml").write_text(f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>{escape(base_url)}</loc></url><url><loc>{escape(base_url+"all.html")}</loc></url></urlset>\n', encoding="utf-8")
        (site / "robots.txt").write_text(f"User-agent: *\nAllow: /\nSitemap: {base_url}sitemap.xml\n",encoding="utf-8")
        (site / ".nojekyll").touch()
        (site / ".generated-bibliography").touch()
        size = sum(path.stat().st_size for path in site.rglob("*") if path.is_file())
        if size > 1_000_000_000:
            raise ValueError("Generated site exceeds the GitHub Pages 1 GB limit")
        if out.exists():
            old = Path(temp) / "old"
            out.rename(old)
            try:
                site.rename(out)
            except OSError:
                old.rename(out)
                raise
        else:
            site.rename(out)
    print(f"Built all.html with {count:,} rows ({(out/'all.html').stat().st_size:,} bytes), index.html with {recent_count:,} recent rows ({(out/'index.html').stat().st_size:,} bytes), {abstract_count:,} abstracts, {len(set(mapping.values())):,} blocks, {size:,} bytes in {out}")
    return count, abstract_count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data",type=Path,default=ROOT / "data")
    parser.add_argument("--out",type=Path,default=ROOT / "dist")
    parser.add_argument("--base-url",default="https://jukzi.github.io/cubature_literatur/")
    args = parser.parse_args()
    build(args.data,args.out,args.base_url)


if __name__ == "__main__":
    main()
