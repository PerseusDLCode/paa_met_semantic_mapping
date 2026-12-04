"""Harvest candidate records about Greek and Roman art from three sources, for related_match.py.

  cdm    The Met's Thomas J. Watson Library Digital Collections on CONTENTdm (libmma.contentdm.oclc.org)
  ia     The Internet Archive: The Met's image gallery and items published or contributed by The Met
  jstor  Articles of the Metropolitan Museum Journal and The Metropolitan Museum of Art Bulletin, which JSTOR
         hosts; JSTOR has no open search API, so their metadata comes from Crossref and each links to JSTOR

Writes analysis/out/related/<source>.jsonl, one record per line:
  {"source", "id", "title", "text", "date", "url", "collection", "image" (pictures only), "ocr" (has full text)}
and the full text (OCR) of records that have it in analysis/out/related/ocr/<source>/<id>.txt.gz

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
BROWSER = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36",
           "Accept": "application/json, text/xml, text/plain, */*", "Accept-Language": "en-US,en;q=0.9"}


PICTURE = re.compile(r"photograph|image|picture|negative|lantern slide|glass plate|print|jpe?g|jp2|png|tiff?", re.I)


def cdm_rec(alias: str, ptr, title: str, text: str, date: str, coll: str, kind: str = "") -> dict:
    """kind: the record's type, format or file type; pictures get a thumbnail for image matching."""
    r = {"source": "cdm", "id": f"{alias}/{ptr}", "title": title or "(untitled)", "text": text, "date": date,
         "url": f"{CDM}/digital/collection/{alias}/id/{ptr}", "collection": coll}
    if PICTURE.search(kind or ""):
        r["image"] = f"{CDM}/digital/api/singleitem/collection/{alias}/id/{ptr}/thumbnail"
    return r


def cdm_probe() -> str:
    """CONTENTdm sites differ in which public interface they leave open; try each and log the answers."""
    tries = [("webservices", CDM + "/digital/bl/dmwebservices/index.php?q=dmGetCollectionList/json"),
             ("site-api", CDM + "/digital/api/search/searchterm/greek/maxRecords/5"),
             ("oai", CDM + "/oai/oai.php?verb=Identify")]
    for name, url in tries:
        for hdr in (UA, BROWSER):
            try:
                r = S.get(url, headers=hdr, timeout=60)
                print(f"    probe {name} ({'browser' if hdr is BROWSER else 'plain'} agent): HTTP {r.status_code}, {r.headers.get('content-type', '')}, {r.text[:120]!r}", flush=True)
                if r.ok and ("json" in r.headers.get("content-type", "") or "<OAI-PMH" in r.text):
                    S.headers.update(hdr)
                    return name
            except requests.RequestException as e:
                print(f"    probe {name}: {e}", flush=True)
    return ""


