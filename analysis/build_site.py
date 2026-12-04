"""Build index.html, the website's front page, from analysis/site_template.html and the analysis data.

    MET_CSV=/path/to/MetObjects.csv python analysis/analyze.py      # analysis/out/summary.json
    MET_CSV=/path/to/MetObjects.csv python analysis/site_data.py    # analysis/out/site_data.json
    python analysis/build_site.py                                     # index.html at the repository root
"""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "index.html"


def main() -> None:
    site = json.loads((HERE / "out" / "site_data.json").read_text(encoding="utf-8"))
    summary = json.loads((HERE / "out" / "summary.json").read_text(encoding="utf-8"))
    site["verdicts"] = {r["v"]: r["n"] for r in summary["objname_aat"]}
    site["cid"] = {"coll": summary["cid"]["cids_multi_ulan"], "attrs": summary["cid"]["attrs_under"]}
    site["culture_multi"] = summary["culture"]["multi_level"]
    data = json.dumps(site, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    html = (HERE / "site_template.html").read_text(encoding="utf-8").replace("__DATA__", data, 1)
    OUT.write_text(html, encoding="utf-8")
    print(f"wrote {OUT.name} ({OUT.stat().st_size / 1024:.0f} KB)")


if __name__ == "__main__":
    main()
