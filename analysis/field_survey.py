"""Survey of the Met API fields for department 13: coverage, documentation topology, and which descriptive
fields are candidates for semantic mapping.

Reads the published snapshot (docs/data/dept13, written by the "Harvest Met records" Action) and writes
docs/data/fields/survey.json for docs/fields.html:

  fields      one row per API field: facet, kind, coverage, distinct values, share of objects with a value of
              their own, mean length, links to controlled vocabularies, examples, and a recommendation for
              semantic mapping with the reason
  topology    how documentation is distributed: which fields are filled together (conditional coverage and
              lift), the most common documentation profiles, documentation depth per object, by classification
              and by accession decade
  titles      how often the title only repeats medium + object name (a generated title adds no meaning)

    python analysis/field_survey.py
"""
from __future__ import annotations

import gzip
import json
import math
import re
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SNAP = ROOT / "docs" / "data" / "dept13"
OUT = ROOT / "docs" / "data" / "fields"

# facet, kind and role of each field; kind: text (free or semi-free language), term (short controlled-ish label),
# date, number, id, url, flag, struct (nested list)
SPEC = {
    "title": ("What & subject", "text"), "objectName": ("What & subject", "term"), "classification": ("What & subject", "term"),
    "tags": ("What & subject", "struct"), "portfolio": ("What & subject", "text"),
    "medium": ("Material & technique", "text"),
    "culture": ("When & where", "term"), "period": ("When & where", "term"), "dynasty": ("When & where", "term"),
    "reign": ("When & where", "term"), "objectDate": ("When & where", "text"), "objectBeginDate": ("When & where", "number"),
    "objectEndDate": ("When & where", "number"), "geographyType": ("When & where", "term"), "city": ("When & where", "term"),
    "state": ("When & where", "term"), "county": ("When & where", "term"), "country": ("When & where", "term"),
    "region": ("When & where", "term"), "subregion": ("When & where", "term"), "locale": ("When & where", "term"),
    "locus": ("When & where", "term"), "excavation": ("When & where", "text"), "river": ("When & where", "term"),
    "artistDisplayName": ("Who", "term"), "artistRole": ("Who", "term"), "artistPrefix": ("Who", "term"),
    "artistDisplayBio": ("Who", "text"), "artistSuffix": ("Who", "term"), "artistAlphaSort": ("Who", "term"),
    "artistNationality": ("Who", "term"), "artistBeginDate": ("Who", "date"), "artistEndDate": ("Who", "date"),
    "artistGender": ("Who", "term"), "artistWikidata_URL": ("Who", "url"), "artistULAN_URL": ("Who", "url"),
    "constituents": ("Who", "struct"),
    "dimensions": ("Physical", "text"), "measurements": ("Physical", "struct"),
    "creditLine": ("Acquisition & rights", "text"), "accessionYear": ("Acquisition & rights", "date"),
    "isPublicDomain": ("Acquisition & rights", "flag"), "rightsAndReproduction": ("Acquisition & rights", "text"),
    "objectID": ("Identity & links", "id"), "accessionNumber": ("Identity & links", "id"), "objectURL": ("Identity & links", "url"),
    "objectWikidata_URL": ("Identity & links", "url"), "linkResource": ("Identity & links", "url"), "repository": ("Identity & links", "term"),
    "department": ("Identity & links", "term"), "primaryImage": ("Images", "url"), "primaryImageSmall": ("Images", "url"),
    "additionalImages": ("Images", "struct"), "GalleryNumber": ("Display", "term"), "isHighlight": ("Display", "flag"),
    "isTimelineWork": ("Display", "flag"), "metadataDate": ("Display", "date"),
}
# fields whose words describe the object, and so can carry meaning into an embedding
DESCRIPTIVE = ["title", "objectName", "classification", "tags", "medium", "culture", "period", "dynasty", "reign", "objectDate",
               "artistDisplayName", "artistRole", "artistPrefix", "artistDisplayBio", "constituents", "geographyType", "city",
               "region", "subregion", "country", "locale", "locus", "excavation", "river", "portfolio", "dimensions", "creditLine"]


def records():
    man = json.loads((SNAP / "manifest.json").read_text())
    for p in man["parts"]:
        for line in gzip.decompress((SNAP / p["file"]).read_bytes()).decode("utf-8").splitlines():
            if line.strip():
                yield json.loads(line)


def value(r: dict, f: str) -> str:
    v = r.get(f)
    if f == "tags":
        return "; ".join(t.get("term", "") for t in (v or []) if isinstance(t, dict))
    if f == "constituents":
        return "; ".join(f"{c.get('role', '')}: {c.get('name', '')}" for c in (v or []) if isinstance(c, dict))
    if f in ("measurements", "additionalImages"):
        return json.dumps(v) if v else ""
    if f in ("isPublicDomain", "isHighlight", "isTimelineWork"):
        return "true" if v else ""
    if f in ("objectBeginDate", "objectEndDate"):
        return "" if v in (None, "", 0) and not r.get("objectDate") else str(v)
    return re.sub(r"\s+", " ", str(v or "")).strip()