def cdm(limit: int) -> list[dict]:
    way = cdm_probe()
    if not way:
        raise RuntimeError("every CONTENTdm interface refused this client (see the probes above)")
    print(f"  CONTENTdm: using {way}", flush=True)
    recs: dict[str, dict] = {}
    if way == "webservices":
        ws = CDM + "/digital/bl/dmwebservices/index.php?q="
        names = {c["alias"].strip("/"): c.get("name", "") for c in get(ws + "dmGetCollectionList/json").json()}
        fields = "title!descri!subjec!date!creato!identi!relati!covera!type!format!source!full"
        for term in TERMS:
            start, q = 1, urllib.parse.quote(f"CISOSEARCHALL^{term}^all^and", safe="^")
            while True:
                try:
                    j = get(ws + f"dmQuery/all/{q}/{fields}/nosort/1024/{start}/1/0/0/0/0/0/json").json()
                except Exception as e:
                    print(f"    {term}: {e}", file=sys.stderr); break
                rows = j.get("records") or []
                for r in rows:
                    alias = str(r.get("collection", "")).strip("/")
                    text = ". ".join(x for x in (clean(r.get(f)) for f in ("title", "descri", "subjec", "covera", "creato", "relati", "source", "identi")) if x)
                    rec = recs.setdefault(f"{alias}/{r.get('pointer')}", cdm_rec(alias, r.get("pointer"), clean(r.get("title")), text, clean(r.get("date")), names.get(alias, alias), " ".join(clean(r.get(f)) for f in ("type", "format", "filetype"))))
                    if clean(r.get("full")):
                        save_ocr(rec, clean(r.get("full")))
                start += 1024
                if not rows or start > int((j.get("pager") or {}).get("total") or 0):
                    break
            print(f"    {term!r}: {len(recs)} distinct so far", flush=True)
            if limit and len(recs) >= limit:
                break
    elif way == "site-api":
        for term in TERMS:
            page = 1
            while True:
                try:
                    j = get(CDM + f"/digital/api/search/searchterm/{urllib.parse.quote(term)}/maxRecords/100/page/{page}").json()
                except Exception as e:
                    print(f"    {term}: {e}", file=sys.stderr); break
                items = j.get("items") or []
                for it in items:
                    m = re.search(r"/collection/([^/]+)/id/(\d+)", it.get("itemLink", ""))
                    if not m:
                        continue
                    vals = [clean(f.get("value")) for f in it.get("metadataFields") or [] if isinstance(f, dict)]
                    title = clean(it.get("title")) or (vals[0] if vals else "")
                    recs.setdefault(f"{m.group(1)}/{m.group(2)}", cdm_rec(m.group(1), m.group(2), title, ". ".join(v for v in [title] + vals if v), "", clean(it.get("collectionName") or m.group(1)), clean(it.get("filetype")) + " " + " ".join(vals)))
                tot = int(j.get("totalResults") or 0)
                page += 1
                if not items or (page - 1) * 100 >= min(tot, 5000):
                    break
            print(f"    {term!r}: {len(recs)} distinct so far", flush=True)
            if limit and len(recs) >= limit:
                break
    else:  # OAI-PMH: every record in Dublin Core, kept when it mentions a Greek or Roman term
        import xml.etree.ElementTree as ET
        ns = {"o": "http://www.openarchives.org/OAI/2.0/", "dc": "http://purl.org/dc/elements/1.1/"}
        pat = re.compile(r"\b(" + "|".join(re.escape(t) for t in TERMS) + r")\b", re.I)
        params, seen, t0 = {"verb": "ListRecords", "metadataPrefix": "oai_dc"}, 0, time.time()
        while params:
            if time.time() - t0 > 100 * 60:
                print("    OAI: time budget reached (100 min); the rest is read next run", flush=True)
                break
            root = ET.fromstring(get(CDM + "/oai/oai.php", params).content)
            for rec in root.iterfind(".//o:record", ns):
                seen += 1
                ident = rec.findtext("o:header/o:identifier", "", ns)  # oai:libmma.contentdm.oclc.org:p15324coll10/123
                m = re.search(r":([^:/]+)/(\d+)$", ident)
                md = rec.find(".//o:metadata", ns)
                if not m or md is None:
                    continue
                val = lambda k: "; ".join(clean(e.text) for e in md.iter("{%s}%s" % (ns["dc"], k)) if e.text)
                title = val("title")
                text = ". ".join(x for x in (title, val("description"), val("subject"), val("coverage"), val("creator"), val("relation"), val("source")) if x)
                if pat.search(text):
                    recs.setdefault(f"{m.group(1)}/{m.group(2)}", cdm_rec(m.group(1), m.group(2), title, text[:3000], val("date"), rec.findtext("o:header/o:setSpec", "", ns), val("type") + " " + val("format")))
            tok = root.findtext(".//o:resumptionToken", "", ns)
            params = {"verb": "ListRecords", "resumptionToken": tok} if tok else None
            if seen % 5000 < 200:
                print(f"    OAI: {seen} records read, {len(recs)} kept, {time.time() - t0:.0f} s", flush=True)
            if limit and len(recs) >= limit:
                break
    print(f"  CONTENTdm: {len(recs)} records", flush=True)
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
            recs[i]["kind"] = clean(it.get("mediatype"))
            if it.get("mediatype") == "image":
                recs[i]["image"] = f"https://archive.org/services/img/{i}"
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


# ---------------------------------------------------------------- full text (OCR)
OCR = OUT / "ocr"


def ocr_path(rec: dict) -> Path:
    return OCR / rec["source"] / (re.sub(r"[^\w.-]+", "_", rec["id"])[:150] + ".txt.gz")


def save_ocr(rec: dict, text: str) -> None:
    import gzip
    p = ocr_path(rec)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(gzip.compress(text.encode("utf-8"), mtime=0))
    rec["ocr"] = True


def ia_ocr(recs: list[dict], cap: int = 4000, budget_s: float = 2.5 * 3600) -> None:
    """The OCR text (<identifier>_djvu.txt) of Internet Archive text items: digitized catalogues, Bulletins, sale
    catalogues. Cached between runs; capped in number, size (6 MB) and time."""
    from concurrent.futures import ThreadPoolExecutor
    texts = [r for r in recs if r.get("kind") == "texts"][:cap]
    for r in texts:
        if ocr_path(r).exists():
            r["ocr"] = True
    todo = [r for r in texts if not r.get("ocr")]
    print(f"  Internet Archive full text: {len(texts)} text items, {len(texts) - len(todo)} cached, {len(todo)} to fetch", flush=True)
    t0 = time.time()

    def one(r):
        if time.time() - t0 > budget_s:
            return None
        try:
            files = S.get(f"https://archive.org/metadata/{r['id']}/files", timeout=60).json().get("result", [])
            name = next((f["name"] for f in files if f.get("name", "").endswith("_djvu.txt")), None)
            if not name:
                return False
            with S.get(f"https://archive.org/download/{urllib.parse.quote(r['id'])}/{urllib.parse.quote(name)}", timeout=120, stream=True) as resp:
                resp.raise_for_status()
                buf = b""
                for chunk in resp.iter_content(1 << 16):
                    buf += chunk
                    if len(buf) > 6_000_000:
                        break
            save_ocr(r, buf.decode("utf-8", "replace"))
            return True
        except Exception:
            return False

    got = 0
    with ThreadPoolExecutor(4) as pool:
        for k, ok in enumerate(pool.map(one, todo), 1):
            got += bool(ok)
            if k % 200 == 0 or k == len(todo):
                print(f"    {k}/{len(todo)} tried, {got} with full text, {time.time() - t0:.0f} s", flush=True)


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
            if name == "ia":
                ia_ocr(recs)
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
