"""Semantic analysis of Met department 13 (Greek and Roman Art) from the Open Access CSV.
Writes out/summary.json (aggregates) and out/objects.json (one row per object)."""
import collections, json, re, os
import numpy as np
import pandas as pd
from common import load, attributions, split, norm  # also puts the repo root on sys.path
from met_harvester import aat  # verbatim copy of paa_graph_kb/vocabularies/aat_mappings.py

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out")
os.makedirs(OUT, exist_ok=True)
g = load().reset_index(drop=True)
N = len(g)
S = {"n": N, "snapshot": os.environ.get("MET_SNAPSHOT", "Met Open Access CSV")}
pct = lambda x: round(100 * x / N, 1)

# ---------------------------------------------------------------- fill rates
fields = ["Title", "Object Name", "Medium", "Classification", "Culture", "Period", "Object Date",
          "Dimensions", "Artist Display Name", "Artist ULAN URL", "Tags", "Object Wikidata URL",
          "Gallery Number", "Geography Type", "Country", "Locale", "Excavation"]
S["fill"] = [{"f": f, "n": int(g[f].notna().sum())} for f in fields]

# ---------------------------------------------------------------- the project's AAT lookup, replayed
def lookup(term, d):
    t = term.lower().strip()
    if t in d:
        return "exact", t
    for k in d:
        if t in k or k in t:
            return "substring", k
    return "none", None

def head_phrase(name):
    n = name.lower()
    n = re.split(r"\s+(of|in the form of|with|from|for|on)\s+|[,;:(]", n)[0]
    return n

def verdict(term, d):
    """exact | ok | fragment | part-or-other | wrong-inside-word | wrong-reversed | none"""
    how, k = lookup(term, d)
    if how == "none":
        return "none", None
    if how == "exact":
        return "exact", k
    t = term.lower()
    if t.strip() in k:  # term inside key: "urn" in "furniture"
        return "wrong-reversed", k
    if not re.search(rf"(?<![a-z]){re.escape(k)}(?![a-z])", t):
        return "wrong-inside-word", k  # "tin" in "serpentine", "statue" in "statuette"
    hp = head_phrase(term)
    better = [o for o in d if o != k and re.search(rf"(?<![a-z-]){re.escape(o)}(?![a-z])", hp)]
    if better:
        return "less-specific-key-won", k  # "Kylix fragment, eye-cup" -> cup, because cup precedes kylix
    if not re.search(rf"(?<![a-z]){re.escape(k)}(?![a-z])", hp):
        # the type is fragment, mosaic bowl -> bowl is the real type; check "fragment, X"
        if hp.strip() == "fragment" and k in t:
            return "fragment", k
        return "part-or-other", k  # "Pendant in the form of a vase", "Handle of a hydria"
    if "fragment" in t:
        return "fragment", k
    return "ok", k

nv = [verdict(x, aat.OBJECT_TYPES) if isinstance(x, str) else ("none", None) for x in g["Object Name"]]
mv = [verdict(x, aat.MATERIALS) if isinstance(x, str) else ("none", None) for x in g["Medium"]]
g["nv"], g["nk"] = [v for v, _ in nv], [k for _, k in nv]
g["mv"], g["mk"] = [v for v, _ in mv], [k for _, k in mv]

def verdict_table(col, vcol, kcol):
    rows = []
    for v, sub in g.groupby(vcol):
        ex = sub.groupby([col, kcol]).size().sort_values(ascending=False).head(8)
        rows.append({"v": v, "n": int(len(sub)),
                     "ex": [{"term": t.replace("\r", " ").replace("\n", " ")[:80], "key": k, "n": int(c)} for (t, k), c in ex.items()]})
    return rows

S["objname_aat"] = verdict_table("Object Name", "nv", "nk")
S["medium_aat"] = verdict_table("Medium", "mv", "mk")

