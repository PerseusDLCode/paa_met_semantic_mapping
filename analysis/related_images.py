"""Image fingerprints for related_match.py: the Met's own images of the department's objects, and the images of
external records that have them (CONTENTdm photographs, Internet Archive image items).

Two fingerprints per image:
  phash  a 64-bit perceptual hash; a small Hamming distance means the same photograph (resized or recompressed)
  clip   a CLIP ViT-B/32 image embedding; a high cosine means the images look alike (same object, another view,
         or a very similar object)

Met images come from the published snapshot (docs/data/dept13, field primaryImageSmall); objects without an image
are skipped, as are external records without one (JSTOR articles have none). Fingerprints are cached by image URL in
analysis/out/imgcache/, which the workflow keeps between runs, so later runs only fetch new images.
Writes analysis/out/related/images.npz.

    python analysis/related_images.py
"""
from __future__ import annotations

import gzip
import io
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import requests

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SRC = HERE / "out" / "related"
CACHE = HERE / "out" / "imgcache" / "fingerprints.npz"
SNAP = ROOT / "docs" / "data" / "dept13"
UA = {"User-Agent": "met-harvester-diagnostics (https://github.com/giuliataurino/met-harvester-diagnostics-department13)"}


def met_images() -> dict[int, str]:
    man = SNAP / "manifest.json"
    if not man.exists():
        return {}
    out = {}
    for p in json.loads(man.read_text())["parts"]:
        for line in gzip.decompress((SNAP / p["file"]).read_bytes()).decode("utf-8").splitlines():
            r = json.loads(line)
            u = r.get("primaryImageSmall") or r.get("primaryImage")
            if u:
                out[r["objectID"]] = u
    return out


def ext_images(met: dict[int, str]) -> dict[str, str]:
    """External pictures, leaving out the Internet Archive's copies of the department's own records."""
    import re
    out = {}
    for f in SRC.glob("*.jsonl"):
        for line in f.read_text(encoding="utf-8").splitlines():
            if line.strip():
                e = json.loads(line)
                m = re.fullmatch(r"mma_.*_(\d+)", e["id"]) if e["source"] == "ia" else None
                if e.get("image") and not (m and int(m.group(1)) in met):
                    out[f"{e['source']}:{e['id']}"] = e["image"]
    return out


def main() -> None:
    from PIL import Image
    import imagehash
    from sentence_transformers import SentenceTransformer

    met = met_images()
    ext = ext_images(met)
    print(f"images: {len(met)} Met objects, {len(ext)} external records", flush=True)
    if not met:
        print("No published snapshot with image URLs yet (docs/data/dept13); image matching is skipped this run.")
        return
    cache = {}
    if CACHE.exists():
        z = np.load(CACHE, allow_pickle=False)
        cache = {u: (int(h), v) for u, h, v in zip(z["url"], z["phash"], z["clip"])}
    urls = sorted(set(met.values()) | set(ext.values()))
    todo = [u for u in urls if u not in cache]
    print(f"{len(urls)} distinct image URLs, {len(urls) - len(todo)} cached, {len(todo)} to fetch", flush=True)

    sess = requests.Session()
    sess.headers.update(UA)

    def fetch(u):
        for k in range(3):
            try:
                r = sess.get(u, timeout=40)
                if r.status_code == 404:
                    return u, None
                r.raise_for_status()
                im = Image.open(io.BytesIO(r.content)).convert("RGB")
                im.thumbnail((448, 448))
                return u, im
            except Exception:
                time.sleep(2 ** k)
        return u, None

    model = SentenceTransformer("sentence-transformers/clip-ViT-B-32")
    t0, done, failed = time.time(), 0, 0
    with ThreadPoolExecutor(8) as pool:
        for s in range(0, len(todo), 256):
            got = [x for x in pool.map(fetch, todo[s:s + 256])]
            ok = [(u, im) for u, im in got if im is not None]
            failed += len(got) - len(ok)
            if ok:
                vecs = model.encode([im for _, im in ok], batch_size=64, normalize_embeddings=True, convert_to_numpy=True, show_progress_bar=False)
                for (u, im), v in zip(ok, vecs):
                    h = int(str(imagehash.phash(im)), 16)
                    cache[u] = (h - (1 << 64) if h >= (1 << 63) else h, v.astype(np.float16))
            done += len(got)
            print(f"  {done}/{len(todo)} images, {failed} unavailable, {time.time() - t0:.0f} s", flush=True)
            if done % 2048 < 256 or done == len(todo):  # save as we go, so a stopped run keeps its work
                CACHE.parent.mkdir(parents=True, exist_ok=True)
                ks = sorted(cache)
                np.savez(CACHE, url=np.array(ks), phash=np.array([cache[k][0] for k in ks], dtype=np.int64), clip=np.stack([cache[k][1] for k in ks]))
            if time.time() - t0 > 1.8 * 3600:
                print("  time budget reached; the rest is fetched next run", flush=True)
                break

    def pack(d):
        keys = [k for k, u in d.items() if u in cache]
        if not keys:
            return np.array([]), np.zeros((0,), np.int64), np.zeros((0, 512), np.float16)
        return np.array([str(k) for k in keys]), np.array([cache[d[k]][0] for k in keys], np.int64), np.stack([cache[d[k]][1] for k in keys])
    mk, mh, mv = pack(met)
    ek, eh, ev = pack(ext)
    SRC.mkdir(parents=True, exist_ok=True)
    np.savez(SRC / "images.npz", met_id=mk, met_phash=mh, met_clip=mv, ext_key=ek, ext_phash=eh, ext_clip=ev)
    print(f"fingerprints: {len(mk)} Met images, {len(ek)} external images", flush=True)


if __name__ == "__main__":
    sys.exit(main())