def recommend(f: str, kind: str, cov: float, uniq: float, words: float, distinct: int) -> tuple[str, str]:
    if kind in ("id", "url", "flag") or f in ("department", "repository", "metadataDate", "GalleryNumber", "rightsAndReproduction",
                                               "primaryImage", "primaryImageSmall", "additionalImages", "artistAlphaSort"):
        if kind == "id":
            return "exact", "identifier: use for exact matching, never inside an embedding"
        if kind == "url" and f.endswith(("ULAN_URL", "Wikidata_URL")):
            return "link", "authority link: use as a graph edge or exact key, not as text"
        if f.startswith("primaryImage") or f == "additionalImages":
            return "image", "image: embed separately (CLIP), joined to the text space at object level"
        return "exclude", "administrative or display data: carries no meaning about the object"
    if kind in ("number", "date") or f == "objectDate":
        return "structured", "time: encode as numbers (begin and end years) beside the embedding, not as text"
    if f in ("dimensions", "measurements"):
        return "structured", "size: numeric features, useful for joins and fragments, not for meaning"
    if f == "creditLine":
        return "supporting", "acquisition: names donors and funds; a provenance hint, kept out of the content vector"
    if f in DESCRIPTIVE and cov >= 0.5:
        return "core", "descriptive and widely filled: embed in every object vector"
    if f in DESCRIPTIVE and cov >= 0.03:
        return "supporting", "descriptive but sparse: embed when present, and do not penalise objects without it"
    if f in DESCRIPTIVE:
        return "sparse", "descriptive but almost never filled in this department"
    return "exclude", "not descriptive of the object"


def main() -> None:
    recs = list(records())
    n = len(recs)
    vals = {f: [value(r, f) for r in recs] for f in SPEC}
    fields = []
    for f, (facet, kind) in SPEC.items():
        v = vals[f]
        filled = [x for x in v if x]
        c = Counter(filled)
        cov = len(filled) / n
        uniq = sum(1 for x in filled if c[x] == 1) / max(1, len(filled))
        words = sum(len(x.split()) for x in filled) / max(1, len(filled))
        ent = -sum(k / len(filled) * math.log2(k / len(filled)) for k in c.values()) if filled else 0
        vocab = 0
        if f == "tags":
            vocab = sum(1 for r in recs for t in (r.get("tags") or []) if isinstance(t, dict) and t.get("AAT_URL")) / max(1, sum(len(r.get("tags") or []) for r in recs))
        elif f == "constituents":
            vocab = sum(1 for r in recs for x in (r.get("constituents") or []) if isinstance(x, dict) and (x.get("constituentULAN_URL") or x.get("constituentWikidata_URL"))) / max(1, sum(len(r.get("constituents") or []) for r in recs))
        rec, why = recommend(f, kind, cov, uniq, words, len(c))
        fields.append({"field": f, "facet": facet, "kind": kind, "coverage": round(cov, 4), "filled": len(filled), "distinct": len(c),
                       "unique_share": round(uniq, 3), "mean_words": round(words, 2), "entropy_bits": round(ent, 2),
                       "vocab_linked": round(vocab, 3) if f in ("tags", "constituents") else None,
                       "examples": [x[:80] for x, _ in c.most_common(4)], "recommendation": rec, "why": why})
    # ---- titles: generated "medium + object name" titles add nothing
    gen = 0
    for r in recs:
        t, m, o = (r.get("title") or "").lower(), (r.get("medium") or "").lower(), (r.get("objectName") or "").lower()
        rest = re.sub(r"[^a-z ]", " ", t)
        for w in set(re.findall(r"[a-z]+", m + " " + o)) | {"fragment", "fragments", "of", "a", "and", "with"}:
            rest = re.sub(rf"\b{w}\b", " ", rest)
        if t and not rest.strip():
            gen += 1
    titled = sum(1 for r in recs if r.get("title"))
    # ---- topology over the descriptive fields
    D = [f for f in DESCRIPTIVE if f != "dimensions"]
    filled = {f: [bool(x) for x in vals[f]] for f in D}
    cnt = {f: sum(filled[f]) for f in D}
    D = [f for f in D if cnt[f] > 0]
    cond = [[round(sum(1 for i in range(n) if filled[a][i] and filled[b][i]) / cnt[a], 3) for b in D] for a in D]  # P(b | a)
    lift = [[round(cond[i][j] / (cnt[b] / n), 2) if cnt[b] else 0 for j, b in enumerate(D)] for i, a in enumerate(D)]
    prof = Counter(tuple(f for f in D if filled[f][i]) for i in range(n))
    depth = [sum(filled[f][i] for f in D) for i in range(n)]
    by_cls, by_dec = defaultdict(list), defaultdict(list)
    for i, r in enumerate(recs):
        by_cls[r.get("classification") or "(none)"].append(depth[i])
        y = str(r.get("accessionYear") or "")[:4]
        if y.isdigit():
            by_dec[f"{y[:3]}0s"].append(depth[i])
    mean = lambda xs: round(sum(xs) / len(xs), 2)
    survey = {
        "records": n, "harvested": json.loads((SNAP / "manifest.json").read_text()).get("harvested"),
        "fields": fields,
        "titles": {"with_title": titled, "generated": gen, "generated_share": round(gen / max(1, titled), 3)},
        "topology": {
            "fields": D, "count": [cnt[f] for f in D], "conditional": cond, "lift": lift,
            "profiles": [{"fields": list(k), "objects": v} for k, v in prof.most_common(14)],
            "distinct_profiles": len(prof),
            "depth_histogram": [depth.count(k) for k in range(max(depth) + 1)],
            "by_classification": sorted(([k, len(v), mean(v)] for k, v in by_cls.items() if len(v) >= 40), key=lambda x: -x[1]),
            "by_accession_decade": sorted([k, len(v), mean(v)] for k, v in by_dec.items() if len(v) >= 20),
        },
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "survey.json").write_text(json.dumps(survey, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    core = [x["field"] for x in fields if x["recommendation"] == "core"]
    sup = [x["field"] for x in fields if x["recommendation"] == "supporting"]
    print(f"{n} records; core: {core}; supporting: {sup}; generated titles {gen}/{titled}; {len(prof)} documentation profiles")


if __name__ == "__main__":
    main()
