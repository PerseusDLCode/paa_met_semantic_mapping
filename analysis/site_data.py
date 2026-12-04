"""Data for the website's front page (index.html): metadata mapping and semantic mapping of department 13.

Part 1, metadata mapping: converts every CSV row to the shape of an API record (only fields the CSV has; no images,
structured measurements or geography are invented), validates it with met_harvester.models.MetObject and stages it
with met_harvester.staging, the same code the diagnostics use, then reports what reaches the staging graph.

Part 2, semantic mapping: reads the fields whose natural-language content describes the object (title, object name,
medium, culture, period, date, subject tags). Titles are parsed into roles (material, fragment, object type, subtype,
gloss, depicted subject, motif, form) and checked against Medium and Object Name; glosses, subject co-occurrence,
culture against period, shape families, and a map of the department's own vocabulary learned from co-occurrence.

    MET_CSV=/path/to/MetObjects.csv python analysis/site_data.py   # writes analysis/out/site_data.json
    python analysis/build_site.py                                    # writes index.html
"""
import collections
import json
import math
import os
import re
import warnings

import numpy as np
import pandas as pd

from common import load, split  # also puts the repo root on sys.path
from met_harvester import aat
from met_harvester.models import MetObject
from met_harvester.staging import met_object_to_staging
from rdflib import Graph, URIRef
from rdflib.term import _is_valid_uri

warnings.filterwarnings("ignore")
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out")
os.makedirs(OUT, exist_ok=True)
g = load().reset_index(drop=True)
N = len(g)
S = {"n": N, "snapshot": os.environ.get("MET_SNAPSHOT", "Met Open Access CSV")}
s = lambda v: "" if pd.isna(v) else str(v)


# ====================================================================== part 1: metadata mapping
def first(v):
    parts = split(v)
    return parts[0].strip() if parts else ""


def iso(v):  # CSV dates look like 10/24/2025 4:51:05 AM; the API sends ISO
    try:
        return pd.to_datetime(v).strftime("%Y-%m-%dT%H:%M:%S")
    except Exception:
        return ""


def as_int(v):
    v = s(v).strip()
    return int(v) if re.fullmatch(r"-?\d+", v) else None


def api_record(r):
    names, cids, ulans, roles = split(r["Artist Display Name"]), split(r["Constituent ID"]), split(r["Artist ULAN URL"]), split(r["Artist Role"])
    wds, genders = split(r["Artist Wikidata URL"]), split(r["Artist Gender"])
    at = lambda lst, i: lst[i].strip() if i < len(lst) else ""
    cons = [{"constituentID": int(c), "role": at(roles, i), "name": at(names, i), "constituentULAN_URL": at(ulans, i),
             "constituentWikidata_URL": at(wds, i), "gender": at(genders, i)} for i, c in enumerate(cids) if c.strip().isdigit()]
    tags = [{"term": t, "AAT_URL": a, "Wikidata_URL": w} for t, a, w in
            zip(split(r["Tags"]), split(r["Tags AAT URL"]) + [""] * 50, split(r["Tags Wikidata URL"]) + [""] * 50)]
    return {
        "objectID": int(r["Object ID"]), "isHighlight": s(r["Is Highlight"]) == "True", "isPublicDomain": s(r["Is Public Domain"]) == "True",
        "isTimelineWork": s(r["Is Timeline Work"]) == "True", "accessionNumber": s(r["Object Number"]), "accessionYear": as_int(r["AccessionYear"]),
        "primaryImage": "", "primaryImageSmall": "", "additionalImages": [], "constituents": cons or None, "department": s(r["Department"]),
        "objectName": s(r["Object Name"]), "title": s(r["Title"]), "culture": s(r["Culture"]), "period": s(r["Period"]), "dynasty": s(r["Dynasty"]),
        "reign": s(r["Reign"]), "portfolio": s(r["Portfolio"]), "artistRole": first(r["Artist Role"]), "artistPrefix": first(r["Artist Prefix"]),
        "artistDisplayName": first(r["Artist Display Name"]), "artistDisplayBio": first(r["Artist Display Bio"]), "artistSuffix": first(r["Artist Suffix"]),
        "artistAlphaSort": first(r["Artist Alpha Sort"]), "artistNationality": first(r["Artist Nationality"]), "artistBeginDate": first(r["Artist Begin Date"]),
        "artistEndDate": first(r["Artist End Date"]), "artistGender": first(r["Artist Gender"]), "artistWikidata_URL": first(r["Artist Wikidata URL"]),
        "artistULAN_URL": first(r["Artist ULAN URL"]), "objectDate": s(r["Object Date"]), "objectBeginDate": as_int(r["Object Begin Date"]),
        "objectEndDate": as_int(r["Object End Date"]), "medium": s(r["Medium"]), "dimensions": s(r["Dimensions"]), "measurements": None,
        "creditLine": s(r["Credit Line"]), "geographyType": s(r["Geography Type"]), "city": s(r["City"]), "state": s(r["State"]), "county": s(r["County"]),
        "country": s(r["Country"]), "region": s(r["Region"]), "subregion": s(r["Subregion"]), "locale": s(r["Locale"]), "locus": s(r["Locus"]),
        "excavation": s(r["Excavation"]), "river": s(r["River"]), "classification": s(r["Classification"]), "rightsAndReproduction": s(r["Rights and Reproduction"]),
        "linkResource": s(r["Link Resource"]), "metadataDate": iso(r["Metadata Date"]), "repository": s(r["Repository"]),
        "objectURL": s(r["Link Resource"]), "tags": tags or None, "objectWikidata_URL": s(r["Object Wikidata URL"]), "GalleryNumber": s(r["Gallery Number"]),
    }


