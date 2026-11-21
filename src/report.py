"""Insert pipeline results into the case-study write-up."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CASE = ROOT / "docs" / "case_study.md"


def replace_region(name, content):
    text = CASE.read_text(encoding="utf-8")
    start = f"<!-- {name}_START -->"
    end = f"<!-- {name}_END -->"
    if start not in text or end not in text:
        raise SystemExit(f"Case study is missing the {name} markers")
    before, rest = text.split(start, 1)
    _, after = rest.split(end, 1)
    CASE.write_text(
        before + start + "\n\n" + content.strip() + "\n\n" + end + after,
        encoding="utf-8",
    )


def write(evaluation, graph, demo, indexes):
    replace_region("EVALUATION", evaluation)
    replace_region("GRAPH", graph)
    replace_region("DEMO", demo)
    replace_region("INDEXES", indexes)
    print(f"Updated {CASE}")
