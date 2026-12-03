# Met harvester diagnostics

A local web UI for checking the paa_graph_kb Met harvester based on what The Met Collection Public API returns for Greek and Roman Art objects. 
No dependency on `paa_graph_kb`.

## Setup

```bash
cd ~/met-diagnostics        # wherever requirements.txt is; confirm with ls
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt   # requests, pydantic, rdflib
python -m pytest test_server.py

python server.py --cache data/met/objects
```

Open <http://localhost:8765>. Records are cached as `data/met/objects/<objectID>.json`.

## What it shows

**Harvest** — fetch a department (13 = Greek and Roman Art) with an optional limit; pause, stop,
re-index. Cached records are read from disk; only new ids hit the API, at ~20 requests/s. Failed ids
are listed with their error, including any record the model refuses.

**Objects** — browse the cache as an image grid; search; filter to objects where a chosen field is
empty. Open one to see the raw API record next to the Turtle it stages to, a presence strip for all
58 documented fields, the AAT lookups made for culture, object name, classification and medium, and
counts of image, measurement, person and subject nodes.

**Coverage** — across the whole cache: how often each field is filled, the share of objects whose
terms resolve to an AAT URI, and the most frequent terms that don't.

**Perseus links** — point it at a Perseus staging TTL to see how many Perseus objects held by the
Met match an accession number in the cache (whitespace and case ignored) and which don't.

**Live API** — call the Met directly for any id, bypassing the cache, and compare: cache vs live
(stale copies, museum edits), live vs model (unknown keys, values changed by validation), model vs
staging (filled fields that produced no triple).

## Relationship to paa_graph_kb

`met_harvester/` holds copies of four pieces from that repo so this tool runs on its own:

| file | copied from |
|---|---|
| `met_harvester/models.py` | `models/met/models.py` |
| `met_harvester/staging.py` | `met_object_to_staging()` in `harvesters/met_harvester.py` |
| `met_harvester/aat.py` | `vocabularies/aat_mappings.py` (verbatim) |
| `met_harvester/client.py` | a smaller client with the same behaviour (`/objects` listing, per-object cache) |

The cost of standing alone is drift: if the repo changes its mapping or AAT tables, this tool keeps
showing the old behaviour until the copies are refreshed. Each file says where it came from.

The cache layout also differs: the repo's base client names files by request hash; this tool uses
`<objectID>.json`. The Objects/Coverage views read either, since they identify records by content,
so `--cache /path/to/paa_graph_kb/data/met/objects` works for inspection. Harvesting through this
tool writes `<objectID>.json` files, which the repo's client will not recognise as cached.

## Test

```bash
pip install -r requirements-dev.txt
pytest test_server.py
```


## GitHub Pages site

Everything in `docs/` is a static site. To publish it: Settings → Pages → Build and deployment → Deploy from a branch →
`main`, folder `/docs`. The site is then at `https://<owner>.github.io/<repo>/`.

- **`index.html`**: landing page linking the three tools below.
- **`diagnostics.html`**: the harvester diagnostics, running in the browser (see "Diagnostics on GitHub Pages" below).
- **`semantic-analysis.html`**: a fixed audit of all 33,629 Greek and Roman Art objects from the Met Open Access CSV
  (snapshot of 30 November 2026). It replays the AAT lookup from `met_harvester/aat.py` on every object name and
  medium, reads attribution level, culture levels, date wording, constituent identity and subject links, surveys the
  content of every field, and has a browser over every object (`objects.json`).
- **`live.html`**: the same analysis run in your browser against the live Met Collection API. It lists a
  department, fetches each record at a pace you set, keeps records in the browser (IndexedDB) so reruns only fetch new
  ones, and adds what only the API has: images, structured measurements, constituents as records and geography.
  Results export as JSON or CSV.

  If the page cannot reach the API (a preview frame, a network filter, or the Met declining requests made from other
  websites), **Test connection** shows which request fails and why. The analysis does not depend on the page fetching
  anything: harvest the records with the script below, or use the diagnostics tool's cache, and load them with
  **Or load records from files** (single-record JSON files, a JSON array, or JSON lines).

  ```bash
  python analysis/fetch_api.py                      # department 13 -> analysis/out/met_dept13.jsonl
  python analysis/fetch_api.py --limit 500 --rate 5
  ```

Both pages have a **Semantic map** tab. Pick a content-description field (title, object name, medium, culture,
period, object date, classification, subject tags, attribution, or a combined description per object) and each
distinct value becomes a point placed by meaning. Embeddings come from `Xenova/all-MiniLM-L6-v2`, run in the browser
with transformers.js (about 23 MB, downloaded once from Hugging Face and cached); layout is PCA or UMAP; regions are
k-means clusters labelled by their most frequent value, drawn over a density landscape with contour lines. Hover a point
for its value, click it for its nearest neighbours, click a region to zoom to it, search by meaning, colour by region or
frequency, and open the map full screen (button or F). Save the map as PNG, the layout as CSV or the embeddings as JSON. A spelling-similarity mode (hashed character n-grams) works
offline and is used automatically if the model cannot be downloaded.

To regenerate the fixed audit from a newer CSV:

```bash
pip install pandas numpy
export MET_CSV=/path/to/MetObjects.csv   # from https://github.com/metmuseum/openaccess
python analysis/analyze.py               # writes analysis/out/summary.json and objects.json
python analysis/survey.py                # writes analysis/out/survey.json
```

The JSON files then replace the data embedded in `docs/semantic-analysis.html` (the `id="S"` block) and `docs/objects.json`.

## Diagnostics on GitHub Pages

GitHub Pages cannot run `diagnostics/server.py`, so `docs/diagnostics.html` is the same page (`diagnostics/index.html`)
with its `/api/*` requests answered in the browser by `diagnostics/static_backend.js`: a JavaScript port of
`met_harvester/models.py` (validation), `met_harvester/staging.py` (staging triples and Turtle), the `aat.py` lookup,
and the object, coverage, live-comparison and Perseus checks in `server.py`. On 2,512 department 13 records plus edge
cases it produces the same triples, staged properties, AAT lookups, model dumps, cache and model differences, unstaged
fields and coverage as the Python, including failing in the same way on records whose `artistULAN_URL` is
"(not assigned)", which rdflib cannot serialise.

Differences from the local server:

- Records are fetched by the browser and kept in its storage (shared with `live.html`), not in `data/met/objects`.
  The page can load that cache folder, or a JSON-lines file from `analysis/fetch_api.py`.
- The Perseus check takes the `perseus_objects.ttl` file through a file picker (parsed with N3.js, vendored in
  `docs/vendor/`).
- If the Met refuses requests made from other websites, harvesting and the live comparison only work locally.

Rebuild the page whenever `diagnostics/index.html`, `static_backend.js`, the staging mapping, the model or the AAT
tables change; the port in `static_backend.js` must follow changes to `staging.py` and `models.py`:

```bash
python diagnostics/build_static.py
```
