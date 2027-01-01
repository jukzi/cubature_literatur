"use strict";
(() => {
  const table = document.querySelector("#publications");
  const form = document.querySelector("#filters");
  const fields = ["q", "from", "to", "lang"].map(id => document.getElementById(id));
  const [query, from, to, language] = fields;
  const count = document.getElementById("count");
  const tbody = table.tBodies[0];
  const sourceIds = (table.dataset.sources || "").split(" ");
  const abstractIds = (table.dataset.abstracts || "").split(" ");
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
  function addSourceLink(row) {
    if (!row.dataset.s) return;
    const link = document.createElement("a");
    link.href = `#source-${row.id}`;
    link.className = "source-link";
    link.textContent = "Show";
    link.setAttribute("aria-expanded", "false");
    row.cells[3].append(link);
  }
  // Sort the existing DOM, preserving filters, links and opened abstracts.
  const collator = new Intl.Collator("en", {numeric: true, sensitivity: "base"});
  const headings = [...table.tHead.rows[0].children];
  let sortColumn = -1, sortAscending = true;
  headings.forEach((heading, column) => {
    // Source text is deliberately absent until expanded.
    if (column === 3) return;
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
  function matches(row, tokens, lo, hi, lang) {
    const year = Number(row.cells[1].textContent);
    if ((lo && (!year || year < lo)) || (hi && (!year || year > hi))) return false;
    if (lang) {
      // New pages omit the default en marker. A bare data-l denotes an
      // unknown source language even when a translated English title exists.
      // Old cached pages retain their original missing-is-unknown behavior.
      const langs = row.dataset.l === undefined
        ? (table.dataset.langDefault === "en" && row.cells[0].textContent.trim() ? "en" : "unknown")
        : (row.dataset.l || "unknown");
      if (!langs.split(" ").includes(lang)) return false;
    }
    if (tokens.length) {
      // Source and abstract content is excluded even after expansion, so
      // search results remain independent of which records were opened.
      const text = [0,1,2,4].map(i => row.cells[i].textContent).join(" ");
      const folded = fold(text);
      if (!tokens.every(token => folded.includes(token))) return false;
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
    const visible = visibleCount.toLocaleString("en-US");
    const total = expected.toLocaleString("en-US");
    const criteria = state();
    const filtered = criteria.tokens.length || criteria.lo || criteria.hi || criteria.lang;
    const matchesText = filtered ? `${visible} ${visibleCount === 1 ? "match" : "matches"} · ` : "";
    if (loading) {
      count.textContent = matchesText + (expected
        ? `${n} of ${total} publications loaded…`
        : `${n} publications loaded…`);
    } else if (expected && rows.length !== expected) {
      count.textContent = matchesText + `${n} of ${total} publications loaded (incomplete). Reload to try again.`;
    } else {
      count.textContent = filtered ? `${visible} of ${n} publications` : `${n} publications`;
    }
  }
  const registered = new WeakSet();
  function register(row, criteria) {
    if (registered.has(row) || row.cells.length < 5) return;
    registered.add(row);
    rows.push(row);
    addSourceLink(row);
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
      headings.forEach((h, i) => { if (i !== 3) h.firstElementChild.disabled = false; });
      if (!filtering) updateCount();
    }, {once:true});
    updateCount();
  } else {
    const criteria = state();
    for (const row of table.querySelectorAll("tbody tr[id]")) register(row,criteria);
    updateCount();
  }

  const blocks = new Map();
  function getBlock(kind, id) {
    if (!/^[0-9a-f]{20}$/.test(id)) return Promise.reject(Error("Invalid block ID"));
    const key = `${kind}/${id}`;
    if (!blocks.has(key)) {
      blocks.set(key, fetch(`${key}.json`).then(response => {
        if (!response.ok) throw Error(`HTTP ${response.status}`);
        return response.json();
      }).catch(error => { blocks.delete(key); throw error; }));
    }
    return blocks.get(key);
  }
  async function toggleSource(link) {
    if (link.dataset.loading === "yes") return;
    const row = link.closest("tr");
    const cell = row.cells[3];
    let body = cell.children[1];
    if (!body) {
      body = document.createElement("div");
      body.className = "source-body";
      body.id = `source-${row.id}`;
      cell.append(body);
      link.setAttribute("aria-controls", body.id);
    }
    if (link.getAttribute("aria-expanded") === "true") {
      body.hidden = true;
      link.textContent = "Show";
      link.setAttribute("aria-expanded", "false");
      return;
    }
    link.setAttribute("aria-expanded", "true");
    body.hidden = false;
    if (body.dataset.loaded !== "yes") {
      link.dataset.loading = "yes";
      link.textContent = "Loading…";
      body.textContent = "";
      try {
        const block = await getBlock("sources", sourceIds[Number(row.dataset.s)]);
        if (!Object.hasOwn(block, row.id)) throw Error("Missing source");
        const entry = block[row.id];
        for (const [url, label] of entry.u || []) {
          // Defense in depth: no HTML injection or non-HTTP(S) URLs.
          const parsed = new URL(url);
          if (!["http:", "https:"].includes(parsed.protocol) || parsed.username || parsed.password) continue;
          const anchor = document.createElement("a");
          anchor.href = url;
          anchor.textContent = label;
          if (body.children.length) body.append(document.createTextNode(" · "));
          body.append(anchor);
        }
        if (typeof entry.j === "string") {
          const venue = document.createElement("small");
          venue.textContent = entry.j;
          body.append(venue);
        }
        body.dataset.loaded = "yes";
      } catch (error) {
        body.textContent = "Source unavailable. Close and reopen to retry.";
      } finally {
        link.dataset.loading = "no";
      }
    }
    link.textContent = "Hide";
  }
  table.addEventListener("click", async event => {
    const source = event.target.closest("a.source-link");
    if (source) {
      event.preventDefault();
      await toggleSource(source);
      return;
    }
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
        // Compact numeric indices reference one shared list of content hashes.
        // Accept older generated pages with a full hash during a cache transition.
        const index = link.dataset.block;
        const blockId = /^[0-9a-f]{20}$/.test(index) ? index : abstractIds[Number(index)];
        const block = await getBlock("abstracts", blockId);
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
