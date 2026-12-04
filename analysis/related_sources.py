"""Harvest candidate records about Greek and Roman art from three sources, for related_match.py.

  cdm    The Met's Thomas J. Watson Library Digital Collections on CONTENTdm (libmma.contentdm.oclc.org)
  ia     The Internet Archive: The Met's image gallery and items published or contributed by The Met
  jstor  Articles of the Metropolitan Museum Journal and The Metropolitan Museum of Art Bulletin, which JSTOR
         hosts; JSTOR has no open search API, so their metadata comes from Crossref and each links to JSTOR

Writes analysis/out/related/<source>.jsonl, one record per line:
  {"source", "id", "title", "text", "date", "url", "collection"}

    python analysis/related_sources.py              # all sources
    python analysis/related_sources.py --only ia --limit 200
"""
from __future__ import annotations

import argparse
import html
import json
import re
import sys
import time
import urllib.parse
from pathlib import Path

import requests

HERE = Path(__file__).resolve().parent
OUT = HERE / "out" / "related"
UA = {"User-Agent": "met-harvester-diagnostics (https://github.com/giuliataurino/met-harvester-diagnostics-department13)"}

# words that bring up Greek, Roman, Etruscan and Cypriot material without flooding the results
TERMS = ["greek", "roman", "etruscan", "cypriot", "cyprus", "cesnola", "hellenistic", "attic", "athenian",
         "corinthian", "boeotian", "laconian", "minoan", "mycenaean", "cycladic", "classical antiquities",
         "antiquities", "kylix", "amphora", "krater", "lekythos", "hydria", "oinochoe", "skyphos", "pyxis",
         "red-figure", "black-figure", "sarcophagus", "intaglio", "cameo", "pompeii", "boscoreale", "kouros",
         "stele", "herakles", "dionysos", "athena", "aphrodite", "satyr", "maenad"]

S = requests.Session()
S.headers.update(UA)


def get(url: str, params=None, tries: int = 4, pause: float = 0.4):
    for k in range(tries):
        try:
            r = S.get(url, params=params, timeout=60)
            if r.status_code in (429, 500, 502, 503, 504):
                raise requests.HTTPError(f"HTTP {r.status_code}")
            r.raise_for_status()
            time.sleep(pause)
            return r
        except (requests.RequestException, ValueError) as e:
            if k == tries - 1:
                raise
            print(f"    retry {k + 1} after {e}", file=sys.stderr)
            time.sleep(2 ** (k + 1))


def clean(v) -> str:
    if isinstance(v, list):
        v = "; ".join(clean(x) for x in v if x)
    if isinstance(v, dict) or v is None:
        return ""
    v = html.unescape(re.sub(r"<[^>]+>", " ", str(v)))
    return re.sub(r"\s+", " ", v).strip()


# ---------------------------------------------------------------- CONTENTdm
CDM = "https://libmma.contentdm.oclc.org"


def cdm(limit: int) -> list[dict]:
    ws = CDM + "/digital/bl/dmwebservices/index.php?q="
    colls = get(ws + "dmGetCollectionList/json").json()
    names = {c["secondary_alias"] if "secondary_alias" in c else c["alias"].strip("/"): c.get("name", "") for c in colls}
    print(f"  CONTENTdm: {len(colls)} collections: " + "; ".join(f"{a} ({n})" for a, n in list(names.items())[:40]))
    fields = "title!descri!subjec!date!creato!identi!relati!covera!type!format!source"
    recs: dict[str, dict] = {}
    for term in TERMS:
        start, got = 1, 0
        q = urllib.parse.quote(f"CISOSEARCHALL^{term}^all^and", safe="^")
        while True:
            url = ws + f"dmQuery/all/{q}/{fields}/nosort/1024/{start}/1/0/0/0/0/0/json"
            try:
                j = get(url).json()
            except Exception as e:
                print(f"    {term}: {e}", file=sys.stderr)
                break
            rows = j.get("records") or []
            for r in rows:
                alias = str(r.get("collection", "")).strip("/")
                key = f"{alias}/{r.get('pointer')}"
                if key in recs:
                    continue
                text = ". ".join(x for x in (clean(r.get(f)) for f in ("title", "descri", "subjec", "covera", "creato", "relati", "source", "identi")) if x)
                recs[key] = {"source": "cdm", "id": key, "title": clean(r.get("title")) or "(untitled)", "text": text,
                             "date": clean(r.get("date")), "url": f"{CDM}/digital/collection/{alias}/id/{r.get('pointer')}",
                             "collection": names.get(alias, alias)}
            got += len(rows)
            total = int((j.get("pager") or {}).get("total") or 0)
            start += 1024
            if not rows or start > total or (limit and len(recs) >= limit):
                break
        print(f"    {term!r}: {got} hits, {len(recs)} distinct so far", flush=True)
        if limit and len(recs) >= limit:
            break
    return list(recs.values())


