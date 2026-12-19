"""scripts/check_docs.py: link/anchor checker and the README index rule."""
from __future__ import annotations

from scripts import check_docs


def _write(root, rel, text):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_slugify_matches_github():
    assert check_docs.slugify("5. WhatsApp (Cloud API)") == "5-whatsapp-cloud-api"
    assert check_docs.slugify("Fill in `.env` and test") == "fill-in-env-and-test"
    assert check_docs.slugify("Costs (target: NPR 0 per month)") == "costs-target-npr-0-per-month"


def test_detects_missing_files_and_anchors(tmp_path):
    _write(tmp_path, "docs/A.md", "# Title\n\n## Part one\n\n## Part one\n")
    readme = _write(tmp_path, "README.md", "\n".join([
        "[ok](docs/A.md)", "[ok anchor](docs/A.md#part-one)", "[dup](docs/A.md#part-one-1)",
        "[bad file](docs/B.md)", "[bad anchor](docs/A.md#nope)", "[web](https://x.test/y)",
        "`[code](nope.md)`", "```", "[fenced](nope.md)", "```", "[self](#missing)"]))
    problems = check_docs.check_links([readme], tmp_path)
    assert len(problems) == 3
    assert any("missing file docs/B.md" in p for p in problems)
    assert any("#nope" in p for p in problems)
    assert any("#missing" in p for p in problems)


def test_readme_must_link_every_doc(tmp_path):
    _write(tmp_path, "docs/A.md", "# A\n")
    _write(tmp_path, "docs/B.md", "# B\n")
    _write(tmp_path, "README.md", "[A](docs/A.md)\n")
    assert check_docs.check_readme_index(tmp_path) == ["README.md does not link to docs/B.md"]


def test_repository_docs_are_clean():
    files = check_docs.markdown_files()
    assert check_docs.check_links(files) == []
    assert check_docs.check_readme_index() == []


def test_virtualenvs_and_hidden_folders_are_skipped(tmp_path):
    _write(tmp_path, "README.md", "# R\n")
    _write(tmp_path, ".venv311/lib/site-packages/x/README.md", "# x\n")
    _write(tmp_path, "env-venv/notes.md", "# n\n")
    _write(tmp_path, ".cache/a.md", "# a\n")
    _write(tmp_path, ".github/PULL_REQUEST_TEMPLATE.md", "# t\n")
    names = [p.relative_to(tmp_path).as_posix() for p in check_docs.markdown_files(tmp_path)]
    assert names == [".github/PULL_REQUEST_TEMPLATE.md", "README.md"]
