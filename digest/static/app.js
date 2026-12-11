"use strict";
const kind = document.getElementById("kind"), repo = document.getElementById("repo");
if (kind && repo) {
  kind.parentElement.hidden = false;
  const apply = () => {
    let shown = 0;
    for (const e of document.querySelectorAll(".entry")) {
      e.hidden = Boolean((kind.value && e.dataset.kind !== kind.value) || (repo.value && e.dataset.repo !== repo.value));
      if (!e.hidden) shown++;
    }
    document.getElementById("nomatch").hidden = shown > 0;
  };
  kind.addEventListener("change", apply);
  repo.addEventListener("change", apply);
  apply();
}

const q = document.getElementById("q");
if (q) {
  const status = document.getElementById("status"), list = document.getElementById("results"), LIMIT = 100;
  const load = fetch("search.json").then(r => { if (!r.ok) throw new Error(r.status); return r.json(); })
    .then(rows => rows.map(r => ({ ...r, hay: `${r.repo} #${r.number} ${r.kind} ${r.title} ${r.text}`.toLowerCase() })));
  const show = async () => {
    const words = q.value.toLowerCase().split(/\s+/).filter(Boolean);
    let rows;
    try { rows = await load; } catch { status.textContent = "Could not load the archive. Reload to try again."; return; }
    list.replaceChildren();
    if (!words.length) { status.textContent = `${rows.length} pull requests to search.`; return; }
    const hits = rows.filter(r => words.every(w => r.hay.includes(w))).sort((a, b) => b.top - a.top);
    status.textContent = hits.length > LIMIT ? `${hits.length} results, showing ${LIMIT}.` : `${hits.length} results.`;
    for (const r of hits.slice(0, LIMIT)) {
      const li = document.createElement("li"), meta = document.createElement("span"), a = document.createElement("a");
      meta.className = "meta";
      meta.textContent = `${r.date} · ${r.repo} #${r.number}${r.top ? " · featured" : ""}`;
      a.href = r.url;
      a.textContent = r.text;
      li.append(meta, a);
      list.append(li);
    }
  };
  q.addEventListener("input", show);
  show();
}