STG_NS = "https://aa.perseus.org/staging#"
prop_objs = collections.Counter()
triples, failures, invalid_examples = [], 0, collections.Counter()
aat_hit = collections.Counter()
person_nodes, subject_vocab = set(), collections.Counter()
validation_fail = 0
records = []
for _, row in g.iterrows():
    raw = api_record(row)
    records.append(raw)
    try:
        obj = MetObject.model_validate(raw)
    except Exception:
        validation_fail += 1
        continue
    gr = Graph()
    subj = met_object_to_staging(gr, obj)
    triples.append(len(gr))
    props = {str(p).split("#")[-1] for p in gr.predicates(subj, None)}
    prop_objs.update(props)
    for p in ("cultureAAT", "aatType", "materialAAT"):
        if p in props:
            aat_hit[p] += 1
    for o in gr.objects(subj, URIRef(STG_NS + "hasPerson")):
        person_nodes.add(str(o))
    for o in gr.objects(subj, URIRef(STG_NS + "subjectAAT")):
        m = re.match(r"https?://vocab\.getty\.edu/page/([a-z]+)/", str(o))
        subject_vocab[m.group(1).upper() if m else "other"] += 1
    bad = [str(t) for tr in gr for t in tr if isinstance(t, URIRef) and not _is_valid_uri(str(t))]
    if bad:
        failures += 1
        invalid_examples[bad[0]] += 1

tr = np.array(triples)
S["mapping"] = {
    "validated": N - validation_fail, "validation_fail": validation_fail, "serialise_fail": failures,
    "serialise_fail_values": [{"v": v, "n": n} for v, n in invalid_examples.most_common(5)],
    "triples_total": int(tr.sum()), "triples_median": int(np.median(tr)), "triples_p10": int(np.percentile(tr, 10)), "triples_p90": int(np.percentile(tr, 90)),
    "persons": len(person_nodes), "aat": {k: aat_hit[k] for k in ("cultureAAT", "aatType", "materialAAT")},
    "subject_vocab": dict(subject_vocab),
    "hist": [{"lo": int(lo), "n": int(((tr >= lo) & (tr < lo + 5)).sum())} for lo in range(0, int(tr.max()) + 5, 5)],
}
# field -> staging property, with how often each is filled and how often it reaches the graph
FIELD_PROPS = [
    ("title", "title"), ("objectName", "typeLabel"), ("classification", "classification"), ("medium", "material"), ("culture", "culture"),
    ("period", "periodLabel"), ("dynasty", "dynasty"), ("reign", "reign"), ("objectDate", "dated"), ("objectBeginDate", "datebegin"),
    ("objectEndDate", "dateend"), ("dimensions", "dimensions"), ("measurements", "hasMeasurement"), ("accessionNumber", "objectnumber"),
    ("accessionYear", "accessionyear"), ("creditLine", "creditline"), ("department", "department"), ("GalleryNumber", "galleryNumber"),
    ("rightsAndReproduction", "rightsStatement"), ("objectURL", "catalogPage"), ("objectWikidata_URL", "wikidataId"),
    ("primaryImage", "hasImage"), ("constituents", "hasPerson"), ("tags", "subject"), ("geographyType", "geographyType"),
    ("country", "country"), ("excavation", "excavation"), ("metadataDate", "metadataDate"),
]
present = lambda v: v not in (None, "", [], {})
S["field_props"] = [{"field": f, "prop": p, "filled": sum(present(r.get(f)) for r in records), "staged": prop_objs[p]} for f, p in FIELD_PROPS]
S["aat_lookup"] = {}
for f, cat in (("culture", aat.CULTURES), ("objectName", aat.OBJECT_TYPES), ("medium", aat.MATERIALS)):
    terms = collections.Counter((r[f].split(",")[0].strip() if f == "culture" else r[f]) for r in records if r[f])
    S["aat_lookup"][f] = {"distinct": len(terms), "objects": sum(terms.values())}

