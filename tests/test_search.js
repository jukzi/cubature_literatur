/* Exercise the dependency-free frontend with a small DOM contract fixture. */
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
class Element {
  constructor(tag, text = "") {
    this.tag = tag; this.textContent = text; this.dataset = {}; this.hidden = false;
    this.children = []; this.attributes = {}; this.events = {};
    this.classList = {contains: name => this.className === name};
  }
  append(child) {
    if (child.tag === "fragment") { for (const node of child.children) this.append(node); return; }
    if (child.parent?.children?.includes(child)) child.parent.children = child.parent.children.filter(c => c !== child);
    this.children.push(child); child.parent = this;
    if (this.tag === "tbody") this.children.forEach((c,i) => c.nextElementSibling=this.children[i+1]);
  }
  setAttribute(name, value) { this.attributes[name] = value; }
  getAttribute(name) { return this.attributes[name]; }
  querySelectorAll(selector) { return selector === "a[href]" ? this.children.filter(c=>c.tag === "a") : []; }
  get firstElementChild() { return this.children[0]; }
  replaceChildren(...children) { this.children = children; this.textContent = children.map(c => c.textContent).join(""); }
  addEventListener(name, fn) { this.events[name] = fn; }
  closest(selector) {
    if (selector === "a.abstract-link" || selector === "a.source-link") return this.className === selector.slice(2) ? this : null;
    if (selector === "tr") return this.parent?.parent;
    return null;
  }
}
class Row extends Element {
  constructor(id, dataset, text) { super("tr"); this.id=id; this.dataset=dataset; this.cells=text.map(t=>{const cell=new Element("td",t);cell.parent=this;return cell;}); }
  insertCell() { const cell=new Element("td"); cell.parent=this; this.cells.push(cell); return cell; }
  after(child) { child.nextElementSibling=this.nextElementSibling; this.nextElementSibling=child;
    if (this.parent?.tag === "tbody") { this.parent.children.splice(this.parent.children.indexOf(this)+1,0,child); child.parent=this.parent; }
  }
}
(async () => {
  const block = "0123456789abcdef0123";
  const sourceBlock = "abcdef0123456789abcd";
  const first=new Row("xGhz2sF",{k:"orthogonal weights 10.1234/abc",b:"0",s:"0"},["Gaussian quadrature","1964","Ada Example","",""]);
  const second=new Row("abC1234",{l:"ja",s:"0"},["","1980","鈴木 一郎","","数値積分法"]);
  first.nextElementSibling=second;
  const table=new Element("table");table.dataset.langDefault="en";table.dataset.sources=sourceBlock;table.dataset.abstracts=block;table.tHead={rows:[new Element("tr")]};
  for (const label of ["Title (EN)","Year","Authors","Source (link)","Original Title"]) table.tHead.rows[0].append(new Element("th",label));
  const tbody=new Element("tbody");tbody.append(first);tbody.append(second);table.tBodies=[tbody];
  table.querySelectorAll = selector => selector.includes("data-b") ? [first] : [first,second];
  const fields={};for(const id of ["q","from","to","lang"])fields[id]=Object.assign(new Element("input"),{id,value:""});
  fields.count=new Element("p");fields.filters=new Element("form");fields.filters.hidden=true;
  const document={querySelector:s=>s==="#publications"?table:fields.filters,getElementById:id=>fields[id],createElement:tag=>tag==="tr"?new Row("",{},[]):new Element(tag),createTextNode:text=>new Element("text",text),createDocumentFragment:()=>new Element("fragment")};
  let requests=0, sourceRequests=0;
  vm.runInNewContext(fs.readFileSync("web/search.js","utf8"),{document,URL,URLSearchParams,location:{href:"https://example.test/",search:""},history:{replaceState(){}},setTimeout:fn=>{fn();return 1},clearTimeout(){},requestAnimationFrame:fn=>fn(),fetch:async url=>{if(url===`sources/${sourceBlock}.json`){sourceRequests++;return {ok:true,json:async()=>({xGhz2sF:{u:[["https://doi.org/10.1234/abc","DOI (Crossref)"],["javascript:alert(1)","bad"]],j:"<script>Journal</script>"},abC1234:{j:"Second journal"}})}}assert.equal(url,`abstracts/${block}.json`);requests++;return {ok:true,json:async()=>({xGhz2sF:{t:"<script>literal text</script>",s:"arXiv",lic:"CC0-1.0"}})}}});
  assert.equal(fields.filters.hidden,false);assert.equal(table.tHead.rows[0].children[5].textContent,"Abstract");assert.equal(first.cells.length,6);assert.equal(second.cells.length,5);assert.equal(requests,0);assert.equal(sourceRequests,0);assert.equal(fields.count.textContent,"2 publications");
  fields.q.value="鈴木";fields.filters.events.input();assert.equal(first.hidden,true);assert.equal(second.hidden,false);assert.match(fields.count.textContent,/1 of 2/);
  fields.q.value="crossref:10.1234/abc";fields.filters.events.input();assert.equal(first.hidden,true);assert.equal(second.hidden,true);
  fields.q.value="orthogonal weights";fields.filters.events.input();assert.equal(first.hidden,true);assert.equal(second.hidden,true);
  fields.q.value="Gaussian quadrature";fields.filters.events.input();assert.equal(first.hidden,false);assert.equal(second.hidden,true);
  fields.q.value="";fields.from.value="1970";fields.filters.events.input();assert.equal(first.hidden,true);assert.equal(second.hidden,false);
  fields.from.value="";fields.filters.events.reset();assert.equal(first.hidden,false);assert.equal(second.hidden,false);
  assert.equal(sourceRequests,0);
  const sourceLink=first.cells[3].children[0];await table.events.click({target:sourceLink,preventDefault(){}});
  assert.equal(sourceRequests,1);const sourceBody=first.cells[3].children[1];
  assert.equal(sourceBody.children[0].href,"https://doi.org/10.1234/abc");
  assert.equal(sourceBody.children[1].textContent,"<script>Journal</script>");
  assert.equal(sourceBody.children.length,2);
  await table.events.click({target:sourceLink,preventDefault(){}});assert.equal(sourceBody.hidden,true);
  await table.events.click({target:sourceLink,preventDefault(){}});assert.equal(sourceRequests,1);assert.equal(sourceBody.hidden,false);
  await table.events.click({target:second.cells[3].children[0],preventDefault(){}});assert.equal(sourceRequests,1);
  assert.equal(second.cells[3].children[1].children[0].textContent,"Second journal");
  const link=first.cells[5].children[0];await table.events.click({target:link,preventDefault(){}});
  assert.equal(requests,1);const detail=first.nextElementSibling;const body=detail.cells[0].firstElementChild;assert.equal(body.textContent,"<script>literal text</script>");assert.equal(detail.hidden,false);
  await table.events.click({target:link,preventDefault(){}});assert.equal(detail.hidden,true);
  await table.events.click({target:link,preventDefault(){}});assert.equal(requests,1);
  const yearSort=table.tHead.rows[0].children[1].children[0];
  yearSort.events.click();assert.deepEqual(tbody.children.map(c=>c.id),[second.id,first.id,detail.id]);
  assert.equal(table.tHead.rows[0].children[1].attributes["aria-sort"],"descending");
  yearSort.events.click();assert.deepEqual(tbody.children.map(c=>c.id),[first.id,detail.id,second.id]);
  assert.equal(table.tHead.rows[0].children[1].attributes["aria-sort"],"ascending");
  fields.lang.value="en";fields.filters.events.input();assert.equal(first.hidden,false);assert.equal(second.hidden,true);assert.equal(detail.hidden,false);
  fields.lang.value="ja";fields.filters.events.input();assert.equal(first.hidden,true);assert.equal(detail.hidden,true);assert.equal(second.hidden,false);
  // Simulate the parser streaming rows one at a time, including a partial
  // row at a network chunk boundary and an early user search.
  for (const expected of [3,4]) {
    const streamingTable=new Element("table");
    streamingTable.dataset.langDefault="en";
    streamingTable.tHead={rows:[new Element("tr")]};
    for(const label of ["Title (EN)","Year","Authors","Source","Original"]) streamingTable.tHead.rows[0].append(new Element("th",label));
    const streamBody=new Element("tbody");streamingTable.tBodies=[streamBody];
    streamingTable.querySelectorAll=()=>streamBody.children.filter(r=>r.tag==="tr");
    const f={};for(const id of ["q","from","to","lang"])f[id]=Object.assign(new Element("input"),{id,value:""});
    f.count=new Element("p");f.count.dataset.total=String(expected);f.filters=new Element("form");f.filters.hidden=true;
    let callback, complete;
    const doc={readyState:"loading",querySelector:s=>s==="#publications"?streamingTable:f.filters,getElementById:id=>f[id],
      createElement:tag=>tag==="tr"?new Row("",{},[]):new Element(tag),createDocumentFragment:()=>new Element("fragment"),
      createTextNode:text=>new Element("text",text),addEventListener:(name,fn)=>{if(name==="DOMContentLoaded")complete=fn;}};
    class Observer {constructor(fn){callback=fn;} observe(){} disconnect(){}}
    vm.runInNewContext(fs.readFileSync("web/search.js","utf8"),{document:doc,MutationObserver:Observer,
      URL,URLSearchParams,location:{href:"https://example.test/",search:""},history:{replaceState(){}},
      setTimeout:fn=>{fn();return 1},clearTimeout(){},requestAnimationFrame:fn=>fn()});
    const add=(id,cells)=>{const r=new Row(id,{},cells);r.nodeType=1;r.matches=s=>s==="tr[id]";streamBody.append(r);callback([{addedNodes:[r]}]);return r;};
    assert.equal(f.filters.hidden,false);
    assert.equal(f.count.textContent,`0 of ${expected} publications loaded…`);
    const a=add("AAA1234",["Gaussian quadrature","1964","Ada","DOI",""]);
    const b=add("BBB1234",["Numerical integration","2000"]);
    f.q.value="quadrature";f.filters.events.input();
    assert.equal(f.count.textContent,`1 match · 1 of ${expected} publications loaded…`);assert.equal(a.hidden,false);
    assert.equal(streamingTable.tHead.rows[0].children[1].children[0].disabled,true);
    for(const value of ["Bob","DOI",""])b.cells.push(new Element("td",value));
    const c=add("CCC1234",["Cubature quadrature","2025","Charlie","DOI",""]);
    c.dataset.l="";
    assert.equal(b.hidden,true);assert.equal(f.count.textContent,`1 match · 2 of ${expected} publications loaded…`);
    complete();
    assert.equal(c.hidden,false);assert.equal(f.count.textContent,expected === 3 ? "2 of 3 publications" : "2 matches · 3 of 4 publications loaded (incomplete). Reload to try again.");
    const sort=streamingTable.tHead.rows[0].children[1].children[0];assert.equal(sort.disabled,false);sort.events.click();
    assert.deepEqual(streamBody.children.map(r=>r.id),["CCC1234","BBB1234","AAA1234"]);
    f.lang.value="en";f.filters.events.input();assert.equal(a.hidden,false);assert.equal(c.hidden,true);
    f.lang.value="unknown";f.filters.events.input();assert.equal(a.hidden,true);assert.equal(c.hidden,false);
  }
  console.log("DOM contract: multilingual, visible-field/year filtering, excluding hidden metadata, generated abstract links, lazy/cache sources and abstracts, literal text, visibility OK");
})().catch(err=>{console.error(err);process.exitCode=1;});
