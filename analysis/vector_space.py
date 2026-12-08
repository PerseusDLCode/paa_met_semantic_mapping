"""A vector space for department 13: build it, test it, and publish what the tests show.

Proposal (see docs/vector-space.html):
  Each object is described by facets, each embedded on its own and joined at the end:
    what      object name + classification            (text, sentence embedding)
    subject   the title's own words (what is left after removing medium and object name) + subject tags
    material  medium
    culture   culture
    period    period, with the object date in words
    maker     attribution prefix + maker name          (only 7% of objects have one)
    time      begin and end years, as a bank of Gaussian bumps over -7000..+700, so overlapping dates are close
  object vector = concatenation of the L2-normalised facet vectors, each scaled by the square root of its
  weight; the cosine of two object vectors is then the weighted mean of their facet cosines. Facets an object
  lacks are zero, so they neither help nor hurt. Distinct facet values are embedded once (a few thousand texts),
  which keeps the whole department cheap to embed.

Tests (ground truth taken from the metadata itself, with the tested facet removed from the vectors, so the space
has to recover it from the other facets: a counterfactual test of what each facet adds):
    classification, culture, period   accuracy of the majority label among the 10 nearest neighbours
    maker                             share of the 10 nearest neighbours by the same maker (objects with a maker)
  for three spaces: one sentence for the whole description (the semantic map's "combined" field), the faceted
  space with all-MiniLM-L6-v2, and the faceted space with BAAI/bge-small-en-v1.5.
  Ablation: for each facet, how much the 10 nearest neighbours change when that facet is removed (1 - overlap).

Writes docs/data/vectors/evaluation.json and map.json.gz (a 2D UMAP of the proposed space, for the page).

    python analysis/vector_space.py [--sample 3000]
"""
from __future__ import annotations

import argparse
import gzip
import json
import re
from collections import Counter
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
SNAP = ROOT / "docs" / "data" / "dept13"
OUT = ROOT / "docs" / "data" / "vectors"
MODELS = ["sentence-transformers/all-MiniLM-L6-v2", "BAAI/bge-small-en-v1.5"]
WEIGHTS = {"what": 0.22, "subject": 0.2, "material": 0.14, "culture": 0.14, "period": 0.1, "maker": 0.08, "time": 0.12}


def records():
    man = json.loads((SNAP / "manifest.json").read_text())
    for p in man["parts"]:
        for line in gzip.decompress((SNAP / p["file"]).read_bytes()).decode("utf-8").splitlines():
            if line.strip():
                yield json.loads(line)


def own_title(r: dict) -> str:
    """The title's own words: what is left after removing medium, object name and filler."""
    t = (r.get("title") or "").lower()
    drop = set(re.findall(r"[a-z]+", ((r.get("medium") or "") + " " + (r.get("objectName") or "")).lower()))
    drop |= {"fragment", "fragments", "of", "a", "an", "and", "with", "the", "rim", "body", "base", "handle", "part"}
    words = [w for w in re.findall(r"[a-z][a-z'-]+", t) if w not in drop]
    return " ".join(words)


def facets(r: dict) -> dict[str, str]:
    tags = ", ".join(t.get("term", "") for t in (r.get("tags") or []) if isinstance(t, dict))
    maker = " ".join(x for x in (r.get("artistPrefix"), r.get("artistDisplayName")) if x)
    return {
        "what": " — ".join(x for x in (r.get("objectName"), r.get("classification")) if x),
        "subject": "; ".join(x for x in (own_title(r), tags) if x),
        "material": r.get("medium") or "",
        "culture": r.get("culture") or "",
        "period": "; ".join(x for x in (r.get("period"), r.get("objectDate")) if x),
        "maker": maker,
    }


def time_vec(b, e) -> np.ndarray:
    centres = np.linspace(-7000, 700, 64)
    scale = np.where(centres < -1500, 400.0, 60.0)  # coarse before the Bronze Age, fine after
    if b in (None, "") or e in (None, ""):
        return np.zeros(64, np.float32)
    b, e = float(b), float(e)
    if e < b:
        b, e = e, b
    xs = np.linspace(b, e, 9)
    v = np.exp(-((xs[:, None] - centres[None, :]) ** 2) / (2 * scale[None, :] ** 2)).mean(0)
    n = np.linalg.norm(v)
    return (v / n).astype(np.float32) if n else v.astype(np.float32)


