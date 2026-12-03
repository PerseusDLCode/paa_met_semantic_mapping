"""Harvest a Met department from the Collection API into one JSON-lines file for docs/live.html.

Uses the repo's own client (met_harvester/client.py): polite pacing, retries, one cached JSON per
object, so an interrupted run resumes where it stopped. Load the output in live.html with
"Or load records from files".

    python analysis/fetch_api.py                       # department 13 -> analysis/out/met_dept13.jsonl
    python analysis/fetch_api.py --department 13 --limit 500 --rate 20
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from met_harvester.client import MetClient  # noqa: E402

import requests  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--department", type=int, default=13)
    ap.add_argument("--limit", type=int, default=0, help="stop after this many objects (0 = all)")
    ap.add_argument("--rate", type=float, default=5, help="requests per second (the Met states 80 as its limit, but its bot protection may refuse faster bursts)")
    ap.add_argument("--cache", default=str(HERE.parent / "data" / "met" / "objects"), help="per-object JSON cache")
    ap.add_argument("--out", default=None, help="output .jsonl (default analysis/out/met_dept<N>.jsonl)")
    a = ap.parse_args()
    out = Path(a.out or HERE / "out" / f"met_dept{a.department}.jsonl")
    out.parent.mkdir(parents=True, exist_ok=True)
    client = MetClient(Path(a.cache), rate=a.rate)
    try:
        ids = client.object_ids(a.department)
    except requests.RequestException as e:
        sys.exit(f"Could not reach the Met Collection API: {e}")
    if a.limit:
        ids = ids[: a.limit]
    print(f"{len(ids)} objects listed for department {a.department}; cache {a.cache}")
    ok = failed = 0
    with open(out, "w", encoding="utf-8") as f:
        for n, oid in enumerate(ids, 1):
            for attempt in range(4):  # the Met answers 403 when it wants clients to slow down
                try:
                    f.write(json.dumps(client.get_object(oid), ensure_ascii=False) + "\n")
                    ok += 1
                    break
                except requests.HTTPError as e:
                    if e.response is not None and e.response.status_code == 403 and attempt < 3:
                        time.sleep(2 ** (attempt + 1))
                        continue
                    failed += 1
                    print(f"  {oid}: {e}", file=sys.stderr)
                    break
                except requests.RequestException as e:
                    failed += 1
                    print(f"  {oid}: {e}", file=sys.stderr)
                    break
            if n % 500 == 0 or n == len(ids):
                print(f"  {n}/{len(ids)} done, {failed} failed", flush=True)
    print(f"Wrote {ok} records to {out} ({os.path.getsize(out) / 1e6:.1f} MB). Load it in docs/live.html.")


if __name__ == "__main__":
    main()