# ====================================================================== part 2: semantic mapping
NL_FIELDS = [("Title", "What the object is called, in words: material, type, what it shows"), ("Object Name", "The object type, often with fragment or part"),
             ("Medium", "Material, sometimes with source, colour or technique"), ("Culture", "Culture, often with region or fabric after a comma"),
             ("Period", "Named period, sometimes a range of two"), ("Object Date", "Date as worded: ca., early, or later"),
             ("Tags", "Subject terms: what is depicted")]
inv = []
for f, role in NL_FIELDS:
    v = g[f].fillna("").astype(str).str.strip()
    vals = [t for x in v for t in (x.split("|") if f == "Tags" else [x]) if t.strip()]
    words = [w for x in vals for w in re.findall(r"[A-Za-z][A-Za-z\-']+", x)]
    vc = collections.Counter(vals)
    inv.append({"field": f, "role": role, "filled": int((v != "").sum()), "distinct": len(vc), "vocab": len({w.lower() for w in words}),
                "words": round(len(words) / max(1, len(vals)), 1), "top": [{"v": a[:60], "n": b} for a, b in vc.most_common(3)]})
S["nl_fields"] = inv
title = g["Title"].fillna("").str.strip()
oname = g["Object Name"].fillna("").str.strip()
medium = g["Medium"].fillna("").str.split(r"[\r\n]").str[0].str.strip()
STOP = set("a an the of and or with in on for from to by at as its his her their two three four one this that".split())
MATERIALS = {w for m in medium for w in [m.split(",")[0].split(";")[0].strip().lower()] if w and len(w.split()) <= 2}
MATERIALS |= {"terracotta", "glass", "bronze", "gold", "silver", "marble", "limestone", "ivory", "bone", "lead", "iron", "faience", "steatite",
              "carnelian", "amethyst", "agate", "chalcedony", "jasper", "garnet", "rock crystal", "sardonyx", "onyx", "alabaster", "amber"}
PARTS = r"(rim|handle|foot|base|body|neck|lip|shoulder|wall|stem|spout|lid)"
REPRESENTATIONAL = r"(statuette|statue|head|figure|figurine|relief|portrait|bust|plaque|torso|mask|protome|group|stele|stamp|seal|intaglio|gem|ring stone|scarab|scaraboid|cameo|tetradrachm|stater|drachm|denarius|aureus|as|coin|medallion|sestertius|obol|didrachm|antoninianus)"


