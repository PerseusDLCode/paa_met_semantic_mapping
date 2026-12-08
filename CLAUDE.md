# CLAUDE.md

Guidance for coding agents working in this repository (same spirit as `paa_graph_kb`'s CLAUDE.md).

## Before changing anything
- Read `PROJECT_CONTEXT.md` and `docs/notes/INDEX.md`. State assumptions; ask when a change could go two ways.
- The Met API refuses browser requests: browser pages read published data (`docs/data/`), never the API.
- The diagnostics page has a source (`diagnostics/index.html`) and a build (`docs/diagnostics.html`): edit the
  source, then run `python diagnostics/build_static.py`. The front page is built from `analysis/site_template.html`.

## Keep it small and checked
- Change only what the task needs; match the existing design tokens and site bar on every page.
- Run `make test` (pytest on `diagnostics/`) and open the pages you touched before committing.
- Generated data is committed by the Actions; do not hand-edit files under `docs/data/`.