# classification lookup as staging does it (pipes not split)
cv = [lookup(x, aat.CLASSIFICATIONS)[0] if isinstance(x, str) else "none" for x in g["Classification"]]
any_type = [(a not in ("none",)) or (b != "none") for a, b in zip(g["nv"], cv)]
S["type_any_current"] = int(sum(any_type))
S["type_correct_whole"] = int(sum(v in ("exact", "ok") for v in g["nv"]))

# ---------------------------------------------------------------- object-name structure
on = g["Object Name"].fillna("")
g["fragment"] = on.str.contains(r"fragment", case=False)
g["uncertain_name"] = on.str.contains(r"\?|\bor\b", case=False)
def base_shape(x):
    x = x.lower().strip()
    x = re.sub(r"\bfragments?\b\??", "", x)
    x = re.split(r"[,;:(]|\bwith\b", x)[0]
    x = re.sub(r"\?", "", x).strip(" -")
    return {"kylikes": "kylix"}.get(x, x)
g["shp"] = on.map(base_shape)
shapes = g[g.shp != ""].groupby("shp").size().sort_values(ascending=False)
S["shapes"] = {"distinct": int(len(shapes)),
               "top": [{"s": s, "n": int(c), "aat": s in aat.OBJECT_TYPES} for s, c in shapes.head(40).items()]}
S["shape_in_table"] = int(g.shp.isin(aat.OBJECT_TYPES.keys()).sum())
S["fragment_n"] = int(g.fragment.sum())
S["uncertain_name_n"] = int(g.uncertain_name.sum())
# compound shapes like Column-krater -> head word krater
g["shp_head"] = g.shp.str.split(r"[- ]").str[-1]
S["shape_head_in_table"] = int(g.shp_head.isin(aat.OBJECT_TYPES.keys()).sum())

# ---------------------------------------------------------------- medium structure
med = g["Medium"].fillna("")
g["med_multiline"] = med.str.contains(r"[\r\n]")
med1 = med.str.split(r"[\r\n]").str[0].str.strip()
g["med_parts"] = med1.map(lambda m: [p.strip() for p in re.split(r",|\band\b|;", m) if p.strip()] if m else [])
S["medium"] = {
    "distinct": int(med1[med1 != ""].nunique()),
    "multiline": int(g.med_multiline.sum()),
    "compound": int((g.med_parts.str.len() > 1).sum()),
    "uncertain": int(med1.str.contains(r"\?|\bor\b").sum()),
    "qualified": int(med1.str.match(r"^[A-Za-z ]+,\s*(white|pentelic|parian|island|thasian|yellow|blue|green|brown|purple|red|black|paint|painted|mold-made|glazed)\b", case=False).sum()),
}
# parts that map exactly vs not
parts = collections.Counter(p.lower() for ps in g.med_parts for p in ps)
S["medium"]["parts_top_unmapped"] = [{"p": p, "n": n} for p, n in parts.most_common(400)
                                     if p not in aat.MATERIALS][:30]

# ---------------------------------------------------------------- culture hierarchy
cu = g["Culture"].fillna("").str.strip()
g["cult_levels"] = cu.map(lambda c: [p.strip() for p in c.split(",") if p.strip()] if c else [])
lvl = g.cult_levels.str.len()
first = g.cult_levels.map(lambda l: l[0] if l else "")
S["culture"] = {
    "distinct": int(cu[cu != ""].nunique()),
    "levels": {str(k): int(v) for k, v in lvl.value_counts().sort_index().items()},
    "multi_level": int((lvl > 1).sum()),
    "uncertain": int(cu.str.contains(r"\?|\bor\b|/").sum()),
    "first_mapped": int(sum(lookup(f, aat.CULTURES)[0] != "none" for f in first if f)),
    "first_top": [{"c": c, "n": int(n), "aat": lookup(c, aat.CULTURES)[0]} for c, n in first[first != ""].value_counts().head(15).items()],
    "second_top": [{"c": c, "n": int(n)} for c, n in g.cult_levels.map(lambda l: ", ".join(l[:2]) if len(l) > 1 else None).dropna().value_counts().head(20).items()],
}

