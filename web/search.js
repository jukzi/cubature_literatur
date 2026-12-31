"use strict";
(() => {
  const table = document.querySelector("#publications");
  const form = document.querySelector("#filters");
  const fields = ["q", "from", "to", "lang", "status"].map(id => document.getElementById(id));
  const [query, from, to, language, status] = fields;
  const count = document.getElementById("count");
  const rows = table.querySelectorAll("tbody tr[id]");
  const total = rows.length;
  const initial = new URLSearchParams(location.search);
  for (const field of fields) if (initial.has(field.id)) field.value = initial.get(field.id);
  form.hidden = false;
  const abstractRows = table.querySelectorAll("tr[data-b]");
  if (abstractRows.length) {
    const heading = document.createElement("th");
    heading.scope = "col";
    heading.textContent = "Abstract";
    table.tHead.rows[0].append(heading);
    for (const row of abstractRows) {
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
  }
  // Sort the existing DOM, preserving filters, links and opened abstracts.
  const collator = new Intl.Collator("en", {numeric: true, sensitivity: "base"});
  const headings = [...table.tHead.rows[0].children];
  const tbody = table.tBodies[0];
  let sortColumn = -1, sortAscending = true;
  headings.forEach((heading, column) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "sort-heading";
    button.textContent = heading.textContent;
    heading.replaceChildren(button);
    button.addEventListener("click", () => {
      sortAscending = sortColumn === column ? !sortAscending : column !== 1;
      sortColumn = column;
      headings.forEach((h, i) => h.setAttribute("aria-sort",
        i === column ? (sortAscending ? "ascending" : "descending") : "none"));
      const sortable = Array.from(rows, (row, index) => {
        const cell = row.cells[column];
        let key = cell?.textContent.trim() || "";
        if (column === 1) key = Number(row.cells[1].textContent) || "";
        if (column === 0 && row.dataset.missingEn === "1") key = "";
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
  function matches(row, tokens, lo, hi, lang, quality) {
    const year = Number(row.cells[1].textContent);
    if ((lo && (!year || year < lo)) || (hi && (!year || year > hi))) return false;
    if (lang && !(row.dataset.l || "unknown").split(" ").includes(lang)) return false;
    if (quality && quality !== row.dataset.q) return false;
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
  function run(updateURL = true) {
    const mine = ++generation;
    const tokens = fold(query.value.trim()).split(/\s+/).filter(Boolean);
    const lo = Number(from.value), hi = Number(to.value), lang = language.value, quality = status.selectedOptions[0]?.dataset.q || "";
    if (updateURL) {
      const url = new URL(location.href);
      for (const field of fields) {
        if (field.value) url.searchParams.set(field.id, field.value);
        else url.searchParams.delete(field.id);
      }
      history.replaceState(null, "", url);
    }
    let index = 0, visible = 0;
    count.textContent = "Filtering…";
    function step() {
      if (mine !== generation) return;
      const end = Math.min(index + 1200, total);
      for (; index < end; index++) {
        const row = rows[index];
        const show = matches(row, tokens, lo, hi, lang, quality);
        if (row.hidden === show) row.hidden = !show;
        const detail = row.nextElementSibling;
        if (detail && detail.classList.contains("abstract-detail")) {
          detail.hidden = !show || detail.dataset.open !== "yes";
        }
        if (show) visible++;
      }
      if (index < total) requestAnimationFrame(step);
      else count.textContent = `${visible.toLocaleString("en-US")} of ${total.toLocaleString("en-US")} publications`;
    }
    requestAnimationFrame(step);
  }
  function schedule() {
    ++generation;
    clearTimeout(timer);
    timer = setTimeout(run, 180);
  }
  form.addEventListener("input", schedule);
  form.addEventListener("reset", () => { setTimeout(schedule, 0); });
  form.addEventListener("submit", event => { event.preventDefault(); clearTimeout(timer); run(); });
  if (fields.some(field => field.value)) run(false);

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
