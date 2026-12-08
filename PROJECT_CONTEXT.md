# Met Greek and Roman Art (dept. 13): diagnostics, fields, semantic mapping, vector space — context summary

## Objective
Understand what the Metropolitan Museum's Collection API says about the Greek and Roman Art department (33,629
objects), how the `paa_graph_kb` Met harvester maps it into the staging graph (`https://aa.perseus.org/staging#`),
which descriptive fields can carry meaning into semantic mapping, and how the department should be embedded.
This repository is the survey and design half; the matching half lives in the companion repository
[`paa_met_cross-collection_discovery`](https://github.com/giuliataurino/paa_met_cross-collection_discovery), which branches from it.

---

## Phase 1 — Harvest and diagnostics
- `met_harvester/` mirrors `paa_graph_kb`'s harvester: Pydantic record model (`models.py`), API client
  (`client.py`), staging mapping to `stg:` triples (`staging.py`), AAT lookups (`aat.py`).
- `diagnostics/` is the local web UI (`server.py`) and its browser build (`build_static.py` → `docs/diagnostics.html`).
- The **Harvest Met records** Action harvests the department monthly with `analysis/fetch_api.py` and publishes it
  with the site (`analysis/publish_snapshot.py` → `docs/data/dept13/`), because the Met refuses browser requests.

## Phase 2 — Field survey and documentation topology
- `analysis/field_survey.py` → `docs/data/fields/survey.json` → `docs/fields.html`.
- Every API field gets a facet, a kind and a role for semantic mapping: core, supporting, structured, exact,
  link, image, sparse or excluded. Topology: fields filled together, documentation depth and profiles, by
  classification and by accession decade. Findings: `docs/notes/FIELD_SURVEY.md`.

## Phase 3 — Semantic analysis and mapping
- `analysis/analyze.py`, `survey.py`, `site_data.py`, `build_site.py` → the front page (`index.html`) and
  `docs/semantic-analysis.html`: object types, materials, culture, dates, makers, subjects, and how the staging
  mapping links them to Getty AAT.
- `docs/semantic-map.js`: the datamapplot-style map of any description field (MiniLM in the browser).

## Phase 4 — Vector space
- `analysis/vector_space.py` (run by the **Vector space** Action) → `docs/data/vectors/` → `docs/vector-space.html`.
- Proposal: a faceted space (what, subject, material, culture, period, maker, time); tests that hide a field and
  ask the space to recover it; ablation of each facet; a UMAP map of the department. Design: `docs/notes/VECTOR_SPACE.md`.

---

## Conventions
- Static site in `docs/` (GitHub Pages), one shared design (tokens and site bar repeated in each page).
- Generated data in `docs/data/`; scripts write it, Actions commit it. Nothing in the browser calls the Met.
- Deterministic outputs (sorted, gzip `mtime=0`, seeded UMAP) so unchanged data gives unchanged files.
