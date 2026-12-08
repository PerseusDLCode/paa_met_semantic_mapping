"""Build docs/diagnostics.html: the diagnostics page for GitHub Pages, where there is no Python server.

Takes diagnostics/index.html as it is, swaps its fetch('/api/...') calls for the browser back end in
diagnostics/static_backend.js (a port of server.py, models.py, staging.py and the aat.py lookup), injects
the AAT tables from met_harvester/aat.py, and adapts the few controls that point at local files.

    python diagnostics/build_static.py

Run it again whenever index.html, static_backend.js, staging.py, models.py or the AAT tables change.
The local server (python diagnostics/server.py) is unaffected.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
from met_harvester import aat  # noqa: E402

OUT = ROOT / "docs" / "diagnostics.html"


def swap(html: str, old: str, new: str) -> str:
    if old not in html:
        raise SystemExit(f"build_static: expected text not found in index.html, update the build script:\n{old[:120]}")
    return html.replace(old, new, 1)


def build() -> str:
    """The text of docs/diagnostics.html, built from the current sources."""
    html = (HERE / "index.html").read_text(encoding="utf-8")
    tables = {"cultures": aat.CULTURES, "materials": aat.MATERIALS, "object_types": aat.OBJECT_TYPES,
              "classifications": aat.CLASSIFICATIONS}
    backend = (HERE / "static_backend.js").read_text(encoding="utf-8").replace(
        "/*AAT_TABLES*/null", json.dumps(tables, ensure_ascii=False, separators=(",", ":")))

    html = swap(html, "<title>Met harvest diagnostics</title>",
                "<title>Met harvest diagnostics (in the browser)</title>")
    html = swap(html, "</style>", """.site{display:flex;gap:.9rem;font-size:.9rem}
