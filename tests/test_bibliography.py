from pathlib import Path
import sys
import csv
import hashlib
import importlib
import json
from html.parser import HTMLParser
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
from common import compact, records, validate_pub, validate_abstract, publications, dataset_paths, write_publications, SOFT_BYTES, HARD_BYTES
from build import build, abstract_blocks, render_row, source_entries, page_size_label
from audit_atlas import match_atlas, keys, query_counts
from validate import validate
from normalize_titles import clean_title, normalize_record
importer=importlib.import_module("import")


def write_csv(path, rows):
    keys=list(dict.fromkeys(k for row in rows for k in row))
    with path.open("w",encoding="utf-8-sig",newline="") as file:
        w=csv.DictWriter(file,fieldnames=keys,delimiter=";")
        w.writeheader();w.writerows(rows)


class TableParser(HTMLParser):
    def __init__(self):
        super().__init__();self.rows=[];self.headers=[];self.cells=0;self.anchors=[];self.buttons=0;self.scripts=[];self.source_ids=[];self.abstract_ids=[]
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag=="table":
            self.source_ids=a.get("data-details","").split()
            self.abstract_ids=a.get("data-details","").split()
        if tag=="tr" and "id" in a:self.rows.append(a)
        if tag=="th":self.headers.append(a)
        if tag=="td":self.cells+=1
        if tag=="a":self.anchors.append(a)
        if tag=="button":self.buttons+=1
        if tag=="script":self.scripts.append(a.get("src"))


class BibliographyTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.data=self.root/"data";self.csv=self.root/"entries.csv"
    def tearDown(self):self.tmp.cleanup()
    def row(self,**changes):
        return dict(title="Quadrature rules on triangles",authors="Ada Example; Bert Example",year="1964",language="en",doi="10.1234/abc",url="https://example.org/a",source_ids="crossref:10.1234/abc",sources="crossref",**changes)
    def import_rows(self,rows,**kwargs):
        write_csv(self.csv,rows)
        return importer.import_csv(self.csv,self.data,**kwargs)
    def test_static_html_and_blocks(self):
        rows=[self.row(abstract="A private-looking <script> tag is text",abstract_source="arXiv API bibliographic metadata"),dict(title="数値積分法",language="ja",authors="鈴木 一郎",year="1980",source_ids="cinii:abc",url="https://example.org/p?x=1&z=2")]
        self.import_rows(rows)
        self.assertEqual(validate(self.data),(2,1))
        out=self.root/"dist";build(self.data,out,"https://example.org/path/")
        index=(out/"all.html").read_text();parser=TableParser();parser.feed(index)
        self.assertEqual(len(parser.rows),2);self.assertEqual(len(parser.headers),4);self.assertEqual(parser.cells,8)
        home=(out/"index.html").read_text();hp=TableParser();hp.feed(home)
        self.assertEqual(len(hp.rows),2);self.assertEqual(hp.rows[0]["id"],next(r["id"] for r in publications(self.data) if r["y"] == 1980))
        for page in (home,index):
            self.assertLess(page.index('id="q"'), page.index("<details>"))
            self.assertIn("AI translations", page.split("<details>")[1].split("</details>")[0])
            self.assertNotIn("data-l", page)
            self.assertNotIn('id="lang"', page)
            self.assertIn('<a href="https://github.com/jukzi/cubature_literatur">GitHub</a></nav>', page)
        self.assertIn('2 recent</span><span class="count-navigation"> / 2 total publications',home)
        self.assertIn(f'<a href="all.html">Load all years:</a> 1964-1980 <span title="Uncompressed HTML page size">({page_size_label((out/"all.html").stat().st_size)})</span>',home)
        self.assertNotIn("Cubature Atlas",home.split("</header>")[0])
        self.assertIn("Cubature Atlas",home.split("<footer>")[1])
        self.assertIn('href="all.html"',home);self.assertIn('src="search.js?v=4"',home);self.assertIn('src="search.js?v=4"',index)
        self.assertEqual(hp.scripts,["search.js?v=4"]);self.assertEqual(parser.scripts,["search.js?v=4"])
        self.assertLess(index.index('<script src="search.js?v=4">'),index.index('<tr id='))
        self.assertNotIn('defer',index.split('<script src="search.js?v=4">')[0])
        self.assertFalse(any(a.get("href", "").startswith("all.html#") for a in hp.anchors))
        self.assertIn("<td>1964<td>", index)
        self.assertIn("<td>1980<td>", home)
        for page, suffix, title, description in (
            (home, "", "Recent research", "Browse recent research"),
            (index, "all.html", "All years", "Search all 2 publications"),
        ):
            self.assertIn(f'<link rel="canonical" href="https://example.org/path/{suffix}">', page)
            self.assertIn(f'<title>Quadrature and cubature bibliography – {title}</title>', page)
            self.assertIn(f'<meta name="description" content="{description}', page)
            self.assertIn('itemtype="https://schema.org/CollectionPage"', page)
        self.assertIn('https://example.org/path/all.html',(out/"sitemap.xml").read_text())
        self.assertNotIn("A private-looking",index);self.assertIn("数値積分法",index)
        self.assertFalse(any(a.get("href")=="https://example.org/p?x=1&z=2" for a in parser.anchors))
        self.assertNotIn("DOI (Crossref)",index);self.assertNotIn("10.1234/abc",index);self.assertNotIn("data-k=",index)
        self.assertEqual(sum("data-d" in r for r in parser.rows),2)
        for attrs in [*parser.rows,*hp.rows]:
            source = out/"details"/(parser.source_ids[int(attrs["data-d"])]+".json")
            self.assertLessEqual(source.stat().st_size,100000)
            item = json.loads(source.read_text())[attrs["id"]]
            self.assertTrue(item["u"])
        links=[link for path in (out/"details").glob("*.json") for entry in json.loads(path.read_text()).values() for link in entry.get("u",[])]
        self.assertIn(["https://example.org/p?x=1&z=2","example.org"],links)
        self.assertIn(["https://doi.org/10.1234/abc","DOI (Crossref)"],links)
        p=next((out/"details").glob("*.json"));self.assertLessEqual(p.stat().st_size,100000)
        r=next(v["b"][0] for v in json.loads(p.read_text()).values() if "b" in v);self.assertIn("<script>",r["t"])
        self.assertEqual(r["lic"],"CC0-1.0")
        build(self.data,out,"https://example.org/path/")
    def test_id_stability_and_completeness(self):
        row=self.row();other=dict(row,source_ids="cinii:abc",doi="",sources="cinii")
        self.import_rows([row,other]);old=list(publications(self.data))
        self.assertEqual(len(old),2)
        self.import_rows([dict(row,title="Updated title"),other]);new=list(publications(self.data))
        self.assertEqual([r["id"] for r in old],[r["id"] for r in new]);self.assertEqual(len(new),2)
        self.assertIn("Updated title",next(r for r in new if r.get("doi"))["alt"])
    def test_no_fabricated_translation_and_license_match(self):
        row=self.row();row.update(title="Формулы кубатуры",language="ru",abstract="Exact licensed abstract",abstract_source="Crossref (CC license indicated)")
        self.import_rows([row]);entry=next(publications(self.data));self.assertNotIn("t",entry);self.assertEqual(entry["o"],row["title"])
        self.assertEqual(validate(self.data),(1,0))
        translation=self.root/"translations.jsonl";translation.write_text(compact(dict(original=row["title"],english="Cubature formulas",provenance="AI translation"))+"\n")
        lic=self.root/"licenses.jsonl";lic.write_text(compact(dict(doi=row["doi"],abstract_source=row["abstract_source"],abstract_sha256=hashlib.sha256(row["abstract"].encode()).hexdigest(),license_url="https://creativecommons.org/licenses/by/4.0/",evidence_url="https://api.crossref.org/works/10.1234/abc",verified=True))+"\n")
        self.import_rows([row],license_map=lic,translation_map=translation);entry=next(publications(self.data));self.assertEqual(entry["t"],"Cubature formulas");self.assertEqual(entry["tr"],"AI translation");self.assertEqual(entry["o"],row["title"])
        self.assertEqual(validate(self.data),(1,1))
        out = self.root / "dist"
        build(self.data, out, "https://example.org/path/")
        for name in ("all.html", "index.html"):
            html = (out / name).read_text()
            self.assertIn("<td>Cubature formulas<td>", html)
            self.assertNotIn("Формулы кубатуры", html)
            self.assertIn("Формулы кубатуры", next((out/"details").glob("*.json")).read_text())
            self.assertNotIn("<small>AI translation</small>", html)
            self.assertNotIn("data-tr=", html)
        self.assertEqual(next(publications(self.data))["tr"], "AI translation")

    def test_shard_format_and_legacy(self):
        self.data.mkdir()
        upper=dict(id="A123456",o="Upper")
        lower=dict(id="a123456",o="Lower")
        path=self.data/"publications.jsonl"
        path.write_text(compact(upper)+"\n"+compact(lower)+"\n")
        self.assertEqual(list(publications(self.data)),[upper,lower])
        path.unlink()
        rows=[dict(id=f"x{i:06}",o="t"*3900) for i in range(140)]
        write_publications(self.data,rows)
        paths=dataset_paths(self.data,"publications")
        self.assertGreater(len(paths),1)
        self.assertTrue(all(p.stat().st_size<=SOFT_BYTES for p in paths))
        self.assertEqual(list(publications(self.data)),rows)
        before=paths[0].read_bytes()
        new=self.root/"stage";new.mkdir()
        write_publications(new,[*rows,upper,lower],self.data)
        self.assertEqual((new/paths[0].name).read_bytes(),before)
        self.assertEqual(list(publications(new)),[*rows,upper,lower])
        write_publications(new,[dict(rows[0],o="t"*60000),*rows[1:]],self.data)
        self.assertTrue(all(p.stat().st_size<=HARD_BYTES for p in dataset_paths(new,"publications")))
        self.assertEqual({r["id"] for r in publications(new)},{r["id"] for r in rows})
        paths[0].unlink()
        with self.assertRaises(ValueError):list(publications(self.data))

    def test_english_inference(self):
        row=self.row();row.pop("language");self.assertEqual(importer.convert(row)["tr"],"source title, English inferred")
        row["title"]="Formules de quadrature pour les fonctions";self.assertNotIn("t",importer.convert(row))
    def test_multiname_language_codes(self):
        for alias, code in (("Dutch; Flemish","nl"), ("Spanish; Castilian","es"), ("Catalan; Valencian","ca")):
            row=self.row()
            row["language"]=alias
            self.assertEqual(importer.convert(row)["l"],[code])
    def test_canonical_field_order(self):
        self.data.mkdir()
        row={"o":"Original","a":["Name"],"id":"abc1234","tr":"AI translation","doi":["10.1234/abc"],"t":"English","y":2025}
        write_publications(self.data,[row])
        stored=next(publications(self.data))
        self.assertEqual(list(stored),["id","t","y","a","doi","o","tr"])
    def test_reject_noncanonical_stored_records(self):
        self.import_rows([self.row()])
        path=dataset_paths(self.data,"publications")[0]
        row=next(publications(self.data))
        for bad in (dict(row,q="legacy search"), dict(reversed(list(row.items()))), dict(row,t="A\n title")):
            path.write_text(compact(bad)+"\n")
            with self.assertRaises(ValueError):validate(self.data)

    def test_title_normalization(self):
        title="Power-Efficient <inline-formula> \n <tex-math notation=\"LaTeX\">$W$ </tex-math>\n </inline-formula>-Band"
        self.assertEqual(clean_title(title),"Power-Efficient $W$-Band")
        self.assertEqual(clean_title("Gauss\n  <i>quadrature</i> for x<sup>2</sup>"),"Gauss quadrature for x^{2}")
        self.assertEqual(clean_title('Sphere <mml:math><mml:msup><mml:mi>S</mml:mi><mml:mn>2</mml:mn></mml:msup></mml:math>'),"Sphere S^{2}")
        row={"id":"abc1234","t":"A   title","o":"A title","tr":"source","alt":["A\n title","Other  title"]}
        self.assertEqual(normalize_record(row),{"id":"abc1234","t":"A title","tr":"source","alt":["Other title"]})
        self.assertEqual(clean_title("x < 2 and y > 3"),"x < 2 and y > 3")
        self.assertNotIn("q",normalize_record({"id":"abc1234","o":"Title","q":"MSC 65D30/65D32","msc":["65D30"]}))
    def test_direct_links_and_missing_title(self):
        row={"id":"abc1234","o":"数値積分法","doi":["10.1234/abc"],
             "u":["https://www.semanticscholar.org/paper/Example/abc","https://arxiv.org/abs/1234.5678"],
             "s":["semantic_scholar:abc","crossref:10.1234/abc","openaire:xyz","openalex:https://openalex.org/W123"],"kw":["unique keyword"],"msc":["65D32"],"alt":["unique alternative"]}
        html=render_row(row,0)
        self.assertIn("<td>数値積分法<td>",html);self.assertNotIn("data-missing-en",html)
        self.assertNotIn("https://",html);self.assertIn("data-d=0",html)
        for term in ("data-k=", "unique keyword", "65D32", "unique alternative", "10.1234/abc"):
            self.assertNotIn(term,html)
        source=next(source_entries([row]))
        urls=[link[0] for link in source["u"]]
        self.assertIn("https://doi.org/10.1234/abc",urls)
        self.assertIn("https://arxiv.org/abs/1234.5678",urls)
        self.assertFalse(any("semanticscholar.org" in url or "openalex.org" in url for url in urls))
        self.assertNotIn("semantic_scholar:abc",html)
        no_link=next(source_entries([{"id":"abc1234","o":"Title","s":["openaire:xyz"],"j":"Journal title"}]))
        self.assertEqual(no_link,{"id":"abc1234","j":"Journal title"})
        self.assertNotIn("Journal title",render_row(no_link,None))
        fallback=next(source_entries([{"id":"abc1234","o":"Title","s":["semantic_scholar:abc"]}]))
        self.assertEqual(fallback["u"][0][0],"https://www.semanticscholar.org/paper/abc")
    def test_no_language_attributes(self):
        for langs in ([], ["en"], ["ja"], ["en", "ja"], ["unknown"]):
            self.assertNotIn("data-l", render_row(dict(id="abc1234", t="English title", o="タイトル", l=langs), None))
        self.assertIn("タイトル", render_row(dict(id="abc1234", o="タイトル", l=["ja"]), None))

    def test_reviewed_related_works_and_scope(self):
        self.import_rows([self.row(), dict(title="Software", authors="A. Example", year="1964", source_ids="crossref:xyz", doi="10.1234/def"),
                          dict(title="Off topic", authors="B. Example", year="2030", source_ids="crossref:other", doi="10.1234/ghi")])
        ids = {row.get("t") or row["o"]: row["id"] for row in publications(self.data)}
        primary = next(i for t, i in ids.items() if t not in ("Software", "Off topic"))
        ledger = self.data / "display_reviews.jsonl"
        group = dict(id=ids["Software"], action="group", primary=primary, reason="Associated release")
        exclude = dict(id=ids["Off topic"], action="exclude", reason="Out of scope")
        ledger.write_text(compact(group)+"\n"+compact(exclude)+"\n")
        out = self.root / "dist"
        build(self.data, out, "https://example.org/path/")
        for name in ("all.html", "index.html"):
            page = (out / name).read_text()
            self.assertNotIn("Off topic", page)
            self.assertIn(ids["Software"], page)
        details = "".join(p.read_text() for p in (out / "details").glob("*.json"))
        self.assertIn("10.1234/abc", details)
        self.assertIn("10.1234/def", details)
        self.assertNotIn("10.1234/ghi", details)
        ledger.rename(self.data / "display_reviews-000001.jsonl")
        ledger = self.data / "display_reviews-000002.jsonl"
        ledger.write_text(compact(group)+"\n")
        with self.assertRaisesRegex(ValueError, "duplicate display review"):
            validate(self.data)
        ledger.write_text(compact(dict(group, id=primary, primary=ids["Software"]))+"\n")
        with self.assertRaisesRegex(ValueError, "visible primaries"):
            validate(self.data)

    def test_evidence_backed_display_aliases_and_literal_quotes(self):
        rows = [self.row(), dict(title="Same paper", authors="A. Example", year="1964", source_ids="crossref:xyz", doi="10.1234/def")]
        self.import_rows(rows)
        first, second = list(publications(self.data))
        alias = dict(alias=second["id"], canonical=first["id"], reason="Same verified publication", evidence="https://example.org/publisher")
        (self.data/"duplicate_aliases.jsonl").write_text(compact(alias)+"\n")
        out = self.root/"dist"
        self.assertEqual(validate(self.data),(2,0))
        build(self.data,out,"https://example.org/path/")
        page = (out/"all.html").read_text()
        self.assertIn(f'<span id={second["id"]}></span>',page)
        parser = TableParser()
        parser.feed(page)
        self.assertEqual(len(parser.rows),1)
        links = [link[0] for p in (out/"details").glob("*.json") for entry in json.loads(p.read_text()).values() for link in entry.get("u",[])]
        self.assertIn("https://doi.org/10.1234/abc",links)
        self.assertIn("https://doi.org/10.1234/def",links)
        self.assertEqual(len(list(publications(self.data))),2)
        text = render_row(dict(id="abc1234", t="L'ère & \"critique\"", o="<tag>", a=["O'Neill"]),None)
        self.assertIn("L'ère &amp; \"critique\"",text)
        self.assertIn("O'Neill",text)
        self.assertNotIn("&lt;tag&gt;",text)

    def test_document_template_rejected_but_inline_math_allowed(self):
        row = dict(id="abc1234", t=r"Generalizing CAS elements in C1\documentclass[12pt]{minimal} \begin{document}C^1", tr="source")
        with self.assertRaisesRegex(ValueError, "full LaTeX document template"):
            validate_pub(row)
        row["t"] = r"Generalizing CAS elements in \(C^1\)-continuous discretizations"
        self.assertEqual(validate_pub(row),row)

    def test_insecure_links_rejected(self):
        for url in ("javascript:alert(1)","https://user:pass@example.org/","https://example.org/\nabc"):
            with self.assertRaises(ValueError):validate_pub(dict(id="abc1234",o="Title",u=[url]))
        row={"id":"aBc1234","o":"<script>evil()</script>","u":["https://example.org/?q=%22"]}
        rendered=render_row(row,None)
        self.assertIn("&lt;script&gt;",rendered);self.assertNotIn("<script>",rendered)
    def test_byte_blocks_and_unknown_license(self):
        data=[dict(id=f"A{i:06}",t="漢字"*18,s="Source",lic="CC0-1.0") for i in range(5)]
        out=self.root/"blocks";mapping=abstract_blocks(data,out,size=350)
        self.assertEqual(len(mapping),5);self.assertGreater(len(set(mapping.values())),1)
        reconstructed={}
        for p in out.glob("*.json"):
            self.assertLessEqual(p.stat().st_size,350);reconstructed.update(json.loads(p.read_text()))
        self.assertEqual(set(reconstructed),set(mapping))
        with self.assertRaises(ValueError):validate_abstract(dict(id="123",t="text",s="unknown",lic="unknown"))
    def test_atlas_status_and_query_count(self):
        self.import_rows([self.row(),dict(title="Other precise numerical quadrature method",authors="J. Example",year="2001",language="en",source_ids="zbmath:abc")])
        rows=sorted(publications(self.data),key=lambda r:not r.get("doi"))
        entries=[dict(citation="A. Example: Quadrature rules on triangles. Journal (1964)",years=["1964"],keys=keys("https://doi.org/10.1234/abc"),source="literature.md:1",status="used",families=[],usage="documentation_method_or_counts",url="https://doi.org/10.1234/abc"),dict(citation="J. Example: Other precise numerical quadrature method. Journal (2001)",years=["2001"],keys=set(),source="content/references.json",status="listed",families=[],usage="reference_list",url="")]
        results,hits=match_atlas(rows,entries,"test-sha")
        self.assertEqual(len(hits),2);self.assertEqual(rows[0]["ca"],"used");self.assertEqual(rows[1]["ca"],"listed")
        self.assertEqual(results[rows[0]["id"]]["evidence"][0]["usage"],"documentation_method_or_counts")
        write_publications(self.data,rows)
        (self.data/"atlas_audit.jsonl").write_text("".join(compact(r)+"\n" for r in results.values()))
        qdir=self.root/"queries";qdir.mkdir();(qdir/"crossref-01.json").write_text(compact(dict(source="crossref",query="quadrature",status="complete")))
        (qdir/"crossref-01.jsonl").write_text(compact(dict(source="crossref",id="10.1234/abc"))+"\n")
        audit=query_counts([dict(source="crossref",query="quadrature",status="complete",retrieved=1)],qdir,rows)
        self.assertEqual(audit[0]["atlas_used"],1);self.assertEqual(audit[0]["atlas_matched"],1)
        self.import_rows([self.row()]);after=next(r for r in publications(self.data) if r.get("doi"));self.assertEqual(after["ca"],"used");self.assertEqual(after["id"],rows[0]["id"])
    def test_cross_record_validation_and_unmanaged_output(self):
        self.import_rows([self.row()]);out=self.root/"existing";out.mkdir();(out/"keep.txt").write_text("keep")
        with self.assertRaises(ValueError):build(self.data,out,"https://example.org/")
        row=next(publications(self.data));row["id"]="OTHER01"
        with dataset_paths(self.data,"publications")[0].open("a") as f:f.write(compact(row)+"\n")
        with self.assertRaises(ValueError):validate(self.data)

if __name__=="__main__":unittest.main()
