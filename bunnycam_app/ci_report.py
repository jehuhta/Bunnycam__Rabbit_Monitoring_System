"""Readable, numbered pytest results for GitHub Actions and bunnycam-ci."""
from time import monotonic

import pytest


def pytest_configure(config):
    # Older bunnycam-ci aliases pass -q. Use the same summary for both quiet modes.
    if config.option.verbose == -1 and not config.option.collectonly:
        config.option.verbose = -2


def pytest_sessionstart(session):
    session.config._ci_started = monotonic()


def pytest_collection_finish(session):
    config = session.config
    config._ci_labels = {}
    for number, item in enumerate(session.items, 1):
        title = (item.function.__doc__ or item.originalname.removeprefix("test_").replace("_", " ")).strip()
        if hasattr(item, "callspec"):
            title = f"{title} · {item.callspec.id}"
        config._ci_labels[item.nodeid] = f"{number:02d}", title


@pytest.hookimpl(tryfirst=True)
def pytest_report_teststatus(report, config):
    # Collection errors have no numbered test. Leave them to pytest.
    if report.nodeid not in getattr(config, "_ci_labels", {}):
        return None
    if report.when != "call" and report.passed:
        return None
    number, title = config._ci_labels[report.nodeid]
    if report.when != "call":
        title += f" ({report.when})"
    category = "error" if report.failed and report.when != "call" else report.outcome
    return category, f"\n{number}. {category.upper():<7}  {title}", category.upper()


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_terminal_summary(terminalreporter, config):
    yield
    # With -qq, pytest leaves the final count to this reporter.
    if config.option.verbose > -2 or config.option.collectonly:
        return
    counts = []
    for outcome in ("passed", "failed", "skipped", "error"):
        count = len(terminalreporter.stats.get(outcome, ()))
        if count:
            noun = "test" if count == 1 else "tests"
            status = "had errors" if outcome == "error" else outcome
            counts.append(f"{count} {noun} {status}")
    elapsed = monotonic() - config._ci_started
    summary = ", ".join(counts) or "No tests ran"
    terminalreporter.write_line(f"{summary} in {elapsed:.2f}s")
