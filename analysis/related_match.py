"""Find candidate related records for the department's objects in the records related_sources.py harvested.

Each Met object is described by its content fields (title, object name, culture, period, date, medium, subject
tags, maker) and each external record by its title, description and subjects. Three kinds of evidence:

  accession  the external record cites the object's Met accession number (strongest; checked, not guessed)
  meaning    the two descriptions are close in meaning (cosine similarity of all-MiniLM-L6-v2 embeddings,
             the model the site's semantic map uses)
  names      they share rare words: painters, sites, collectors, mythological names (rare = used by at
             most 60 of the department's 33,629 objects)

score = 0.75 * meaning + 0.25 * names (both 0..1), or 1 for an accession match. Descriptions shared by more than
25 objects (such as "Terracotta kylix fragment") are too generic to point at one object, so they only count with
an accession match. Writes docs/data/related/related.json.gz and meta.json for docs/related.html.

    python analysis/related_match.py
"""
from __future__ import annotations

import datetime as dt
import gzip
import json
import math
import re
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SRC = HERE / "out" / "related"
OUT = ROOT / "docs" / "data" / "related"
MODEL = "sentence-transformers/all-MiniLM-L6-v2"
MIN_COS, MIN_SCORE, GENERIC = 0.52, 0.56, 25
PER_EXT, PER_OBJ = 6, 12
STOP = set("""a an and are as at be by for from in into is it its of on or the to with without his her their this that these those
one two three four five six part parts probably possibly perhaps ca about early late mid middle century centuries half quarter
third bce b.c a.d ad fragment fragments object objects museum metropolitan art new york collection department greek roman
period ware made various unknown""".split())


def words(t: str) -> set[str]:
    return {w for w in re.findall(r"[a-zà-ÿ][a-zà-ÿ'-]{2,}", t.lower()) if w not in STOP}


def met_objects():
    rows = json.loads((ROOT / "docs" / "objects.json").read_text(encoding="utf-8"))
    objs = []
    for r in rows:  # [id, accession, title, name, classification, culture, period, date, begin, end, medium, ..., tags at 18, ...]
        oid, acc, title, name, cls, culture, period, date, medium = r[0], r[1], r[2], r[3], r[4], r[5], r[6], r[7], r[10]
        tags = r[18] if len(r) > 18 and isinstance(r[18], list) else []
        maker = r[21] if len(r) > 21 and isinstance(r[21], str) else ""
        text = ". ".join(x for x in (title, name, culture, period, date, medium, maker, ", ".join(tags)) if x)
        objs.append({"id": oid, "acc": acc or "", "title": title or name or "", "text": text})
    return objs


ACC = re.compile(r"(?<![\w.])((?:L\.)?\d{2,4}(?:\.\d{1,5}){1,4}[a-z]?)(?![\w.])")
ACC_CUE = re.compile(r"(acc(?:ession)?\.?|no\.|nos\.|inv\.|number|m\.?m\.?a\.?|met)\s*$", re.I)


def accession_hits(text: str, accs: dict[str, list[int]]) -> set[int]:
    hits = set()
    for m in ACC.finditer(text):
        a = m.group(1)
        if a not in accs:
            continue
        # a number with two or more dots is specific enough on its own; one dot needs a cue such as "acc. no."
        if a.count(".") >= 2 or ACC_CUE.search(text[max(0, m.start() - 14):m.start()]):
            hits.update(accs[a])
    return hits


