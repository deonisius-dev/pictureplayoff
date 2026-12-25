"""The docs stay short where tools need them short, and everything they point at still exists.

AGENTS.md is read by every coding agent at the start of every session, and Codex stops reading at 32 KiB by
default, so it has a budget. A doc that names a file, a link, a setting or a limit that has changed misleads
people and agents alike (agents follow an instruction file over the code), so those are checked too.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

from pictureplayoff import config, settings

ROOT = Path(__file__).resolve().parent.parent
AGENTS_BUDGET = 16 * 1024  # half of what Codex reads by default (project_doc_max_bytes: 32 KiB)
AGENTS_LINES = 200  # Anthropic's target for an instruction file

DOCS = [ROOT / name for name in ("README.md", "AGENTS.md", "CLAUDE.md", "CONTRIBUTING.md", "SECURITY.md", "CHANGELOG.md")]
DOCS += sorted((ROOT / "docs").rglob("*.md")) + [ROOT / "installers" / "README.md"]
# The docs written for people and agents changing the code: every file they name must exist.
CODE_DOCS = [ROOT / "AGENTS.md", ROOT / "CONTRIBUTING.md"] + sorted((ROOT / "docs").glob("ARCHITECTURE.md"))
CODE_DOCS += sorted((ROOT / "docs").glob("GAME_RULES.md")) + sorted((ROOT / "docs" / "design").glob("*.md"))

SKIP_DIRS = {".git", ".venv", "venv", "data", "dist", "build", "node_modules", "__pycache__", ".pytest_cache",
             ".ruff_cache", ".claude", "reports"}
# Written by the installer build; an example language file; a content type.
NOT_IN_THE_REPO = {"build-info.json", "it.json", "application/json"}
EXTENSIONS = (".py", ".js", ".md", ".json", ".css", ".html", ".txt", ".yml", ".jpg", ".png", ".toml")
FENCE = re.compile(r"```.*?```", re.S)
LINK = re.compile(r"\]\(([^)\s]+)\)")
CODE_SPAN = re.compile(r"`([^`\n]+)`")
ENV_NAME = re.compile(r"PICTUREPLAYOFF_[A-Z_]+")


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _prose(path: Path) -> str:
    return FENCE.sub("", _text(path))


def _anchors(path: Path) -> set[str]:
    """GitHub's heading anchors: lower case, punctuation dropped, spaces as hyphens."""
    titles = re.findall(r"^#{1,6}\s+(.+?)\s*$", _prose(path), re.M)
    return {re.sub(r"[^\w\- ]", "", re.sub(r"[`*]", "", title).lower()).replace(" ", "-") for title in titles}


def _repo_paths() -> tuple[set[str], set[str]]:
    files, dirs = set(), set()
    for top, subdirs, names in os.walk(ROOT):
        subdirs[:] = [d for d in subdirs if d not in SKIP_DIRS and not d.startswith("data-")]
        rel = Path(top).relative_to(ROOT).as_posix()
        if rel != ".":
            dirs.add(rel)
        files.update(name if rel == "." else f"{rel}/{name}" for name in names)
    return files, dirs


def _path_like(token: str) -> bool:
    """A code span that names a file or folder in the repo, like `game/room.py`, `lib/morph.js` or `docs/design/`."""
    if token.startswith(("/", "http", "data")) or any(c in token for c in " *<>{}…=()\"'\\"):
        return False
    if token.split("/")[0] in SKIP_DIRS:
        return False
    last = token.rstrip("/").split("/")[-1]
    return token.endswith("/") or last.endswith(EXTENSIONS) or ("/" in token and "." not in last)


def test_agents_md_stays_short_enough_for_every_agent():
    text = _text(ROOT / "AGENTS.md")
    size = len(text.encode("utf-8"))
    assert size <= AGENTS_BUDGET, (
        f"AGENTS.md is {size} bytes, over its {AGENTS_BUDGET}-byte budget. It only takes rules that apply to most "
        "tasks: move feature notes to docs/design/ (see CONTRIBUTING.md, Which doc to update).")
    assert len(text.splitlines()) <= AGENTS_LINES


def test_claude_code_reads_agents_md():
    assert "@AGENTS.md" in _text(ROOT / "CLAUDE.md").splitlines()