def knn(X: np.ndarray, q: np.ndarray, k: int = 10) -> np.ndarray:
    out = np.zeros((len(q), k), np.int64)
    for s in range(0, len(q), 512):
        S = X[q[s:s + 512]] @ X.T
        S[np.arange(len(S)), q[s:s + 512]] = -9  # not itself
        out[s:s + 512] = np.argpartition(-S, k, axis=1)[:, :k]
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sample", type=int, default=3000, help="query objects per test")
    a = ap.parse_args()
    from sentence_transformers import SentenceTransformer

    recs = list(records())
    n = len(recs)
    F = [facets(r) for r in recs]
    T = np.stack([time_vec(r.get("objectBeginDate"), r.get("objectEndDate")) for r in recs])
    def combined(drop=None):  # the whole description in one sentence, without the field under test
        keys = [k for k in ("title", "objectName", "medium", "culture", "period", "tags") if k != drop]
        val = lambda r, k: ", ".join(t.get("term", "") for t in (r.get("tags") or []) if isinstance(t, dict)) if k == "tags" else (r.get(k) or "")
        return [". ".join(x for x in (val(r, k) for k in keys) if x) for r in recs]
    rng = np.random.default_rng(13)
    labels = {k: [r.get(f) or "" for r in recs] for k, f in (("classification", "classification"), ("culture", "culture"), ("period", "period"), ("maker", "artistDisplayName"))}
    remove = {"classification": "what", "culture": "culture", "period": "period", "maker": "maker"}
    queries = {k: rng.permutation([i for i in range(n) if v[i]])[:a.sample] for k, v in labels.items()}
    results, spaces = [], {}

    def evaluate(name, build):
        row = {"space": name}
        for task, q in queries.items():
            X = build(drop=remove[task])
            nb = knn(X, q)
            lab = labels[task]
            if task == "maker":
                row[task] = round(float(np.mean([[lab[j] == lab[i] for j in nb[r]] for r, i in enumerate(q)])), 3)
            else:
                row[task] = round(float(np.mean([Counter(lab[j] for j in nb[r] if lab[j]).most_common(1)[0][0] == lab[i] if any(lab[j] for j in nb[r]) else False for r, i in enumerate(q)])), 3)
        print(row, flush=True)
        results.append(row)

    for mname in MODELS:
        model = SentenceTransformer(mname)
        enc = lambda xs: model.encode(xs, batch_size=256, normalize_embeddings=True, show_progress_bar=False, convert_to_numpy=True).astype(np.float32)
        # facet vectors, one embedding per distinct value
        FV = {}
        for f in WEIGHTS:
            if f == "time":
                FV[f] = T
                continue
            vals = [x[f] for x in F]
            uniq = sorted({v for v in vals if v})
            emb = dict(zip(uniq, enc(uniq))) if uniq else {}
            d = model.get_sentence_embedding_dimension()
            FV[f] = np.stack([emb[v] if v else np.zeros(d, np.float32) for v in vals])
            print(f"{mname.split('/')[-1]}: {f}: {len(uniq)} distinct values", flush=True)

        def faceted(drop=None, only=None, FV=FV):
            parts = [np.sqrt(WEIGHTS[f]) * FV[f] for f in WEIGHTS if f != drop and (only is None or f in only)]
            X = np.concatenate(parts, 1)
            return X / np.maximum(np.linalg.norm(X, axis=1, keepdims=True), 1e-9)
        if mname == MODELS[0]:
            # baseline: one sentence for the whole description, rebuilt without the field under test
            field_of = {"what": "classification", "culture": "culture", "period": "period", "maker": None}
            cache = {}

            def one_sentence(drop=None):
                k = field_of.get(drop)
                if k not in cache:
                    cache[k] = enc(combined(k))
                return cache[k]
            evaluate("one sentence per object (MiniLM)", one_sentence)
        evaluate(f"faceted ({mname.split('/')[-1]})", faceted)
        spaces[mname] = faceted
    # ---- ablation on the proposed space: how far each facet moves the neighbourhoods
    prop = spaces[MODELS[0]]
    full = prop()
    ablation = []
    for f in WEIGHTS:
        # objects that have the facet; a new neighbour counts as kept when it was as close as the old tenth
        # neighbour in the full space (many objects share a description, so ties are common)
        has = [i for i in range(n) if (F[i][f] if f != "time" else T[i].any())]
        q = rng.permutation(has)[:a.sample]
        nb = knn(prop(drop=f), q)
        S = np.einsum("qd,qkd->qk", full[q], full[nb])
        base = knn(full, q)
        th = np.einsum("qd,qkd->qk", full[q], full[base]).min(1, keepdims=True)
        change = float(np.mean(S < th - 1e-6))
        ablation.append({"facet": f, "weight": WEIGHTS[f], "neighbours_changed": round(change, 3),
                         "objects_with_facet": len(has)})
        print(ablation[-1], flush=True)
    # ---- map of the proposed space
    import umap
    xy = umap.UMAP(n_neighbors=15, min_dist=0.05, metric="cosine", random_state=13).fit_transform(full)
    lo, hi = np.percentile(xy, 1, axis=0), np.percentile(xy, 99, axis=0)  # outliers would squeeze the clusters
    xy = np.clip((xy - lo) / (hi - lo), -0.03, 1.03)
    pts = [[round(float(x), 4), round(float(y), 4), r["objectID"], r.get("title") or "", r.get("classification") or "", r.get("culture") or "", r.get("period") or ""]
           for (x, y), r in zip(xy, recs)]
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "map.json.gz").write_bytes(gzip.compress(json.dumps(pts, ensure_ascii=False, separators=(",", ":")).encode(), mtime=0))
    (OUT / "evaluation.json").write_text(json.dumps({
        "objects": n, "harvested": json.loads((SNAP / "manifest.json").read_text()).get("harvested"), "weights": WEIGHTS,
        "models": MODELS, "queries_per_test": a.sample, "results": results, "ablation": ablation,
        "facet_coverage": {f: round(sum(1 for x in F if x[f]) / n, 3) for f in F[0]},
    }, indent=1) + "\n", encoding="utf-8")
    print("written", OUT)


if __name__ == "__main__":
    main()
