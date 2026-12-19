"""Check the Markdown docs: relative links and #anchors must exist, every doc is linked from README.

    python -m scripts.check_docs

Exit code 1 when a problem is found. External (http/https/mailto) links are not fetched.
"""
from __future__ import annotations

import re
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import TextIO
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parent.parent
SKIP_DIRS = {".git", ".venv", "venv", "node_modules", ".pytest_cache", ".ruff_cache", "backups",
             "data", "build", "dist"}
LINK_RE = re.compile(r"(?<!!)\[(?:[^\]\[]|\[[^\]]*\])*\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
IMAGE_RE = re.compile(r"!\[[^\]]*\]\(\s*<?([^)\s>]+)>?")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
INLINE_CODE_RE = re.compile(r"`[^`]*`")
EXTERNAL = ("http://", "https://", "mailto:", "tel:")


def _skip_dir(name: str) -> bool:
    """Virtual environments, caches, runtime data and hidden folders (except .github)."""
    return (name in SKIP_DIRS or name.endswith(".egg-info") or "venv" in name.lower()
            or name == "site-packages" or (name.startswith(".") and name != ".github"))


def markdown_files(root: Path = ROOT) -> list[Path]:
    out = []
    for path in root.rglob("*.md"):
        rel = path.relative_to(root)
        if any(_skip_dir(part) for part in rel.parts[:-1]):
            continue
        out.append(path)
    return sorted(out)


def _strip_code(lines: Iterable[str]) -> list[str]:
    """Blank out fenced code blocks so their contents are not read as links/headings."""
    out, fenced = [], False
    for line in lines:
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
            out.append("")
            continue
        out.append("" if fenced else line)
    return out


def slugify(heading: str) -> str:
    """GitHub-style anchor for a heading text."""
    text = re.sub(r"<[^>]+>", "", heading)                 # inline HTML
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)    # links -> their text
    text = text.strip().lower()
    text = re.sub(r"[^\w\- ]", "", text)
    return text.replace(" ", "-")


def anchors(path: Path) -> set[str]:
    seen: dict[str, int] = {}
    out: set[str] = set()
    for line in _strip_code(path.read_text(encoding="utf-8").splitlines()):
        m = HEADING_RE.match(line)
        if not m:
            continue
        slug = slugify(m.group(2))
        n = seen.get(slug, 0)
        seen[slug] = n + 1
        out.add(slug if n == 0 else f"{slug}-{n}")
    for m in re.finditer(r"<a\s+(?:name|id)=\"([^\"]+)\"", path.read_text(encoding="utf-8")):
        out.add(m.group(1))
    return out


def links(path: Path) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    for no, line in enumerate(_strip_code(path.read_text(encoding="utf-8").splitlines()), 1):
        line = INLINE_CODE_RE.sub("", line)
        for rx in (LINK_RE, IMAGE_RE):
            for m in rx.finditer(line):
                found.append((no, m.group(1)))
    return found


def check_links(files: list[Path], root: Path = ROOT) -> list[str]:
    problems: list[str] = []
    cache: dict[Path, set[str]] = {}
    for md in files:
        for no, target in links(md):
            if target.startswith(EXTERNAL):
                continue
            where = f"{md.relative_to(root)}:{no}"
            file_part, _, anchor = target.partition("#")
            dest = (md.parent / unquote(file_part)).resolve() if file_part else md
            if file_part and not dest.exists():
                problems.append(f"{where}: missing file {target}")
                continue
            if anchor and dest.suffix == ".md":
                if dest not in cache:
                    cache[dest] = anchors(dest)
                if anchor not in cache[dest]:
                    problems.append(f"{where}: missing anchor #{anchor} in {dest.name}")
    return problems


def check_readme_index(root: Path = ROOT) -> list[str]:
    """Every Markdown doc in the repo must be reachable from README.md (directly)."""
    readme = root / "README.md"
    if not readme.exists():
        return ["README.md is missing"]
    linked = {(readme.parent / unquote(t.partition("#")[0])).resolve()
              for _, t in links(readme) if not t.startswith(EXTERNAL) and t.partition("#")[0]}
    problems = []
    for md in markdown_files(root):
        if md.resolve() == readme.resolve() or md.parent.name == "PULL_REQUEST_TEMPLATE" \
                or ".github" in md.relative_to(root).parts:
            continue
        if md.resolve() not in linked:
            problems.append(f"README.md does not link to {md.relative_to(root)}")
    return problems


def main(out: TextIO = sys.stdout, root: Path = ROOT) -> int:
    files = markdown_files(root)
    problems = check_links(files, root) + check_readme_index(root)
    for p in problems:
        out.write(p + "\n")
    out.write(f"Checked {len(files)} Markdown files: "
              f"{'OK' if not problems else f'{len(problems)} problem(s)'}\n")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