# ---------------------------------------------------------------- periods and dates
per = g["Period"].fillna("")
pn = per.str.replace(r"\s*/\s*", "/", regex=True).str.replace(r"\s+", " ", regex=True).str.strip()
S["period"] = {"raw_distinct": int(per[per != ""].nunique()), "norm_distinct": int(pn[pn != ""].str.lower().nunique()),
               "whitespace_variants": int((per != per.str.strip()).sum() + (per.str.contains(r"\s/|/\s")).sum()),
               "compound": int(pn.str.contains(r"/| or | to ").sum())}
od = g["Object Date"].fillna("")
quals = {"ca. / about": r"\bca\.|\babout\b|\bcirca\b", "early / mid / late": r"\b(early|mid|middle|late)\b",
         "half / quarter / third": r"\b(half|quarter|third)\b", "or later / or earlier": r"\bor (later|earlier)\b",
         "question mark": r"\?", "probably / possibly": r"\b(probably|possibly)\b", "range (–)": r"[–-]"}
S["date_quals"] = [{"q": q, "n": int(od.str.contains(rx, case=False).sum())} for q, rx in quals.items()]
b = pd.to_numeric(g["Object Begin Date"], errors="coerce"); e = pd.to_numeric(g["Object End Date"], errors="coerce")
g["b"], g["e"] = b, e
S["date_checks"] = {"begin_after_end": int((b > e).sum()), "zero_zero": int(((b == 0) & (e == 0)).sum()),
                    "no_text_date": int((od == "").sum()), "span_over_500": int(((e - b) > 500).sum())}
# period vs numeric dates: flag objects outside the period's central 90% range
g["pn"] = pn.str.lower()
rows, flags = [], np.zeros(N, bool)
for p, sub in g[(g.pn != "") & b.notna()].groupby("pn"):
    if len(sub) < 40:
        continue
    lo, hi = sub.b.quantile(0.05), sub.e.quantile(0.95)
    out = (sub.e < lo - 50) | (sub.b > hi + 50)
    flags[sub.index[out]] = True
    rows.append({"p": sub.Period.iloc[0].strip(), "n": int(len(sub)), "lo": int(lo), "hi": int(hi),
                 "med_b": int(sub.b.median()), "med_e": int(sub.e.median()), "out": int(out.sum())})
g["period_outlier"] = flags
S["period_ranges"] = sorted(rows, key=lambda r: r["med_b"])
S["period_outliers"] = int(flags.sum())

# ---------------------------------------------------------------- attribution
a = attributions(g)
S["attr_n_objects"] = int(g["Artist Display Name"].notna().sum())
S["attr_n"] = int(len(a))
S["attr_levels"] = [{"l": l, "n": int(n)} for l, n in a.level.value_counts().items()]
S["attr_prefix_distinct_raw"] = int(a.prefix.nunique())
S["attr_prefix_distinct_norm"] = int(a.prefix.map(norm).nunique())
u = a[a.ulan_id.notna()]
strict = {"attributed", "by (no qualifier)", "signed / inscribed"}
t = u.groupby("ulan_id").agg(name=("name", lambda s: s.value_counts().index[0]), objs=("oid", "nunique"),
                             levels=("level", lambda s: sorted(set(s))),
                             loose=("level", lambda s: int((~s.isin(strict)).sum())),
                             names=("name", lambda s: sorted(set(s))))
merged = t[t.levels.str.len() > 1]
S["ulan"] = {"distinct": int(len(t)), "with_mixed_levels": int(len(merged)),
             "objects_under_mixed": int(u[u.ulan_id.isin(merged.index)].oid.nunique()),
             "loose_attrs": int((~u.level.isin(strict)).sum()),
             "with_name_variants": int((t.names.str.len() > 1).sum())}