def test_every_link_in_the_docs_leads_somewhere():
    broken = []
    for doc in DOCS:
        for target in LINK.findall(_prose(doc)):
            if target.startswith(("http://", "https://", "mailto:")):
                continue
            path, _, anchor = target.partition("#")
            dest = (doc.parent / path).resolve() if path else doc
            if not dest.is_relative_to(ROOT):
                continue  # a GitHub page, like ../../releases/latest
            if not dest.exists():
                broken.append(f"{doc.relative_to(ROOT)}: {target} (no such file)")
            elif anchor and dest.suffix == ".md" and anchor not in _anchors(dest):
                broken.append(f"{doc.relative_to(ROOT)}: {target} (no such heading)")
    assert not broken, "Broken links:\n" + "\n".join(broken)


def test_every_file_the_code_docs_name_exists():
    files, dirs = _repo_paths()
    missing = []
    for doc in CODE_DOCS:
        for token in set(CODE_SPAN.findall(_prose(doc))):
            if not _path_like(token) or token in NOT_IN_THE_REPO:
                continue
            name = token.rstrip("/")
            pool = dirs if token.endswith("/") else files | dirs
            if not any(p == name or p.endswith("/" + name) for p in pool):
                missing.append(f"{doc.relative_to(ROOT)}: `{token}`")
    assert not missing, "These files are named in the docs but aren't in the repository:\n" + "\n".join(missing)


def test_every_name_agents_md_gives_in_code_is_in_the_code():
    corpus = []
    for folder in ("pictureplayoff", "tests", "tools", "installers"):
        corpus += [_text(p) for p in (ROOT / folder).rglob("*")
                   if p.suffix in (".py", ".js", ".css", ".html", ".nsi") and "__pycache__" not in p.parts]
    corpus += [_text(ROOT / name) for name in ("pyproject.toml", "requirements-dev.txt", ".gitignore")]
    code = "\n".join(corpus)
    spans = [span for span in CODE_SPAN.findall(_prose(ROOT / "AGENTS.md"))
             if not _path_like(span) and not span.startswith("/")]  # paths are checked above
    words = {word for span in spans for word in re.findall(r"[A-Za-z_][A-Za-z0-9_]{3,}", span)}
    missing = sorted(word for word in words if not re.search(rf"\b{re.escape(word)}\b", code))
    assert not missing, f"AGENTS.md names {missing}, which the code no longer has."


def test_the_docs_only_name_environment_variables_the_code_reads():
    code = "\n".join(_text(p) for folder in ("pictureplayoff", "installers", "tools") for p in (ROOT / folder).rglob("*.py"))
    known = set(ENV_NAME.findall(code))
    unknown = {f"{doc.relative_to(ROOT)}: {name}" for doc in DOCS for name in ENV_NAME.findall(_text(doc))
               if name not in known}
    assert not unknown, f"Not read anywhere in the code: {sorted(unknown)}"


def test_the_options_table_gives_the_settings_defaults():
    by_env = {env: spec for spec in settings.SPECS for env in spec.env}
    checked = 0
    for line in _text(ROOT / "docs" / "CONFIGURATION.md").splitlines():
        cells = [cell.strip().strip("`") for cell in line.strip().strip("|").split("|")]
        spec = by_env.get(cells[1]) if len(cells) >= 4 else None
        if spec is None:
            continue
        default = ("1" if spec.default else "0") if isinstance(spec.default, bool) else str(spec.default)
        assert cells[2] == default, f"docs/CONFIGURATION.md: {cells[1]} defaults to {default}, not {cells[2]}"
        checked += 1
    assert checked >= 3


def test_the_rules_give_the_limits_in_config():
    checked = 0
    for line in _text(ROOT / "docs" / "GAME_RULES.md").splitlines():
        if not line.startswith("|"):
            continue
        for name in re.findall(r"`([A-Z][A-Z_]+)`", line):
            assert hasattr(config, name), f"docs/GAME_RULES.md names config.{name}, which doesn't exist"
            value = getattr(config, name)
            for number in value if isinstance(value, tuple) else (value,):
                assert str(number) in line or f"{number:,}" in line, f"docs/GAME_RULES.md: {name} is {number}"
                checked += 1
    assert checked >= 10