.banner{background:var(--soft);border:0;border-radius:6px;padding:.5rem .8rem;margin:0 0 1rem;max-width:80ch;color:var(--ink-2);font-size:.9rem}
.filebtn{position:relative;display:inline-block;background:var(--white);border:1px solid var(--ink-3);border-radius:3px;padding:.3rem .8rem;cursor:pointer}
.filebtn input{position:absolute;inset:0;opacity:0;cursor:pointer}.filebtn:focus-within{outline:2px solid var(--blue);outline-offset:2px}
</style>""")
    html = swap(html, '<body>\n',
                '<body>\n<header class="sitebar"><div class="sb-in"><a class="sb-brand" href="../index.html">'
                'Met Greek &amp; Roman Art <span>· dept. 13</span></a><nav aria-label="Site">'
                '<a href="../index.html">Overview</a><a href="fields.html">Fields</a><a href="semantic-analysis.html">Semantic analysis</a>'
                '<a href="vector-space.html">Vector space</a><a href="diagnostics.html" aria-current="page">Diagnostics</a>'
                '<a href="live.html">Live audit</a><a href="index.html">All tools</a></nav></div></header>\n')
    html = swap(html, "<main>\n", '<main>\n<p class="banner">This copy runs entirely in your browser: records are fetched '
                'from the Met and kept in this browser (shared with the live audit page), and staging, AAT lookups and '
                'checks are a JavaScript port of the repo\'s Python code. For the reference behaviour, run '
                '<code>python diagnostics/server.py</code> locally.</p>\n')
    html = swap(html, """<p class="note">Uses the repo's <code>MetClient</code> with its JSON cache, so records already fetched are read from disk and only new ids hit the API. Start with a small limit to see what comes back.</p>""",
                """<p class="note">Fetches records from the Met Collection API in your browser, pacing itself to what the Met accepts, and keeps them in this browser, so records already fetched are not requested again. Start with a small limit to see what comes back. The Met refuses requests from most web pages, so the site also publishes the whole department, harvested by a scheduled GitHub Action: <b>Load published snapshot</b> loads it (it loads by itself when this browser has no records yet). You can also load the diagnostics cache folder (<code>data/met/objects</code>) or a JSON-lines file from <code>analysis/fetch_api.py</code>.</p>
<p class="note" id="snapinfo"></p>""")
    html = swap(html, """    <button class="act" id="refresh">Re-index cache</button>""",
                """    <label>Max requests / second <input id="maxrate" type="number" value="4" min="0.5" max="70" step="0.5" style="width:5rem"></label>
    <button class="act" id="refresh">Reload saved records</button>
  </div>
  <div class="row">
    <button class="act primary" id="loadsnap">Load published snapshot</button>
    <label class="filebtn">Load cache folder<input id="loaddir" type="file" webkitdirectory multiple></label>
    <label class="filebtn">Load record files<input id="loadfiles" type="file" multiple accept=".json,.jsonl,.ndjson,application/json"></label>
    <span id="loadmsg" class="note"></span>""")
    html = swap(html, """<input id="ppath" type="text" value="data/staging/perseus_objects.ttl" style="min-width:24rem"><button class="act primary" id="pload">Check</button>""",
                """<label class="filebtn">Choose perseus_objects.ttl<input id="ppath" type="file" accept=".ttl,text/turtle"></label><span id="pfile" class="note"></span><button class="act primary" id="pload">Check</button>""")
    html = swap(html, "with plain <code>requests</code> and no cache,", "from your browser, with no cache,")
    html = swap(html, 'const api = (p, opt) => fetch(p, opt).then(r => r.json());', "const api = STATIC.api;")
    html = swap(html, "</script>\n</body>", """
// ---- browser-only controls ----------------------------------------------
window.__maxRate = 4;
$("#maxrate").oninput = () => window.__maxRate = +$("#maxrate").value || 4;
const loadInto = async files => {
  if (!files.length) return;
  $("#loadmsg").textContent = `Reading ${files.length.toLocaleString()} files…`;
  const r = await STATIC.loadFiles([...files].filter(f => /\\.(json|jsonl|ndjson)$/i.test(f.name)));
  $("#loadmsg").textContent = `Loaded ${r.added.toLocaleString()} records${r.bad ? `; skipped ${r.bad} entries that were not Met object records` : ""}.`;
  status();
};
$("#loaddir").onchange = e => { loadInto(e.target.files); e.target.value = ""; };
$("#loadfiles").onchange = e => { loadInto(e.target.files); e.target.value = ""; };
const loadSnap = async auto => {
  const m = await MetSnapshot.info(13);
  if (!m) { $("#snapinfo").textContent = "No published snapshot yet: it appears after the Harvest Met records GitHub Action has run."; return; }
  $("#snapinfo").textContent = `Published snapshot: ${m.records.toLocaleString()} records, harvested ${m.harvested}.`;
  if (auto && STATIC.records.size) return;
  $("#loadsnap").disabled = true;
  try {
    await MetSnapshot.load(13, recs => STATIC.saveMany(recs), (d, t) => { $("#loadmsg").textContent = `Loading the published snapshot: ${d.toLocaleString()} of ${t.toLocaleString()} records…`; });
    $("#loadmsg").textContent = `Loaded the published snapshot: ${m.records.toLocaleString()} records (harvested ${m.harvested}).`;
  } catch (e) { $("#loadmsg").textContent = "Could not load the snapshot: " + e.message; }
  finally { $("#loadsnap").disabled = false; status(); }
};
$("#loadsnap").onclick = () => loadSnap(false);
STATIC.ready.then(() => loadSnap(true));
$("#ppath").onchange = e => { window.__perseusFile = e.target.files[0]; $("#pfile").textContent = window.__perseusFile ? window.__perseusFile.name : ""; };
</script>
</body>""")
    return swap(html, "<script>\nconst $ = s =>", '<script src="snapshot.js"></script>\n<script>\n' + backend + "\n</script>\n<script>\nconst $ = s =>")


def main() -> None:
    OUT.write_text(build(), encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)} ({OUT.stat().st_size / 1024:.0f} KB)")


if __name__ == "__main__":
    main()