def parse_title(t):
    """Split a title into roles. Returns a dict of the roles found."""
    out = {}
    br = re.findall(r"\(([^)]*)\)", t)
    if br:
        out["gloss"] = br[0].strip()
    rest = re.sub(r"\s*\([^)]*\)", "", t).strip()
    low = rest.lower()
    for mat in sorted(MATERIALS, key=len, reverse=True):
        if low.startswith(mat + " ") or low == mat:
            out["material"] = mat; rest = rest[len(mat):].strip(); low = rest.lower(); break
    m = re.match(rf"^(?:(?:{PARTS})\s+)?fragments?\b(?:\s+of\s+(?:an?\s+|the\s+)?)?", low)
    if m and "fragment" in m.group(0):
        out["fragment"] = (m.group(1) or "fragment"); rest = rest[m.end():].strip(); low = rest.lower()
    elif re.search(r"\bfragments?\b", low):
        out["fragment"] = "fragment"
    m = re.search(r":\s*([^:]+)$", rest)
    if m:
        out["subtype"] = m.group(1).strip(); rest = rest[:m.start()].strip(); low = rest.lower()
    m = re.search(r"\s+in the form of\s+(?:an?\s+|the\s+)?(.+)$", rest, re.I)
    if m:
        out["form"] = m.group(1).strip(); rest = rest[:m.start()].strip()
    m = re.search(r"\s+with\s+(.+)$", rest, re.I)
    if m:
        out["motif"] = m.group(1).strip(); rest = rest[:m.start()].strip()
    m = re.search(r"^(.*?)\s+of\s+(?:an?\s+|the\s+)?(.+)$", rest, re.I)
    if m and re.search(rf"\b{REPRESENTATIONAL}$", m.group(1).strip().lower()):
        out["depicts"] = m.group(2).strip(); rest = m.group(1).strip()
    rest = re.sub(r"\bfragments?\b", "", rest, flags=re.I).strip(" ,")
    if rest:
        out["type"] = rest.lower()
    return out


parsed = [parse_title(t) for t in title]
ROLES = ["material", "type", "fragment", "subtype", "gloss", "depicts", "motif", "form"]
S["title_roles"] = {"n": N, "roles": [{"role": r, "n": sum(1 for p in parsed if r in p)} for r in ROLES],
                    "top": {r: [{"v": v, "n": n} for v, n in collections.Counter(p[r] for p in parsed if r in p).most_common(14)] for r in ("type", "depicts", "motif", "form", "subtype", "fragment")}}
patterns = collections.Counter("+".join(r for r in ["material", "fragment", "type", "subtype", "depicts", "motif", "form", "gloss"] if r in p) or "(empty)" for p in parsed)
S["title_patterns"] = [{"p": p, "n": n} for p, n in patterns.most_common(12)]
def clean_example(t, p):
    if len(t) > 64 or t.count("(") > 1:
        return False
    low = t.lower()
    return all(low.count(str(v).lower()) == 1 for k, v in p.items() if k != "fragment")
title_freq = collections.Counter(title)
examples = []
for want in (["material", "fragment", "type", "gloss"], ["material", "type", "depicts"], ["material", "type", "motif"], ["type", "form"], ["material", "fragment", "type", "subtype", "gloss"]):
    cands = [(title_freq[t], t, p) for t, p in zip(title, parsed) if sorted(p) == sorted(want) and clean_example(t, p)
             and (want != ["material", "fragment", "type", "gloss"] or p.get("fragment") != "fragment")]
    if cands:
        n, t, p = max(cands, key=lambda c: c[0])
        examples.append({"title": t, "roles": p, "n": n})
S["title_examples"] = examples

# material named in the title against the Medium field
agree = collections.Counter(); disagree = collections.Counter()
for p, m in zip(parsed, medium):
    if "material" not in p or not m:
        continue
    ml = m.lower()
    words = set(re.findall(r"[a-z]+", ml))
    if p["material"] in ml or set(p["material"].split()) <= words or (p["material"] == "terracotta" and "clay" in words):
        agree[p["material"]] += 1
    else:
        disagree[(p["material"], m[:40])] += 1
S["material_check"] = {"titles_with_material": sum("material" in p for p in parsed), "agree": sum(agree.values()), "disagree": sum(disagree.values()),
                       "examples": [{"title_material": a, "medium": b, "n": n} for (a, b), n in disagree.most_common(10)]}

# object type named in the title against Object Name
IRREG = {"kylikes": "kylix", "pyxides": "pyxis", "lekythoi": "lekythos", "aryballoi": "aryballos", "alabastra": "alabastron", "skyphoi": "skyphos", "amphorae": "amphora", "hydriai": "hydria", "pinakes": "pinax"}


def singular(w):
    return IRREG.get(w, w[:-1] if w.endswith("s") and not w.endswith(("ss", "os", "is", "us")) else w)


def shape_words(x):
    return {singular(w) for w in re.findall(r"[a-z][a-z\-]+", x.lower())} - STOP - {"fragment", "terracotta"}
ta = td = 0; tdis = collections.Counter()
for p, on in zip(parsed, oname):
    if "type" not in p or not on:
        continue
    if shape_words(p["type"]) & shape_words(on):
        ta += 1
    else:
        td += 1; tdis[(p["type"][:30], on[:30])] += 1
