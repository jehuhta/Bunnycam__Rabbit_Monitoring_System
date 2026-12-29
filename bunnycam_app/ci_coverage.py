"""Compare the workflow's pytest selections with the complete local suite."""
from collections import Counter
from pathlib import Path
import shlex
import sys

import pytest


class Collected:
    def pytest_collection_finish(self, session):
        self.ids = [item.nodeid for item in session.items]


def collect(selectors):
    collected = Collected()
    result = pytest.main(["--collect-only", *selectors], plugins=[collected])
    if result != pytest.ExitCode.OK:
        raise SystemExit(result)
    return collected.ids


def main():
    workflow = Path(__file__).resolve().parents[1] / ".github/workflows/bunnycam-ci.yml"
    selectors = []
    for line in workflow.read_text().splitlines():
        if line.strip().startswith("run: python -m pytest "):
            selectors.extend(shlex.split(line.strip())[4:])
    if not selectors:
        raise SystemExit("No pytest selectors found in the workflow.")
    # Compare collected test IDs with multiplicity so overlapping selectors
    # show up as duplicates, including individual parameterized cases.
    expected = Counter(collect(["tests"]))
    selected = Counter(collect(selectors))
    missing = expected - selected
    duplicates = selected - expected
    for label, cases in (("Missing from CI", missing), ("Selected more than once", duplicates)):
        for case in cases:
            print(f"{label}: {case}", file=sys.stderr)
    if missing or duplicates:
        raise SystemExit(1)
    print(f"All {len(expected)} tests are selected once.")


if __name__ == "__main__":
    main()