S["ulan_top"] = [{"ulan": i, "name": r["name"], "objs": int(r.objs), "loose": r.loose, "levels": r.levels, "names": r.names[:6]}
                 for i, r in t.sort_values(["loose", "objs"], ascending=False).head(25).iterrows()]
# constituent IDs shared between different ULANs
c = a[a.cid != ""]
cu_ = c.groupby("cid").agg(ulans=("ulan_id", "nunique"), names=("name", lambda s: s.value_counts().head(5).index.tolist()), n=("oid", "size"))
coll = cu_[cu_.ulans > 1].sort_values("n", ascending=False)
S["cid"] = {"distinct_cid": int(c.cid.nunique()), "distinct_ulan": int(a.ulan_id.nunique()),
            "cids_multi_ulan": int(len(coll)), "attrs_under": int(c[c.cid.isin(coll.index)].shape[0]),
            "top": [{"cid": i, "ulans": int(r.ulans), "n": int(r.n), "names": r.names} for i, r in coll.head(8).iterrows()]}
first_attr = a.drop_duplicates("oid").set_index("oid")

# ---------------------------------------------------------------- subjects: tags, link forms, titles
tags = g["Tags"].fillna("")
g["tag_list"] = tags.map(lambda x: [t.strip() for t in x.split("|") if t.strip()])
urls = [x for v in g["Tags AAT URL"].dropna() for x in v.split("|") if x]
def form(u):
    m = re.match(r"https?://([^/]+)/(page/)?([a-z]+)/", u)
    return f"{m.group(1)}/{m.group(2) or ''}{m.group(3)}/" if m else u[:40]
S["tag_url_forms"] = [{"form": f, "n": n} for f, n in collections.Counter(map(form, urls)).most_common()]
wd = [x for v in g["Tags Wikidata URL"].dropna() for x in v.split("|") if x]
S["wd_url_forms"] = [{"form": f, "n": n} for f, n in collections.Counter(re.sub(r"Q\d+", "Q…", x) for x in wd).most_common(5)]
vocab = collections.Counter(t for l in g.tag_list for t in l)
S["tags"] = {"objects": int((g.tag_list.str.len() > 0).sum()), "distinct": int(len(vocab)),
             "top": [{"t": t, "n": n} for t, n in vocab.most_common(30)]}
IRR = {"men": "man", "women": "woman", "children": "child", "heads": "head", "horses": "horse"}
def forms(term):
    t = term.lower()
    f = {t, IRR.get(t, t)}
    if t.endswith("ies"): f.add(t[:-3] + "y")
    elif t.endswith("es") and len(t) > 4: f.update({t[:-2], t[:-1]})
    elif t.endswith("s"): f.add(t[:-1])
    return f
rx = {term: re.compile(r"(?<![\w-])(" + "|".join(sorted(map(re.escape, forms(term)), key=len, reverse=True)) + r")(?![\w-])", re.I)
      for term, n in vocab.items() if n >= 3}
def from_title(title, objname):
    """Subjects named in the title, skipping words that name the object itself."""
    title = re.sub(r"\(.*?\)", "", title or "")
    own = set(re.findall(r"[a-z]+", head_phrase(objname or "")))
    out = []
    for t, r in rx.items():
        m = r.search(title)
        if m and not (forms(t) & own) and m.group(1).lower() not in own:
            out.append(t)
    return out
g["title_subj"] = [from_title(t, n) for t, n in zip(g["Title"].fillna(""), g["Object Name"].fillna(""))]
tagged = g[g.tag_list.str.len() > 0]
tp = sum(len(set(s) & set(t)) for s, t in zip(tagged.title_subj, tagged.tag_list))
found = sum(len(s) for s in tagged.title_subj)
have = sum(len(t) for t in tagged.tag_list)
untagged = g[g.tag_list.str.len() == 0]
S["title_subjects"] = {"vocab_used": len(rx), "precision": round(100 * tp / max(found, 1), 1), "recall": round(100 * tp / max(have, 1), 1),
                       "untagged": int(len(untagged)), "untagged_gain": int((untagged.title_subj.str.len() > 0).sum()),
                       "gain_terms": [{"t": t, "n": n} for t, n in collections.Counter(x for l in untagged.title_subj for x in l).most_common(25)]}

