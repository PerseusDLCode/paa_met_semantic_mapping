# Met harvester diagnostics: department 13

Tools for checking the paa_graph_kb Met harvester against what the Met Collection API returns for Greek and Roman Art
(department 13), surveying which fields document the department, studying what its metadata says, and proposing a
vector space to embed it. Runs on its own: no dependency on `paa_graph_kb`, whose layout it follows
(`PROJECT_CONTEXT.md`, `CLAUDE.md`, `Makefile`, `pyproject.toml` for PDM, notes in [`docs/notes/`](docs/notes/INDEX.md)).

**Companion repository:** [met-dept13-related-records](https://github.com/giuliataurino/met-dept13-related-records)
branches from this one and adds the matching: exact matches by object ID and accession number and confidence-scored
candidates in Perseus (Scaife), The Met on CONTENTdm, the Internet Archive and JSTOR, by information type.

## The site

The repository is a static website for GitHub Pages. Its front page, [`index.html`](index.html), presents the
department in two parts: **metadata mapping** (how each Met record becomes staging triples and AAT links, for all
33,629 objects) and **semantic mapping** (what the descriptive fields say about the objects: the anatomy of titles,
agreement between fields, glosses, shape families, culture against period, which subjects appear together, and a map
of the department's own vocabulary). The tools are in `docs/`:

| Page | What it answers |
|---|---|
| [`docs/index.html`](docs/index.html) | Index of the tools below |
| [`fields.html`](docs/fields.html) | Which fields describe the objects? Coverage, documentation topology, candidate fields for semantic mapping |
| [`vector-space.html`](docs/vector-space.html) | How should the department be embedded? A faceted vector space, tested, with a map |
| [`diagnostics.html`](docs/diagnostics.html) | What does the harvester store, and what does staging make of each record? |
| [`semantic-analysis.html`](docs/semantic-analysis.html) | What do the department's metadata fields actually say? (all 33,629 objects, Met Open Access CSV of 30 November 2026) |
| [`semantic-analysis.html#semantic-map`](docs/semantic-analysis.html) | Semantic map of any description field |
| [`live.html`](docs/live.html) | The same analysis on today's API records, with images, measurements and geography |

To publish: Settings → Pages → Build and deployment → Deploy from a branch → `main`, folder `/ (root)`.
The site is then at `https://<owner>.github.io/<repo>/`, with the tools under `docs/`.

**Harvester diagnostics.** Harvest a department, browse the records, open one to see the raw API record next to the
Turtle it stages to, the AAT lookups for culture, object name, classification and medium, and its image, measurement,
person and subject nodes. Coverage shows how often each field is filled and which terms miss the AAT tables.
Perseus links matches a Perseus staging TTL against the records by accession number. Live API compares a record with
the API now: cache against live, live against the model, model against staging.

**Semantic analysis.** Replays the project's AAT lookup on every object name and medium, and reads attribution
levels, culture levels, date wording, constituent identity and subject links. Includes a survey of every field
(fill, distinct values, value shapes, problems), the semantic map, and a browser over every object.

**Semantic map** (in the semantic analysis and the live audit). Pick a description field (title, object name,
medium, culture, period, date, classification, subject tags, attribution, or a combined description per object).
Each distinct value becomes a point placed by meaning, using `Xenova/all-MiniLM-L6-v2` run in the browser with
transformers.js (about 23 MB, downloaded once). Layout is UMAP (seeded, so a field always gives the same map) or
PCA. The map is drawn in the manner of [datamapplot](https://github.com/TutteInstitute/datamapplot): values are
grouped into subtopics and broader topics, each named by its most distinctive words (class-based TF-IDF), with soft
topic boundaries and labels that move from topics to subtopics to single values as you zoom; points outside any
topic are grey. Hover, click for nearest neighbours, browse or zoom by the topic tree, search by meaning, full
screen on black (button or F), and save as PNG, CSV or JSON. Without the model download it groups by spelling
instead. The map's code is shared by both pages in `docs/semantic-map.js`.

**Live audit.** Fetches the department from the API in the browser, pacing itself to what the Met accepts, and keeps
records between visits (shared with the diagnostics page). If the Met refuses requests made from other websites,
**Test connection** shows which request fails, and records can be loaded from files instead (see below).

## Published records (no browser harvest needed)

The Met's API refuses requests made by web pages on other sites, so the browser pages cannot harvest reliably. The
GitHub Action [`harvest.yml`](.github/workflows/harvest.yml) harvests department 13 with `analysis/fetch_api.py`
(monthly, by hand from the Actions tab, and whenever the workflow file changes), keeps its per-object cache between
runs so an interrupted harvest resumes, and publishes the records with the site in `docs/data/dept13/` (gzipped
parts and `manifest.json`, written by `analysis/publish_snapshot.py`). The live audit and the diagnostics page load
this snapshot by themselves when the browser has no records yet, or with **Load published snapshot**.

## Field survey and vector space

`analysis/field_survey.py` reads the published snapshot and gives every API field a facet, a kind, its coverage,
distinct values and specificity, and a role for semantic mapping (core, supporting, structured, exact, link, image,
sparse, excluded), with the documentation topology: which fields are filled together, documentation depth and the
commonest profiles, by classification and by accession decade ([findings](docs/notes/FIELD_SURVEY.md)).

`analysis/vector_space.py` builds the proposed faceted space (what, subject, material, culture, period, maker, time),
tests it against one sentence per object and across two models (all-MiniLM-L6-v2, bge-small-en-v1.5) by hiding a
field and asking the 10 nearest neighbours to recover it, measures what each facet adds, and maps the department with
UMAP ([design](docs/notes/VECTOR_SPACE.md)). Both run in the **Vector space** Action
([`vector-space.yml`](.github/workflows/vector-space.yml)) after each harvest; `make survey` and `make vectors` run
them locally.

## Running it locally

The reference diagnostics server reads the harvester's cache on disk and has none of the browser's limits.

```bash
git clone https://github.com/giuliataurino/met-harvester-diagnostics-department13.git
cd met-harvester-diagnostics-department13
python3 -m venv .venv && source .venv/bin/activate
pip install -r diagnostics/requirements.txt
python diagnostics/server.py --cache data/met/objects      # open http://localhost:8765
```

Records are cached as `data/met/objects/<objectID>.json`; records already cached are read from disk and only new
ids are requested.

To harvest a department into one file for the browser pages (a script is not subject to the browser's cross-site
rules; it resumes from the same cache and retries the Met's "slow down" responses):

```bash
pip install -r analysis/requirements.txt
python analysis/fetch_api.py                 # department 13 -> analysis/out/met_dept13.jsonl
python analysis/fetch_api.py --limit 500 --rate 5
```

Load the output in `live.html` or `diagnostics.html` with the file pickers.

## Repository layout

```
met_harvester/   copies of the paa_graph_kb pieces the tools use (see below)
diagnostics/     the diagnostics server and page, and the browser version's back end
  server.py            local server (python diagnostics/server.py)
  index.html           the diagnostics page, served by server.py
  static_backend.js    browser port of server.py, the model, staging and the AAT lookup
  build_static.py      builds docs/diagnostics.html from index.html + static_backend.js
analysis/        scripts behind the front page and the semantic analysis, the API harvest and snapshot, the field
                 survey (field_survey.py) and the vector space (vector_space.py)
docs/notes/      project notes (field survey findings, vector-space design, sessions)
PROJECT_CONTEXT.md, CLAUDE.md, Makefile, pyproject.toml   as in paa_graph_kb
index.html       the website's front page (built by analysis/build_site.py)
docs/            the GitHub Pages site (objects.json is the semantic analysis's object list;
                 vendor/ holds N3.js for reading Turtle in the browser)
```

## Relationship to paa_graph_kb

`met_harvester/` holds copies of four pieces from that repo so the tools run on their own:

| File | Copied from |
|---|---|
| `met_harvester/models.py` | `models/met/models.py` |
| `met_harvester/staging.py` | `met_object_to_staging()` in `harvesters/met_harvester.py` |
| `met_harvester/aat.py` | `vocabularies/aat_mappings.py` (verbatim) |
| `met_harvester/client.py` | a smaller client with the same behaviour (`/objects` listing, per-object cache) |

The cost of standing alone is drift: if paa_graph_kb changes its mapping or AAT tables, these tools show the old
behaviour until the copies are refreshed. Each file says where it came from.

The cache layout also differs: paa_graph_kb's client names files by request hash, this tool uses `<objectID>.json`.
The Objects and Coverage views read either, so `--cache /path/to/paa_graph_kb/data/met/objects` works for inspection,
but files harvested here are not recognised as cached by paa_graph_kb's client.

## The browser version of the diagnostics

GitHub Pages cannot run Python, so `docs/diagnostics.html` is `diagnostics/index.html` with its `/api/*` requests
answered by `diagnostics/static_backend.js`, a JavaScript port of the record model, the staging mapping, the AAT
lookup and the checks in `server.py`. On 2,512 department 13 records plus edge cases it produced the same triples,
staged properties, AAT lookups, model dumps, cache and model differences, unstaged fields, coverage and Perseus
matches as the Python.

Differences from the local server: records live in the browser's storage rather than `data/met/objects` (the page can
load that folder); the Perseus check takes the TTL file through a file picker; and if the Met refuses requests from
other websites, harvesting and the live comparison only work locally.

**When `staging.py`, `models.py`, the AAT tables, `diagnostics/index.html` or `static_backend.js` change,** update the
port to match and rebuild:

```bash
python diagnostics/build_static.py
```

`diagnostics/test_build_static.py` fails while `docs/diagnostics.html` is out of date.

## Regenerating the semantic analysis

From a newer Met Open Access CSV (`MetObjects.csv` from <https://github.com/metmuseum/openaccess>):

```bash
pip install -r analysis/requirements.txt
export MET_CSV=/path/to/MetObjects.csv
python analysis/analyze.py      # analysis/out/summary.json and objects.json
python analysis/survey.py       # analysis/out/survey.json
```

The JSON files replace the data embedded in `docs/semantic-analysis.html` (the `id="S"` and survey blocks) and
`docs/objects.json`.

## Regenerating the front page

```bash
pip install -r analysis/requirements.txt
export MET_CSV=/path/to/MetObjects.csv
python analysis/analyze.py       # summary used by the front page
python analysis/site_data.py     # metadata mapping and semantic mapping data (runs staging on every record)
python analysis/build_site.py    # writes index.html from analysis/site_template.html
```

## Known issues

- **"(not assigned)" ULAN links break staging.** 42 department 13 records carry the text `(not assigned)` in
  `artistULAN_URL`. `staging.py` turns it into a URI that rdflib refuses to write as Turtle, so these records fail
  with "staging failed" here, and would break any pipeline that writes Turtle the same way. The fix belongs in
  `staging.py` (and upstream in paa_graph_kb).
- **The Met's API and browsers.** The Met's bot protection may refuse requests made by a web page on another site.
  The pages detect this and say so; the local server and `analysis/fetch_api.py` are not affected.

## Tests

```bash
pip install -r diagnostics/requirements-dev.txt
pytest diagnostics
```