S["type_check"] = {"agree": ta, "disagree": td, "examples": [{"title_type": a, "object_name": b, "n": n} for (a, b), n in tdis.most_common(10)]}

# glosses: one shape, several English renderings
gl = collections.defaultdict(collections.Counter)
for p in parsed:
    if "gloss" in p and "type" in p:
        head = p["type"].split()[-1]
        gl[head][p["gloss"].lower()] += 1
gloss_rows = sorted(((h, c) for h, c in gl.items() if sum(c.values()) >= 20), key=lambda hc: -sum(hc[1].values()))
S["glosses"] = [{"shape": h, "n": sum(c.values()), "variants": [{"g": gg, "n": n} for gg, n in c.most_common(6)], "distinct": len(c)} for h, c in gloss_rows[:16]]

# shape families: object names grouped by their head noun
fam = collections.defaultdict(collections.Counter)
for on in oname:
    base = re.sub(r"\bfragments?\b|\?", "", on.lower()).split(",")[0].split("(")[0].strip()
    if not base:
        continue
    base = re.split(r"\s+(?:of|with|in the form of|for)\s+", base)[0].strip()
    base = " ".join(singular(w) for w in base.split())
    head = re.split(r"[\s\-]", base)[-1]
    fam[head][base] += 1
fams = sorted(fam.items(), key=lambda kv: -sum(kv[1].values()))[:14]
S["families"] = [{"head": h, "n": sum(c.values()), "aat": h in aat.OBJECT_TYPES, "members": [{"m": m, "n": n, "aat": m in aat.OBJECT_TYPES} for m, n in c.most_common(8)]} for h, c in fams]

# culture against period
cl = g["Culture"].fillna("").str.split(",").map(lambda l: ", ".join(x.strip() for x in l[:2]) if l and l[0] else "")
pr = g["Period"].fillna("").str.strip().str.replace(r"\s*/\s*", "/", regex=True)
top_c = [c for c in cl.value_counts().index if c][:12]
top_p = [p for p in pr.value_counts().index if p][:10]
P_ORDER = {p: g.loc[pr == p, "Object Begin Date"].astype(float).median() for p in top_p}
top_p.sort(key=lambda p: P_ORDER[p])
mat = pd.crosstab(cl, pr)
cells = {c: [int(mat.loc[c, p]) if c in mat.index and p in mat.columns else 0 for p in top_p] for c in top_c}
keep = [c for c in top_c if sum(cells[c]) >= 20]
S["culture_period"] = {"cultures": keep, "periods": top_p, "cells": [cells[c] for c in keep], "row_totals": [int((cl == c).sum()) for c in keep]}

# subject tags: which subjects appear together (PMI over objects), laid out as a network
tagl = g["Tags"].fillna("").map(lambda x: [t.strip() for t in x.split("|") if t.strip()])
tc = collections.Counter(t for l in tagl for t in l)
top_tags = [t for t, n in tc.most_common(60)]
idx = {t: i for i, t in enumerate(top_tags)}
co = np.zeros((len(top_tags), len(top_tags)))
tagged = tagl[tagl.str.len() > 0]
for l in tagged:
    ids = sorted({idx[t] for t in l if t in idx})
    for a in range(len(ids)):
        for b in range(a + 1, len(ids)):
            co[ids[a], ids[b]] += 1; co[ids[b], ids[a]] += 1
T = len(tagged)
edges = []
for a in range(len(top_tags)):
    for b in range(a + 1, len(top_tags)):
        if co[a, b] >= 5:
            pmi = math.log((co[a, b] * T) / (tc[top_tags[a]] * tc[top_tags[b]]))
            if pmi > 0.2:
                edges.append((a, b, int(co[a, b]), round(pmi, 2)))
import networkx as nx  # noqa: E402
G = nx.Graph(); G.add_nodes_from(range(len(top_tags)))
for a, b, n, pmi in edges:
    G.add_edge(a, b, weight=pmi)