# ---------------------------------------------------------------- field profile by classification
top_cls = g["Classification"].value_counts().head(9).index
prof_fields = ["Culture", "Period", "Object Date", "Dimensions", "Artist Display Name", "Tags", "Object Wikidata URL", "Gallery Number"]
S["profile"] = {"fields": prof_fields, "rows": [
    {"c": c, "n": int((g.Classification == c).sum()),
     "v": [round(100 * g.loc[g.Classification == c, f].notna().mean()) for f in prof_fields]} for c in top_cls]}
S["cls_multi"] = int(g["Classification"].fillna("").str.contains(r"\|").sum())

# ---------------------------------------------------------------- per-object rows for the browser
def s(v):
    return "" if pd.isna(v) else str(v).replace("\r", " ").replace("\n", " ").strip()
objs = []
for i, r in g.iterrows():
    oid = r["Object ID"]
    at = first_attr.loc[oid] if oid in first_attr.index else None
    objs.append([
        int(oid), s(r["Object Number"]), s(r["Title"])[:140], s(r["Object Name"])[:80], s(r["Classification"]),
        s(r["Culture"]), s(r["Period"]), s(r["Object Date"]), None if pd.isna(r.b) else int(r.b), None if pd.isna(r.e) else int(r.e),
        s(r["Medium"])[:80], r.nv, s(r.nk), r.mv, s(r.mk), r.shp, int(bool(r.fragment)),
        r.cult_levels, r.tag_list, r.title_subj,
        "" if at is None else s(at.prefix), "" if at is None else s(at["name"]), "" if at is None else (at.ulan_id or ""), "" if at is None else at.level,
        int(bool(r.period_outlier)), int(bool(r.med_multiline)),
    ])
S["obj_cols"] = ["id", "acc", "title", "name", "cls", "culture", "period", "date", "b", "e", "medium", "nv", "nk", "mv", "mk",
                 "shape", "frag", "cultLevels", "tags", "titleSubj", "prefix", "artist", "ulan", "level", "perOut", "medML"]
titles = collections.Counter(g["Title"].fillna(""))
tmpl = re.compile(r"^(Terracotta|Glass|Marble|Bronze) fragments? of (an? )?[\w\- ]+( \([^)]*\))?$")
untagged_mask = g.tag_list.str.len() == 0
S["titles"] = {"distinct": len(titles), "templated_fragment": int(g["Title"].fillna("").map(lambda t: bool(tmpl.match(t))).sum()),
               "untagged_templated": int(g.loc[untagged_mask, "Title"].fillna("").map(lambda t: bool(tmpl.match(t))).sum()),
               "untagged_frag": int((untagged_mask & g.fragment).sum()),
               "top": [{"t": t, "n": n} for t, n in titles.most_common(8)]}
json.dump(S, open(f"{OUT}/summary.json", "w"), ensure_ascii=False, indent=1, default=int)
with open(f"{OUT}/objects.json", "w") as f:
    f.write("[\n" + ",\n".join(json.dumps(o, ensure_ascii=False, separators=(",", ":"), default=int) for o in objs) + "\n]")
print(json.dumps({k: S[k] for k in ["type_any_current", "type_correct_whole", "fragment_n", "shape_in_table", "shape_head_in_table", "medium", "culture", "period", "date_quals", "date_checks", "period_outliers", "ulan", "cid", "tag_url_forms", "wd_url_forms", "tags", "title_subjects", "cls_multi"]}, indent=0, default=int)[:6000])
print([(r["v"], r["n"]) for r in S["objname_aat"]], [(r["v"], r["n"]) for r in S["medium_aat"]])
