"""Publish harvested Met records with the website, so the browser pages need not call the Met.

Reads the JSON-lines file written by fetch_api.py and writes docs/data/dept<N>/: gzipped parts of a few
thousand records each (sorted by objectID, byte-for-byte stable when nothing changed) and manifest.json.
The live audit and the diagnostics page load these with "Load published snapshot".

    python analysis/fetch_api.py && python analysis/publish_snapshot.py
"""
import argparse
import datetime as dt
import gzip
import io
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--department", type=int, default=13)
    ap.add_argument("--src", default=None, help="JSON lines from fetch_api.py (default analysis/out/met_dept<N>.jsonl)")
    ap.add_argument("--listed", type=int, default=0, help="objects the API listed for the department, if known")
    ap.add_argument("--per-part", type=int, default=4000)
    a = ap.parse_args()
    src = Path(a.src or HERE / "out" / f"met_dept{a.department}.jsonl")
    recs = {}
    for line in src.read_text(encoding="utf-8").splitlines():
        if line.strip():
            r = json.loads(line)
            if isinstance(r, dict) and r.get("objectID") is not None:
                recs[r["objectID"]] = r
    if not recs:
        raise SystemExit(f"No records in {src}; nothing published.")
    out = ROOT / "docs" / "data" / f"dept{a.department}"
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("part-*.jsonl.gz"):
        old.unlink()
    ids = sorted(recs)
    parts = []
    for k in range(0, len(ids), a.per_part):
        chunk = "".join(json.dumps(recs[i], ensure_ascii=False, sort_keys=True) + "\n" for i in ids[k:k + a.per_part])
        buf = io.BytesIO()
        with gzip.GzipFile(fileobj=buf, mode="wb", mtime=0, compresslevel=9) as g:  # mtime 0: same data, same bytes
            g.write(chunk.encode("utf-8"))
        name = f"part-{k // a.per_part:03d}.jsonl.gz"
        (out / name).write_bytes(buf.getvalue())
        parts.append({"file": name, "records": len(ids[k:k + a.per_part]), "bytes": len(buf.getvalue())})
    manifest = {"department": a.department, "records": len(ids), "listed": a.listed or None,
                "harvested": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d"), "parts": parts}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8")
    print(f"Published {len(ids)} records in {len(parts)} parts ({sum(p['bytes'] for p in parts) / 1e6:.1f} MB) to {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