# ---------------------------------------------------------------- Internet Archive
IA_SCOPE = ('(collection:(metropolitanmuseumofart-gallery) OR creator:("Metropolitan Museum of Art") '
            'OR publisher:("Metropolitan Museum of Art") OR contributor:("Metropolitan Museum of Art"))')


def ia(limit: int) -> list[dict]:
    words = " OR ".join(f'"{t}"' if " " in t else t for t in TERMS)
    q = f"{IA_SCOPE} AND ({words})"
    recs, cursor = {}, None
    while True:
        p = {"q": q, "fields": "identifier,title,description,subject,date,creator,collection,mediatype", "count": 5000}
        if cursor:
            p["cursor"] = cursor
        j = get("https://archive.org/services/search/v1/scrape", p).json()
        for it in j.get("items", []):
            i = it.get("identifier")
            if not i or i in recs:
                continue
            desc = clean(it.get("description"))[:1500]
            text = ". ".join(x for x in (clean(it.get("title")), desc, clean(it.get("subject")), clean(it.get("creator"))) if x)
            coll = it.get("collection")
            recs[i] = {"source": "ia", "id": i, "title": clean(it.get("title")) or i, "text": text, "date": clean(it.get("date"))[:10],
                       "url": f"https://archive.org/details/{i}", "collection": clean(coll if isinstance(coll, str) else (coll or [""])[0])}
        print(f"  Internet Archive: {len(recs)} of {j.get('total')} items", flush=True)
        cursor = j.get("cursor")
        if not cursor or (limit and len(recs) >= limit):
            break
    return list(recs.values())


# ---------------------------------------------------------------- JSTOR, through Crossref
JOURNALS = {"0077-8958": "Metropolitan Museum Journal", "2169-3072": "Metropolitan Museum Journal",
            "0026-1521": "The Metropolitan Museum of Art Bulletin", "1943-2003": "The Metropolitan Museum of Art Bulletin"}


def jstor(limit: int) -> list[dict]:
    recs = {}
    for issn, jname in JOURNALS.items():
        cursor, n = "*", 0
        while cursor:
            p = {"filter": f"issn:{issn}", "rows": 1000, "cursor": cursor, "mailto": "noreply@github.com",
                 "select": "DOI,title,subtitle,abstract,issued,author,URL,container-title,page,volume,issue"}
            try:
                j = get("https://api.crossref.org/works", p, pause=1.0).json()["message"]
            except Exception as e:
                print(f"  Crossref {issn}: {e}", file=sys.stderr)
                break
            items = j.get("items", [])
            for it in items:
                doi = it.get("DOI", "").lower()
                if not doi or doi in recs:
                    continue
                title = clean(" ".join((it.get("title") or []) + (it.get("subtitle") or [])))
                if not title or re.fullmatch(r"(front|back) matter|volume information|.*table of contents.*", title, re.I):
                    continue
                parts = (it.get("issued") or {}).get("date-parts") or [[None]]
                year = str(parts[0][0] or "")
                auth = ", ".join(clean(f"{a.get('given', '')} {a.get('family', '')}") for a in (it.get("author") or [])[:4])
                url = f"https://www.jstor.org/stable/{doi.split('/', 1)[1]}" if doi.startswith("10.2307/") else f"https://doi.org/{doi}"
                recs[doi] = {"source": "jstor", "id": doi, "title": title, "text": ". ".join(x for x in (title, clean(it.get("abstract")), auth) if x),
                             "date": year, "url": url, "collection": f"{jname}{', vol. ' + str(it.get('volume')) if it.get('volume') else ''}"}
                n += 1
            cursor = j.get("next-cursor") if items else None
            if limit and len(recs) >= limit:
                break
        print(f"  Crossref {issn} ({jname}): {n} articles", flush=True)
    return list(recs.values())


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--only", choices=["cdm", "ia", "jstor"], action="append")
    ap.add_argument("--limit", type=int, default=0, help="stop each source after about this many records (0 = all)")
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    ok = 0
    for name, fn in (("cdm", cdm), ("ia", ia), ("jstor", jstor)):
        if a.only and name not in a.only:
            continue
        print(f"{name}:", flush=True)
        try:
            recs = fn(a.limit)
        except Exception as e:
            print(f"  {name} failed: {e}", file=sys.stderr)
            continue
        with open(OUT / f"{name}.jsonl", "w", encoding="utf-8") as f:
            for r in recs:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        print(f"  wrote {len(recs)} records to {OUT.relative_to(HERE.parent)}/{name}.jsonl", flush=True)
        ok += 1
    if not ok:
        sys.exit("No source could be harvested.")


if __name__ == "__main__":
    main()
