"""Find records related to the department's objects among the records related_sources.py harvested.

Exact matches come first; they need no score:
  object ID   the record is a copy of the object's own Met record: the Internet Archive's Met gallery items carry
              the Met object ID in their identifiers (mma_<title>_<objectID>)
  accession   the record cites the object's Met accession number, in its metadata or in its full text (OCR);
              the full-text hit is shown with the passage around it

Every other candidate gets a confidence from the evidence available for the pair, each part 0..1:
  metadata    0.75 x closeness in meaning of the two descriptions (cosine of all-MiniLM-L6-v2 embeddings, the
              semantic map's model) + 0.25 x shared rare names (painters, sites, collectors, mythological figures,
              words used by at most 60 of the department's 33,629 objects)
  full text   the best passage of the record's OCR text for this object: its rare names and title in one passage
  image       when both have a picture (related_images.py): 1 for the same photograph (perceptual hashes within 8
              bits), otherwise the CLIP ViT-B/32 cosine of the two images
confidence = weighted mean of the parts the pair has (metadata 0.5, full text 0.2, image 0.3); a part that cannot be
measured (no full text, no picture) is left out rather than counted as zero.

Candidates come from closeness of the descriptions and from closeness of the pictures; descriptions shared by more
than 25 objects (such as "Terracotta kylix fragment") cannot single out an object and only count through an exact
match or a picture. Writes docs/data/related/related.json.gz and meta.json for docs/related.html.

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
W = {"meta": 0.5, "ocr": 0.2, "image": 0.3}
MIN_COS, MIN_CONF, GENERIC = 0.52, 0.45, 25
PER_EXT, PER_OBJ, MAX_OBJ_PER_EXT, MAX_EXACT = 6, 12, 30, 60
IMG_FIND, SAME_PHOTO = 0.90, 8
EXACT_NAMES = {1: "object ID", 2: "accession in metadata", 3: "accession in full text"}
STOP = set("""a an and are as at be by for from in into is it its of on or the to with without his her their this that these those
one two three four five six part parts probably possibly perhaps ca about early late mid middle century centuries half quarter
third bce b.c a.d ad fragment fragments object objects museum metropolitan art new york collection department greek roman
period ware made various unknown""".split())


def words(t: str) -> set[str]:
    return {w for w in re.findall(r"[a-zà-ÿ][a-zà-ÿ'-]{2,}", t.lower()) if w not in STOP}


def met_objects():
    rows = json.loads((ROOT / "docs" / "objects.json").read_text(encoding="utf-8"))
    objs = []
    for r in rows:  # [id, accession, title, name, classification, culture, period, date, begin, end, medium, ..., tags at 18, maker at 21]
        oid, acc, title, name, culture, period, date, medium = r[0], r[1], r[2], r[3], r[5], r[6], r[7], r[10]
        tags = r[18] if len(r) > 18 and isinstance(r[18], list) else []
        maker = r[21] if len(r) > 21 and isinstance(r[21], str) else ""
        text = ". ".join(x for x in (title, name, culture, period, date, medium, maker, ", ".join(tags)) if x)
        objs.append({"id": oid, "acc": acc or "", "title": title or name or "", "text": text})
    return objs


def met_pictures() -> dict[int, str]:
    snap, out = ROOT / "docs" / "data" / "dept13", {}
    if (snap / "manifest.json").exists():
        for p in json.loads((snap / "manifest.json").read_text())["parts"]:
            for line in gzip.decompress((snap / p["file"]).read_bytes()).decode("utf-8").splitlines():
                r = json.loads(line)
                if r.get("primaryImageSmall"):
                    out[r["objectID"]] = r["primaryImageSmall"]
    return out


ACC = re.compile(r"(?<![\w.])((?:L\.)?\d{2,4}(?:\.\d{1,5}){1,4}[a-z]?)(?!\w|\.\w)")  # a full stop may end the sentence
ACC_CUE = re.compile(r"(acc(?:ession)?\.?|no\.|nos\.|inv\.|number|m\.?m\.?a\.?|met)\s*[:#]?\s*$", re.I)


def accession_hits(text: str, accs: dict[str, list[int]]):
    """(object index, position) for each Met accession number cited; numbers with one dot need a cue ("acc. no.")."""
    for m in ACC.finditer(text):
        a = m.group(1)
        if a in accs and (a.count(".") >= 2 or ACC_CUE.search(text[max(0, m.start() - 16):m.start()])):
            for oi in accs[a]:
                yield oi, m.start()


def snippet(text: str, pos: int, n: int = 110) -> str:
    s = re.sub(r"\s+", " ", text[max(0, pos - n):pos + n]).strip()
    return ("…" if pos > n else "") + s + "…"


def ocr_text(e: dict) -> str | None:
    if not e.get("ocr"):
        return None
    p = SRC / "ocr" / e["source"] / (re.sub(r"[^\w.-]+", "_", e["id"])[:150] + ".txt.gz")
    return gzip.decompress(p.read_bytes()).decode("utf-8", "replace") if p.exists() else None


def main() -> None:
    from sentence_transformers import SentenceTransformer

    objs = met_objects()
    ext = []
    for f in sorted(SRC.glob("*.jsonl")):
        ext += [json.loads(l) for l in f.read_text(encoding="utf-8").splitlines() if l.strip()]
    ext = [e for e in ext if e.get("text")]
    print(f"{len(objs)} Met objects; {len(ext)} external records: {dict(Counter(e['source'] for e in ext))}; "
          f"{sum(1 for e in ext if e.get('ocr'))} with full text, {sum(1 for e in ext if e.get('image'))} with a picture")

    accs, byid = defaultdict(list), {o["id"]: i for i, o in enumerate(objs)}
    for i, o in enumerate(objs):  # "74.51.365a, b" is found as 74.51.365a or 74.51.365
        a = o["acc"].split(",")[0].strip()
        for k in {a, re.sub(r"[a-z]+$", "", a)}:
            if k and i not in accs[k]:
                accs[k].append(i)
    groups = defaultdict(list)
    for i, o in enumerate(objs):
        groups[o["text"].lower()].append(i)
    gtexts = list(groups)
    gidx = {t: g for g, t in enumerate(gtexts)}
    gmembers = [groups[t] for t in gtexts]
    df = Counter(w for o in objs for w in words(o["text"]))
    rare = {w: math.log(len(objs) / c) for w, c in df.items() if c <= 60}
    owords = [words(o["text"]) & rare.keys() for o in objs]

    model = SentenceTransformer(MODEL)
    enc = lambda xs: model.encode(xs, batch_size=128, normalize_embeddings=True, show_progress_bar=False, convert_to_numpy=True).astype(np.float32)
    G = enc(gtexts)
    E = enc([e["text"][:1000] for e in ext])
    print(f"embedded {len(gtexts)} distinct Met descriptions and {len(ext)} external records")
    tcos = lambda oi, ei: float(G[gidx[objs[oi]["text"].lower()]] @ E[ei])
    ew = [words(e["text"]) for e in ext]

    def meta(oi, ei):
        shared = ew[ei] & owords[oi]
        return 0.75 * max(0.0, tcos(oi, ei)) + 0.25 * min(1.0, sum(rare[w] for w in shared) / 14), sorted(shared, key=lambda w: -rare[w])[:6]

    exact: dict[tuple, list] = {}  # (oi, ei) -> [kind, snippet]
    cand: set[tuple] = set()
    # ---- exact: object ID
    for ei, e in enumerate(ext):
        m = re.fullmatch(r"mma_.*_(\d+)", e["id"]) if e["source"] == "ia" else None
        if m and int(m.group(1)) in byid:
            exact[(byid[int(m.group(1))], ei)] = [1, ""]
    copies = {ei for (_, ei) in exact}
    # ---- exact: accession numbers in metadata
    for ei, e in enumerate(ext):
        for oi, pos in accession_hits(e["text"], accs):
            if (oi, ei) not in exact:
                exact[(oi, ei)] = [2, snippet(e["text"], pos)]
    print(f"exact: {len(copies)} by object ID, {sum(1 for v in exact.values() if v[0] == 2)} accessions cited in metadata")
    # ---- candidates by meaning
    per_ext = Counter()
    for s in range(0, len(ext), 512):
        sims = E[s:s + 512] @ G.T
        for r, row in enumerate(sims):
            ei = s + r
            if ei in copies:
                continue
            top = np.argpartition(-row, 40)[:40] if len(row) > 40 else np.arange(len(row))
            got = 0
            for gi in sorted(top, key=lambda g: -row[g]):
                if row[gi] < MIN_COS or got >= PER_EXT or per_ext[ei] >= MAX_OBJ_PER_EXT:
                    break
                mem = gmembers[gi]
                if len(mem) > GENERIC:
                    continue
                for oi in mem[:MAX_OBJ_PER_EXT - per_ext[ei]]:
                    cand.add((oi, ei)); per_ext[ei] += 1
                got += 1
    print(f"candidates by meaning: {len(cand)}")
    # ---- images: evidence for every pair with pictures on both sides, and candidates by picture
    npz = SRC / "images.npz"
    if npz.exists():
        z = np.load(npz, allow_pickle=False)
        mrow = {int(k): i for i, k in enumerate(z["met_id"])}
        erow = {str(k): i for i, k in enumerate(z["ext_key"])}
        MV, EV = z["met_clip"].astype(np.float32), z["ext_clip"].astype(np.float32)
        MH, EH = z["met_phash"].astype(np.int64), z["ext_phash"].astype(np.int64)
        ham = lambda a, b: bin((int(MH[a]) ^ int(EH[b])) & ((1 << 64) - 1)).count("1")
        ekey = {f"{e['source']}:{e['id']}": i for i, e in enumerate(ext)}
        mids = [int(k) for k in z["met_id"]]
        for s in range(0, len(EV), 1024):
            sims = EV[s:s + 1024] @ MV.T
            for r, row in enumerate(sims):
                ei = ekey.get(str(z["ext_key"][s + r]))
                if ei is None:
                    continue
                for a in np.argsort(-row)[:3]:
                    if row[a] < IMG_FIND and ham(a, s + r) > SAME_PHOTO:
                        break
                    if mids[a] in byid:
                        cand.add((byid[mids[a]], ei))

        def img_part(oi, ei):
            a, b = mrow.get(objs[oi]["id"]), erow.get(f"{ext[ei]['source']}:{ext[ei]['id']}")
            if a is None or b is None:
                return None, None
            d = ham(a, b)
            return (1.0 if d <= SAME_PHOTO else max(0.0, float(MV[a] @ EV[b]))), d
    else:
        def img_part(oi, ei):
            return None, None
    print(f"candidates after pictures: {len(cand)}")
    # ---- full text: accession numbers cited in it (exact), and the best passage for each candidate
    by_ext = defaultdict(list)
    for oi, ei in cand:
        by_ext[ei].append(oi)
    ocr_part, n_ocr = {}, 0
    for ei, e in enumerate(ext):
        t = ocr_text(e)
        if not t:
            continue
        n_ocr += 1
        for oi, pos in accession_hits(t, accs):
            if (oi, ei) not in exact:
                exact[(oi, ei)] = [3, snippet(t, pos)]
        if by_ext.get(ei):
            toks = t.split()
            chunks = [" ".join(toks[k:k + 140]) for k in range(0, len(toks), 100)]
            cw = [words(c) for c in chunks]
            for oi in by_ext[ei]:
                title = objs[oi]["title"].lower()
                best, bk = 0.0, -1
                for k, ws in enumerate(cw):
                    sc = min(1.0, sum(rare[w] for w in ws & owords[oi]) / 20)
                    if len(title.split()) >= 3 and title in chunks[k].lower():
                        sc = min(1.0, sc + 0.4)
                    if sc > best:
                        best, bk = sc, k
                ocr_part[(oi, ei)] = (round(best, 3), chunks[bk][:260] + "…" if bk >= 0 and best > 0 else "")
    print(f"full text read for {n_ocr} records; exact by accession in full text: {sum(1 for v in exact.values() if v[0] == 3)}")
    # ---- rows: [objectID, ext, confidence, exact, metadata, full text, image, photo-hash distance, names, passage]
    rows = []
    for (oi, ei), (kind, snip) in exact.items():
        m, names = meta(oi, ei)
        im, d = img_part(oi, ei)
        o = ocr_part.get((oi, ei), (None, ""))[0] if ext[ei].get("ocr") else None
        rows.append([objs[oi]["id"], ei, 1.0, kind, round(m, 3), o, None if im is None else round(im, 3), d, names, snip])
    for oi, ei in cand:
        if (oi, ei) in exact:
            continue
        m, names = meta(oi, ei)
        if len(groups[objs[oi]["text"].lower()]) > GENERIC:
            m = min(m, 0.3)  # a generic description says little about this one object
        parts = {"meta": m}
        o, passage = ocr_part.get((oi, ei), (None, ""))
        if ext[ei].get("ocr") and o is not None:
            parts["ocr"] = o
        im, d = img_part(oi, ei)
        if im is not None:
            parts["image"] = im
        conf = sum(W[k] * v for k, v in parts.items()) / sum(W[k] for k in parts)
        if conf < MIN_CONF:
            continue
        rows.append([objs[oi]["id"], ei, round(conf, 3), 0, round(m, 3), parts.get("ocr"), None if im is None else round(im, 3), d, names, passage])
    # every exact match (up to 60 an object), then the most confident others (up to 12)
    per = defaultdict(list)
    for r in rows:
        per[r[0]].append(r)
    kept = []
    for oid, lst in per.items():
        ex = sorted((r for r in lst if r[3]), key=lambda r: (r[3], -r[4]))[:MAX_EXACT]
        rest = sorted((r for r in lst if not r[3]), key=lambda r: -r[2])[:PER_OBJ]
        kept += ex + rest
    used = sorted({r[1] for r in kept})
    remap = {e: i for i, e in enumerate(used)}
    for r in kept:
        r[1] = remap[r[1]]
    out_ext = [{k: ext[e].get(k, "") for k in ("source", "id", "title", "date", "url", "collection", "image")} | {"text": ext[e]["text"][:400], "ocr": bool(ext[e].get("ocr"))} for e in used]
    pics = met_pictures()
    linked = {r[0] for r in kept}
    info = {o["id"]: [o["acc"], o["title"], o["text"][:300], pics.get(o["id"], "")] for o in objs if o["id"] in linked}
    OUT.mkdir(parents=True, exist_ok=True)
    data = {"external": out_ext, "links": kept, "objects": info, "weights": W, "exact_kinds": EXACT_NAMES,
            "fields": ["objectID", "external", "confidence", "exact (0 none, 1 object ID, 2 accession in metadata, 3 accession in full text)",
                       "metadata", "full text", "image", "photo hash distance", "shared names", "passage"]}
    blob = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    (OUT / "related.json.gz").write_bytes(gzip.compress(blob, compresslevel=9, mtime=0))
    meta_out = {"built": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d"), "model": MODEL, "weights": W,
                "harvested": dict(Counter(e["source"] for e in ext)), "with_full_text": n_ocr,
                "with_picture": sum(1 for e in ext if e.get("image")),
                "external_with_candidates": dict(Counter(ext[e]["source"] for e in used)),
                "links": len(kept), "objects_with_candidates": len(linked),
                "exact": {EXACT_NAMES[k]: sum(1 for r in kept if r[3] == k) for k in EXACT_NAMES},
                "objects_with_exact": len({r[0] for r in kept if r[3]}),
                "scored": sum(1 for r in kept if not r[3]), "with_image_evidence": sum(1 for r in kept if r[6] is not None),
                "same_photograph": sum(1 for r in kept if r[7] is not None and r[7] <= SAME_PHOTO),
                "thresholds": {"min_meaning": MIN_COS, "min_confidence": MIN_CONF, "generic_over": GENERIC, "image_find": IMG_FIND}}
    (OUT / "meta.json").write_text(json.dumps(meta_out, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(meta_out, indent=1))


if __name__ == "__main__":
    main()
