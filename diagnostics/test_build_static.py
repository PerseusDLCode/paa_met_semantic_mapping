"""docs/diagnostics.html must be rebuilt whenever its sources change."""
from build_static import OUT, build


def test_docs_diagnostics_is_up_to_date():
    assert OUT.read_text(encoding="utf-8") == build(), (
        "docs/diagnostics.html is out of date: run python diagnostics/build_static.py")
