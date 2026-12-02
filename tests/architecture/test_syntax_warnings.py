"""No module of the repository compiles with a SyntaxWarning (invalid escape sequences such as "\\s" in non-raw
regex strings: warned at every start since Python 3.12, errors in a future Python). Upstream fixed its regexes in
066ba51f/001ee44d; this keeps every module so, ours (zyngui, zynqt, tools, tests, ...) included."""

import warnings
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SKIP_PARTS = {".git", "__pycache__", "build", "venv", ".venv", "venv.bak", "node_modules", "templates"}


def python_files():
    for f in sorted(REPO.rglob("*.py")):
        if SKIP_PARTS.isdisjoint(f.relative_to(REPO).parts):
            yield f


def test_no_syntax_warnings():
    found = []
    for f in python_files():
        src = f.read_bytes().decode("utf-8-sig", errors="replace")
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            try:
                compile(src, str(f), "exec")
            except SyntaxError:
                continue  # not this test's business
        found += [f"{f.relative_to(REPO)}:{w.lineno}: {w.message}" for w in caught if issubclass(w.category, SyntaxWarning)]
    assert not found, "\n".join(found)


def test_finds_a_warning(tmp_path):
    bad = tmp_path / "bad.py"
    bad.write_text('import re\nre.compile("\\d+")\n')
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        compile(bad.read_text(), str(bad), "exec")
    assert any(issubclass(w.category, SyntaxWarning) for w in caught)
