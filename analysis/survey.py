"""Content survey of every field in department 13: fill, distinct values, top values,
length, value shapes, whitespace/case problems, multi-value pipes, URL forms, numeric range."""
import collections, json, os, re
import pandas as pd
from common import load

g = load()
N = len(g)

def shape(v):
    s = re.sub(r"[A-Z]", "A", v)
    s = re.sub(r"[a-z]", "a", s)
    s = re.sub(r"\d", "9", s)
    s = re.sub(r"(A|a|9)\1+", r"\1+", s)  # runs collapse: "Aa+ a+" style
    return s[:40]

out = []
for col in g.columns:
    if col == "Department":
        continue
    raw = g[col]
    vals = raw.dropna().astype(str)
    vals = vals[vals.str.strip() != ""]
    n = len(vals)
    rec = {"field": col, "filled": int(n), "empty": int(N - n)}
    if not n:
        out.append(rec); continue
    vc = vals.value_counts()
    lens = vals.str.len()
    rec.update({
        "distinct": int(vc.size),
        "distinct_norm": int(vals.str.strip().str.lower().str.replace(r"\s+", " ", regex=True).nunique()),
        "top": [{"v": v.replace("\r", "␍").replace("\n", "␊")[:90], "n": int(c)} for v, c in vc.head(12).items()],
        "singletons": int((vc == 1).sum()),
        "len": {"min": int(lens.min()), "median": int(lens.median()), "max": int(lens.max())},
        "shapes": [{"s": s, "n": int(c)} for s, c in vals.map(shape).value_counts().head(6).items()],
        "issues": {
            "leading/trailing space": int((vals != vals.str.strip()).sum()),
            "double space": int(vals.str.contains(r"  ").sum()),
            "line breaks": int(vals.str.contains(r"[\r\n]").sum()),
            "pipe-joined values": int(vals.str.contains(r"\|").sum()),
            "question mark": int(vals.str.contains(r"\?").sum()),
            "markup or entities": int(vals.str.contains(r"<[a-zA-Z/]|&[a-z]+;").sum()),
        },
    })
    if vals.str.match(r"^-?\d+(\.\d+)?$").mean() > 0.95:
        num = pd.to_numeric(vals, errors="coerce")
        rec["numeric"] = {"min": float(num.min()), "median": float(num.median()), "max": float(num.max())}
    if vals.str.contains("http").mean() > 0.5:
        parts = [p for v in vals for p in v.split("|")]
        forms = collections.Counter(re.sub(r"[\dQ]+[\d]*$|\d{6,}", "…", re.sub(r"^(https?://[^/]+/(?:[^/]+/){0,2}).*$", r"\1", p.strip())) or "(blank)" for p in parts)
        rec["url_forms"] = [{"f": f, "n": n} for f, n in forms.most_common(6)]
    if col in ("Is Highlight", "Is Timeline Work", "Is Public Domain"):
        rec["top"] = [{"v": v, "n": int(c)} for v, c in vc.items()]
    out.append(rec)

os.makedirs(os.path.join(os.path.dirname(os.path.abspath(__file__)), "out"), exist_ok=True)
json.dump({"n": N, "fields": out}, open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "out", "survey.json"), "w"), ensure_ascii=False, indent=1)
for r in out:
    print(f'{r["field"][:24]:24} filled {r["filled"]:6} distinct {r.get("distinct", 0):6}  norm {r.get("distinct_norm", 0):6}  issues',
          {k: v for k, v in r.get("issues", {}).items() if v})
