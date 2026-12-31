"use strict";
(() => {
  const table = document.querySelector("#publications");
  const form = document.querySelector("#filters");
  const fields = ["q", "from", "to", "lang"].map(id => document.getElementById(id));
  const [query, from, to, language] = fields;
  const count = document.getElementById("count");
  const tbody = table.tBodies[0];
  const rows = [];
  let loading = document.readyState === "loading" && typeof MutationObserver !== "undefined";
  const expected = Number(count.dataset.total) || 0;
  let visibleCount = 0, filtering = false;
  const initial = new URLSearchParams(location.search);
  for (const field of fields) if (initial.has(field.id)) field.value = initial.get(field.id);
  form.hidden = false;
  // The parser runs this short script before the first publication row.
  // Therefore the search form is usable while the remaining HTML streams in.
  const abstractHeading = document.createElement("th");
  abstractHeading.scope = "col";
  abstractHeading.textContent = "Abstract";
  table.tHead.rows[0].append(abstractHeading);
  function addAbstractLink(row) {
    if (!row.dataset.b) return;
    const cell = row.insertCell();
    const link = document.createElement("a");
    link.href = `#abstract-${row.id}`;
    link.className = "abstract-link";
    link.dataset.block = row.dataset.b;
    link.dataset.id = row.id;
    link.textContent = "Show";
    link.setAttribute("aria-expanded", "false");
    cell.append(link);
  }
  // Sort the existing DOM, preserving filters, links and opened abstracts.
  const collator = new Intl.Collator("en", {numeric: true, sensitivity: "base"});
  const headings = [...table.tHead.rows[0].children];
  let sortColumn = -1, sortAscending = true;
  headings.forEach((heading, column) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "sort-heading";
    button.disabled = loading;
    button.textContent = heading.textContent;
    heading.replaceChildren(button);
    button.addEventListener("click", () => {
      if (loading) return;
      sortAscending = sortColumn === column ? !sortAscending : column !== 1;
      sortColumn = column;
      headings.forEach((h, i) => h.setAttribute("aria-sort",
        i === column ? (sortAscending ? "ascending" : "descending") : "none"));
      const sortable = Array.from(rows, (row, index) => {
        const cell = row.cells[column];
        let key = cell?.textContent.trim() || "";
        if (column === 1) key = Number(row.cells[1].textContent) || "";
        if (column === 5) key = row.dataset.b ? "1" : "";
        const next = row.nextElementSibling;
        return {row, index, key, detail: next?.classList.contains("abstract-detail") ? next : null};
      });
      sortable.sort((a, b) => {
        // Unknown/empty values belong after known values in both directions.
        if (a.key === "" || b.key === "") return (a.key === "") - (b.key === "") || a.index - b.index;
        const cmp = column === 1 ? a.key - b.key : collator.compare(a.key, b.key);
        return (sortAscending ? cmp : -cmp) || a.index - b.index;
      });
      const fragment = document.createDocumentFragment();
      for (const {row, detail} of sortable) {
        fragment.append(row);
        if (detail) fragment.append(detail);
      }
      tbody.append(fragment);
    });
  });
  let generation = 0;
  let timer;
  const fold = value => value.normalize("NFKD").replace(/\p{M}/gu, "").toLocaleLowerCase();
  // Recover searchable source and DOI identifiers from actual links instead
  // of storing them again in each row. Preserve provider:id queries too.
  const providers = Object.entries({"arXiv":"arxiv", "Crossref":"crossref", "OpenAlex":"openalex", "zbMATH Open":"zbmath", "DataCite":"datacite", "Semantic Scholar":"semantic_scholar", "J-STAGE (JST)":"jstage", "CiNii Research":"cinii", "OpenAIRE":"openaire", "HAL":"hal", "Cubature Atlas":"atlas"});
  function linkSearch(cell) {
    const parts = [];
    for (const link of cell.querySelectorAll("a[href]")) {
      const href = link.getAttribute("href");
      let decoded = href;
      try { decoded = decodeURIComponent(href); } catch { /* malformed encoding: retain raw URL */ }
      parts.push(href, decoded);
      for (const [label, provider] of providers) {
        if (!link.textContent.includes(label)) continue;
        let identifier = decoded;
        if (provider === "crossref" || provider === "datacite") {
          if (decoded.startsWith("https://doi.org/")) identifier = decoded.slice(16);
        } else if (provider === "arxiv") {
          if (decoded.startsWith("https://arxiv.org/abs/")) identifier = decoded.slice(22);
        } else if (provider === "semantic_scholar") {
          if (decoded.startsWith("https://www.semanticscholar.org/paper/")) identifier = decoded.split("/").at(-1);
        }
        parts.push(`${provider}:${identifier}`, `${provider}:${decoded}`);
      }
    }
    return parts.join(" ");
  }
  function matches(row, tokens, lo, hi, lang) {
    const year = Number(row.cells[1].textContent);
    if ((lo && (!year || year < lo)) || (hi && (!year || year > hi))) return false;
    if (lang && !(row.dataset.l || "unknown").split(" ").includes(lang)) return false;
    if (tokens.length) {
      // Do not cache a duplicate search corpus: use text already in the HTML.
      // The abstract cell is excluded so loading it cannot change search results.
      const text = [...row.cells].slice(0, 5).map(cell => cell.textContent).join(" ") + " " + (row.dataset.k || "");
      const folded = fold(text);
      if (!tokens.every(token => folded.includes(token))) {
        const linked = fold(linkSearch(row.cells[3]));
        if (!tokens.every(token => folded.includes(token) || linked.includes(token))) return false;
      }
    }
    return true;
  }
  function state() {
    return {tokens: fold(query.value.trim()).split(/\s+/).filter(Boolean),
      lo: Number(from.value), hi: Number(to.value), lang: language.value};
  }
  function apply(row, criteria) {
    const {tokens,lo,hi,lang} = criteria;
    const show = matches(row, tokens, lo, hi, lang);
    if (row.hidden === show) row.hidden = !show;
    const detail = row.nextElementSibling;
    if (detail && detail.classList.contains("abstract-detail")) {
      detail.hidden = !show || detail.dataset.open !== "yes";
    }
    return show;
  }
  function updateCount() {
    const n = rows.length.toLocaleString("en-US");
    count.textContent = loading
      ? `${visibleCount.toLocaleString("en-US")} of ${n} loaded · Loading ${expected ? expected.toLocaleString("en-US") : "more"} publications…`
      : `${visibleCount.toLocaleString("en-US")} of ${n} publications`;
  }
  const registered = new WeakSet();
  function register(row, criteria) {
    if (registered.has(row) || row.cells.length < 5) return;
    registered.add(row);
    rows.push(row);
    addAbstractLink(row);
    if (apply(row,criteria) && !filtering) visibleCount++;
  }
  function run(updateURL = true) {
    const mine = ++generation;
    const criteria = state();
    if (updateURL) {
      const url = new URL(location.href);
      for (const field of fields) {
        if (field.value) url.searchParams.set(field.id, field.value);
        else url.searchParams.delete(field.id);
      }
      history.replaceState(null, "", url);
    }
    let index = 0, visible = 0;
    filtering = true;
    count.textContent = "Filtering…";
    function step() {
      if (mine !== generation) return;
      const end = Math.min(index + 1200, rows.length);
      for (; index < end; index++) if (apply(rows[index],criteria)) visible++;
      if (index < rows.length) requestAnimationFrame(step);
      else {
        filtering = false;
        visibleCount = visible;
        updateCount();
      }
    }
    requestAnimationFrame(step);
  }
  function schedule() {
    ++generation;
    filtering = true;
    clearTimeout(timer);
    timer = setTimeout(run, 180);
  }
  form.addEventListener("input", schedule);
  form.addEventListener("reset", () => { setTimeout(schedule, 0); });
  form.addEventListener("submit", event => { event.preventDefault(); clearTimeout(timer); run(); });

  // A streaming parser can expose a newly started TR before its five cells
  // have been parsed. Register it only after the next publication row starts,
  // or once DOMContentLoaded confirms that the last row is complete.
  let pending = null;
  let observer = null;
  if (loading) {
    observer = new MutationObserver(records => {
      const criteria = state();
      for (const record of records) for (const node of record.addedNodes) {
        if (node.nodeType !== 1 || !node.matches("tr[id]") ||
            node.classList.contains("abstract-detail") || registered.has(node)) continue;
        if (pending) register(pending,criteria);
        pending = node;
      }
      if (!filtering) updateCount();
    });
    observer.observe(tbody,{childList:true});
    document.addEventListener("DOMContentLoaded", () => {
      observer.disconnect();
      // The final parser batch may not have been delivered before this event.
      // Reconcile exactly once and then allow sorting after loading completes.
      const criteria = state();
      for (const row of table.querySelectorAll("tbody tr[id]")) {
        if (!row.classList.contains("abstract-detail")) register(row,criteria);
      }
      loading = false;
      headings.forEach(h => { h.firstElementChild.disabled = false; });
      if (!filtering) updateCount();
    }, {once:true});
    updateCount();
  } else {
    const criteria = state();
    for (const row of table.querySelectorAll("tbody tr[id]")) register(row,criteria);
    updateCount();
  }

  const blocks = new Map();
  function getBlock(id) {
    if (!/^[0-9a-f]{20}$/.test(id)) return Promise.reject(Error("Invalid abstract block ID"));
    if (!blocks.has(id)) {
      blocks.set(id, fetch(`abstracts/${id}.json`).then(response => {
        if (!response.ok) throw Error(`HTTP ${response.status}`);
        return response.json();
      }).catch(error => { blocks.delete(id); throw error; }));
    }
    return blocks.get(id);
  }
  table.addEventListener("click", async event => {
    const link = event.target.closest("a.abstract-link");
    if (!link) return;
    event.preventDefault();
    if (link.dataset.loading === "yes") return;
    const row = link.closest("tr");
    let detail = row.nextElementSibling;
    if (!detail || !detail.classList.contains("abstract-detail")) {
      detail = document.createElement("tr");
      detail.id = `abstract-${row.id}`;
      detail.className = "abstract-detail";
      detail.hidden = true;
      const cell = detail.insertCell();
      cell.colSpan = 6;
      const body = document.createElement("div");
      body.className = "abstract-body";
      cell.append(body);
      row.after(detail);
      link.setAttribute("aria-controls", detail.id);
    }
    const body = detail.cells[0].firstElementChild;
    if (detail.dataset.open === "yes") {
      detail.hidden = true;
      detail.dataset.open = "no";
      link.textContent = "Show";
      link.setAttribute("aria-expanded", "false");
      return;
    }
    if (body.dataset.loaded !== "yes") {
      link.dataset.loading = "yes";
      link.textContent = "Loading…";
      try {
        const block = await getBlock(link.dataset.block);
        if (!Object.hasOwn(block, link.dataset.id)) throw Error("Missing abstract");
        const entry = block[link.dataset.id];
        if (typeof entry.t !== "string") throw Error("Invalid abstract");
        body.replaceChildren(document.createTextNode(entry.t));
        const attribution = document.createElement("small");
        attribution.className = "abstract-meta";
        attribution.textContent = `Source: ${entry.s} · License: ${entry.lic}`;
        body.append(attribution);
        body.dataset.loaded = "yes";
      } catch (error) {
        body.textContent = "Abstract unavailable. Close and reopen to retry.";
      } finally {
        link.dataset.loading = "no";
      }
    }
    detail.dataset.open = "yes";
    detail.hidden = row.hidden;
    link.textContent = "Hide";
    link.setAttribute("aria-expanded", "true");
  });
})();