def main() -> None:
    from sentence_transformers import SentenceTransformer

    objs = met_objects()
    ext = []
    for f in sorted(SRC.glob("*.jsonl")):
        ext += [json.loads(l) for l in f.read_text(encoding="utf-8").splitlines() if l.strip()]
    ext = [e for e in ext if e.get("text")]
    print(f"{len(objs)} Met objects; {len(ext)} external records: {dict(Counter(e['source'] for e in ext))}")

    accs = defaultdict(list)
    for i, o in enumerate(objs):  # "74.51.365a, b" is found as 74.51.365a or 74.51.365
        a = o["acc"].split(",")[0].strip()
        for k in {a, re.sub(r"[a-z]+$", "", a)}:
            if k and i not in accs[k]:
                accs[k].append(i)
    # distinct Met descriptions; generic ones (shared by many objects) cannot single out an object
    groups = defaultdict(list)
    for i, o in enumerate(objs):
        groups[o["text"].lower()].append(i)
    gtexts = list(groups)
    gidx = {t: g for g, t in enumerate(gtexts)}
    gmembers = [groups[t] for t in gtexts]
    df = Counter(w for o in objs for w in words(o["text"]))
    rare = {w: math.log(len(objs) / c) for w, c in df.items() if c <= 60}

    model = SentenceTransformer(MODEL)
    enc = lambda xs: model.encode(xs, batch_size=128, normalize_embeddings=True, show_progress_bar=False, convert_to_numpy=True).astype(np.float32)
    G = enc(gtexts)
    E = enc([e["text"][:1000] for e in ext])
    print(f"embedded {len(gtexts)} distinct Met descriptions and {len(ext)} external records")

    links = {}  # (obj, ext) -> [score, cos, names, accession]

    def add(oi, ei, score, cos, names, acc):
        k = (oi, ei)
        if k not in links or links[k][0] < score:
            links[k] = [round(score, 3), round(cos, 3), names, acc]

    for ei, e in enumerate(ext):
        for oi in accession_hits(e["text"], accs):
            add(oi, ei, 1.0, float(G[gidx[objs[oi]["text"].lower()]] @ E[ei]), sorted(words(e["text"]) & words(objs[oi]["text"]) & rare.keys())[:6], True)
    print(f"accession matches: {len(links)}")

    ew = [words(e["text"]) for e in ext]
    for s in range(0, len(ext), 512):
        sims = E[s:s + 512] @ G.T
        for r, row in enumerate(sims):
            ei = s + r
            cand = np.argpartition(-row, 40)[:40] if len(row) > 40 else np.arange(len(row))
            got = 0
            for gi in sorted(cand, key=lambda g: -row[g]):
                cos = float(row[gi])
                if cos < MIN_COS or got >= PER_EXT:
                    break
                mem = gmembers[gi]
                if len(mem) > GENERIC:
                    continue
                shared = ew[ei] & words(objs[mem[0]]["text"]) & rare.keys()
                nscore = min(1.0, sum(rare[w] for w in shared) / 14)
                score = 0.75 * cos + 0.25 * nscore
                if score < MIN_SCORE:
                    continue
                for oi in mem:
                    add(oi, ei, score, cos, sorted(shared, key=lambda w: -rare[w])[:6], False)
                got += 1
    # keep the strongest few per object
    per = defaultdict(list)
    for (oi, ei), v in links.items():
        per[oi].append((v[0], ei, v))
    kept = []
    for oi, lst in per.items():
        for _, ei, v in sorted(lst, key=lambda x: -x[0])[:PER_OBJ]:
            kept.append([objs[oi]["id"], ei] + v)
    used = sorted({k[1] for k in kept})
    remap = {e: i for i, e in enumerate(used)}
    for k in kept:
        k[1] = remap[k[1]]
    out_ext = [{k: ext[e][k] for k in ("source", "id", "title", "date", "url", "collection")} | {"text": ext[e]["text"][:400]} for e in used]
    OUT.mkdir(parents=True, exist_ok=True)
    linked = {k[0] for k in kept}
    info = {o["id"]: [o["acc"], o["title"], o["text"][:300]] for o in objs if o["id"] in linked}
    data = {"external": out_ext, "links": kept, "objects": info,
            "fields": ["objectID", "external", "score", "meaning", "names", "accession"]}
    blob = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    (OUT / "related.json.gz").write_bytes(gzip.compress(blob, compresslevel=9, mtime=0))
    by_src = Counter(ext[e]["source"] for e in used)
    meta = {"built": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d"), "model": MODEL,
            "harvested": dict(Counter(e["source"] for e in ext)), "external_with_candidates": dict(by_src),
            "links": len(kept), "objects_with_candidates": len({k[0] for k in kept}),
            "accession_links": sum(1 for k in kept if k[5]), "thresholds": {"min_meaning": MIN_COS, "min_score": MIN_SCORE, "generic_over": GENERIC}}
    (OUT / "meta.json").write_text(json.dumps(meta, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(meta, indent=1))


if __name__ == "__main__":
    main()
