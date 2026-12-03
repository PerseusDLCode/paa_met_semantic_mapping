"""Shared loading and parsing for the department 13 semantic analysis.

Data: the Met Open Access CSV (https://github.com/metmuseum/openaccess, MetObjects.csv).
Set MET_CSV to its path, or put it next to this file."""
import re
import pandas as pd

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))  # so met_harvester.aat (the project's AAT tables) imports
CSV = os.environ.get("MET_CSV", os.path.join(HERE, "MetObjects.csv"))
DEPARTMENT = os.environ.get("MET_DEPARTMENT", "Greek and Roman Art")


def load():
    """Rows of the Met Open Access CSV for one department, all columns as strings."""
    df = pd.read_csv(CSV, dtype=str, encoding="utf-8-sig", low_memory=False)
    return df[df["Department"] == DEPARTMENT].copy()


def split(v):
    return [] if pd.isna(v) else str(v).split("|")


def norm(s):
    return re.sub(r"\s+", " ", str(s or "")).strip().lower()


# Attribution level, from prefix + name. Order matters: first match wins.
LEVELS = [
    ("copy / adaptation", r"\b(copy|adaptation|original|pose)\b"),
    ("workshop / circle / group", r"\b(workshop|circle|group|class)\b"),
    ("follower / school", r"\b(follower|followers|school)\b"),
    ("manner of", r"\bmanner\b"),
    ("near / related in style", r"\b(near|close|closely|akin|related|compared|connected|resembles|recall|recalls|recalling|associated|style|not far|later|earlier|in the)\b"),
    ("possibly / probably", r"\b(possibly|probably|apparently)\b"),
    ("signed / inscribed", r"\b(signed|inscribed)\b"),
    ("attributed", r"\b(attributed|attributeed|assigned|painter of)\b"),
    ("by (no qualifier)", r"^(by|the)?$"),
]


def level(prefix, name=""):
    p = norm(prefix)
    n = norm(name)
    # qualifiers sometimes live in the name itself ("Follower of Makron")
    m = re.match(r"^(follower|followers|school|manner|workshop|circle) of ", n)
    if m:
        p = f"{p} {m.group(1)}".strip()
    for label, rx in LEVELS:
        if re.search(rx, p):
            return label
    return "other (restored by, or, and)"


def attributions(g):
    rows = []
    for _, r in g[g["Artist Display Name"].notna()].iterrows():
        cols = {c: split(r[c]) for c in ["Artist Prefix", "Artist Display Name", "Artist ULAN URL", "Constituent ID"]}
        names = cols["Artist Display Name"]
        for i, name in enumerate(names):
            get = lambda c: cols[c][i].strip() if i < len(cols[c]) else ""
            rows.append(dict(oid=r["Object ID"], prefix=get("Artist Prefix"), name=name.strip(),
                             ulan=get("Artist ULAN URL"), cid=get("Constituent ID"),
                             classification=r["Classification"]))
    a = pd.DataFrame(rows)
    a["level"] = [level(p, n) for p, n in zip(a.prefix, a.name)]
    a["ulan_id"] = a.ulan.str.extract(r"(\d{9})")[0]
    return a