linked = [n for n in G.nodes if G.degree(n)]
H = G.subgraph(linked)
pos = nx.kamada_kawai_layout(H, weight=None) if len(H) > 2 else {n: (0.0, 0.0) for n in H}
comm = nx.community.louvain_communities(G.subgraph([n for n in G.nodes if G.degree(n)]), seed=4, weight="weight") if edges else [set(range(len(top_tags)))]
cid = collections.defaultdict(int, {n: i for i, c in enumerate(sorted(comm, key=len, reverse=True)) for n in c})
vocab_of = {}
for terms, urls in zip(g["Tags"].fillna(""), g["Tags AAT URL"].fillna("")):
    for t, u in zip(terms.split("|"), urls.split("|")):
        m = re.match(r"https?://vocab\.getty\.edu/page/([a-z]+)/", u.strip())
        if t.strip() and m and t.strip() not in vocab_of:
            vocab_of[t.strip()] = m.group(1).upper()
keep_ids = sorted(linked)
remap = {o: i for i, o in enumerate(keep_ids)}
S["tag_network"] = {"tagged": int(T), "top": len(top_tags),
                    "nodes": [{"t": top_tags[o], "n": tc[top_tags[o]], "x": round(float(pos[o][0]), 4), "y": round(float(pos[o][1]), 4), "c": cid[o], "v": vocab_of.get(top_tags[o], "")} for o in keep_ids],
                    "edges": [{"a": remap[a], "b": remap[b], "n": n, "pmi": p} for a, b, n, p in edges],
                    "alone": [{"t": top_tags[o], "n": tc[top_tags[o]]} for o in range(len(top_tags)) if o not in remap]}

# the department's own vocabulary: words placed by the company they keep (PPMI + SVD + t-SNE)
docs = []
for t, on, me, tg in zip(title, oname, medium, tagl):
    words = re.findall(r"[a-z][a-z\-']+", (re.sub(r"\(.*?\)", " ", t) + " " + on + " " + me + " " + " ".join(tg)).lower())
    docs.append([w for w in words if w not in STOP and len(w) > 2])
wc = collections.Counter(w for d in docs for w in set(d))
vocab = [w for w, n in wc.most_common() if n >= 12][:600]
vi = {w: i for i, w in enumerate(vocab)}
V = len(vocab)
C = np.zeros((V, V))
for d in docs:
    ids = sorted({vi[w] for w in d if w in vi})
    for a in ids:
        C[a, ids] += 1
np.fill_diagonal(C, 0)
tot = C.sum(); rs = C.sum(1, keepdims=True); cs = C.sum(0, keepdims=True)
with np.errstate(divide="ignore", invalid="ignore"):
    pmi = np.log((C * tot) / (rs * cs ** 0.75 * (tot ** 0.25)))
ppmi = np.nan_to_num(np.maximum(pmi, 0))
U, sv, _ = np.linalg.svd(ppmi, full_matrices=False)
E = U[:, :60] * np.sqrt(sv[:60])
E = E / (np.linalg.norm(E, axis=1, keepdims=True) + 1e-9)
from sklearn.cluster import KMeans  # noqa: E402
from sklearn.manifold import TSNE  # noqa: E402
xy = TSNE(n_components=2, perplexity=25, metric="cosine", init="pca", random_state=4).fit_transform(E)
xy = (xy - xy.min(0)) / (xy.max(0) - xy.min(0))
km = KMeans(n_clusters=12, n_init=10, random_state=4).fit(E)
sims = E @ E.T
words_out = []
for i, w in enumerate(vocab):
    nb = [vocab[j] for j in np.argsort(-sims[i])[1:9]]
    words_out.append({"w": w, "n": int(wc[w]), "x": round(float(xy[i, 0]), 4), "y": round(float(xy[i, 1]), 4), "c": int(km.labels_[i]), "nb": nb})
clusters = []
for c in range(12):
    mem = sorted([wo for wo in words_out if wo["c"] == c], key=lambda wo: -wo["n"])
    clusters.append({"c": c, "label": " · ".join(m["w"] for m in mem[:3]), "n": len(mem)})
S["word_map"] = {"words": words_out, "clusters": clusters, "objects": N}

json.dump(S, open(os.path.join(OUT, "site_data.json"), "w"), ensure_ascii=False, separators=(",", ":"))
print(json.dumps({k: S[k] for k in ["mapping", "material_check", "type_check"]}, ensure_ascii=False)[:2500])
print("patterns", S["title_patterns"][:6]); print("roles", S["title_roles"]["roles"])
print("clusters", [c["label"] for c in clusters]); print("tag edges", len(edges))
