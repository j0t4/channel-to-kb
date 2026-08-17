#!/usr/bin/env python
"""
lint.py - deterministic health check for an OKF knowledge-base bundle.

Stdlib only, no dependencies. Portable: pass --bundle, set $OKF_BUNDLE, or run it
from anywhere inside a bundle and it walks up to find the root.

    python lint.py                        # auto-detect the bundle
    python lint.py --bundle ./mykb        # explicit
    python lint.py --quiet                # only errors/warnings

Checks (see the bundle's SCHEMA.md):
  E1  every non-reserved, non-harness .md has YAML frontmatter with a non-empty `type`
  E2  every relative markdown link resolves to a file/dir in the bundle
  E3  every concept/entity/source page is listed in its directory index.md
  E4  sources/<slug>.md <-> raw/<slug>.md parity (both directions)
  W1  orphan pages: concept/entity pages with no inbound link from a non-index page

Exit code 1 if any ERROR.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

RESERVED = {"index.md", "log.md"}
# Claude Code harness files sit alongside a bundle but are not OKF concept documents:
# a SKILL.md carries a fixed name/description frontmatter schema that cannot also carry
# `type:` without breaking skill loading, and CLAUDE.md is agent instructions. Exempt
# from E1 only - their links are still checked.
HARNESS_DIRS = {".claude"}
HARNESS_FILES = {"CLAUDE.md"}

LINK_RE = re.compile(r"\[[^\]]*\]\(([^)]+)\)")
TYPE_RE = re.compile(r"^type:\s*(.+?)\s*$", re.MULTILINE)
FENCE_RE = re.compile(r"```.*?```", re.DOTALL)
INLINE_CODE_RE = re.compile(r"`[^`]*`")

errors: list[str] = []
warnings: list[str] = []


def find_bundle(explicit: str | None) -> Path:
    """--bundle > $OKF_BUNDLE > nearest ancestor that looks like a bundle > cwd."""
    if explicit:
        return Path(explicit).resolve()
    if os.environ.get("OKF_BUNDLE"):
        return Path(os.environ["OKF_BUNDLE"]).resolve()
    for base in (Path.cwd(), Path(__file__).resolve().parent):
        for cand in (base, *base.parents):
            if (cand / "concepts").is_dir() and (cand / "sources").is_dir():
                return cand
    return Path.cwd().resolve()


def strip_code(text: str) -> str:
    """Remove fenced blocks and inline code so example links in docs aren't linted."""
    return INLINE_CODE_RE.sub("", FENCE_RE.sub("", text))


def frontmatter(text: str) -> str | None:
    if not text.startswith("---"):
        return None
    end = text.find("\n---", 3)
    return text[3:end] if end != -1 else None


def get_type(text: str) -> str | None:
    fm = frontmatter(text)
    if fm is None:
        return None
    m = TYPE_RE.search(fm)
    return m.group(1).strip().strip('"').strip("'") if m else None


def is_harness_meta(p: Path, root: Path) -> bool:
    rel = p.relative_to(root)
    if rel.parts[0] in HARNESS_DIRS:
        return True
    return len(rel.parts) == 1 and rel.name in HARNESS_FILES


def md_files(root: Path) -> list[Path]:
    return [p for p in root.rglob("*.md") if ".git" not in p.parts]


def check_types(files: list[Path], root: Path) -> None:
    for p in files:
        if p.name in RESERVED or is_harness_meta(p, root):
            continue
        if not get_type(p.read_text(encoding="utf-8")):
            errors.append(f"E1 missing/empty `type` frontmatter: {p.relative_to(root)}")


def check_links(files: list[Path], root: Path) -> dict[Path, set[Path]]:
    inbound: dict[Path, set[Path]] = {}
    for p in files:
        text = strip_code(p.read_text(encoding="utf-8"))
        for raw in LINK_RE.findall(text):
            link = raw.split()[0]
            if link.startswith(("http://", "https://", "mailto:", "#")):
                continue
            target = link.split("#", 1)[0]
            if not target:
                continue
            dest = (p.parent / target).resolve()
            if not dest.exists():
                errors.append(f"E2 broken link `{link}` in {p.relative_to(root)}")
                continue
            if dest.suffix == ".md":
                inbound.setdefault(dest, set()).add(p)
    return inbound


def dir_index_targets(index: Path) -> set[Path]:
    if not index.exists():
        return set()
    targets: set[Path] = set()
    for raw in LINK_RE.findall(index.read_text(encoding="utf-8")):
        link = raw.split()[0].split("#", 1)[0]
        # Match full URL schemes, not the substring "http" - a slug like
        # `http-request-extensibility.md` is a local file, not an external URL.
        if link.startswith(("http://", "https://", "mailto:")) or not link:
            continue
        targets.add((index.parent / link).resolve())
    return targets


def check_index_coverage(root: Path) -> None:
    groups = {
        "concepts": list((root / "concepts").glob("*.md")),
        "entities": list((root / "entities").rglob("*.md")),
        "sources": list((root / "sources").glob("*.md")),
    }
    all_index_targets: set[Path] = set()
    for idx in root.rglob("index.md"):
        all_index_targets |= dir_index_targets(idx)
    for _group, files in groups.items():
        for p in files:
            if p.name in RESERVED:
                continue
            if p.resolve() not in all_index_targets:
                errors.append(f"E3 not listed in any index.md: {p.relative_to(root)}")


def check_source_raw_parity(root: Path) -> None:
    src = {p.stem for p in (root / "sources").glob("*.md") if p.name not in RESERVED}
    raw = {p.stem for p in (root / "raw").glob("*.md") if p.name not in RESERVED}
    for slug in sorted(src - raw):
        errors.append(f"E4 sources/{slug}.md has no matching raw/{slug}.md")
    for slug in sorted(raw - src):
        warnings.append(f"E4 raw/{slug}.md has no matching sources/{slug}.md (not yet ingested)")


def check_orphans(inbound: dict[Path, set[Path]], root: Path) -> None:
    pages = list((root / "concepts").glob("*.md")) + list((root / "entities").rglob("*.md"))
    for p in pages:
        if p.name in RESERVED:
            continue
        srcs = {s for s in inbound.get(p.resolve(), set()) if s.name != "index.md"}
        if not srcs:
            warnings.append(f"W1 orphan (no inbound link from a content page): {p.relative_to(root)}")


def main() -> int:
    ap = argparse.ArgumentParser(description="OKF bundle conformance linter")
    ap.add_argument("--bundle", default=None, help="Bundle root (default: auto-detect)")
    ap.add_argument("--quiet", action="store_true", help="Only print errors/warnings")
    args = ap.parse_args()

    root = find_bundle(args.bundle)
    if not (root / "concepts").is_dir():
        print(f"Not a bundle (no concepts/ dir): {root}", file=sys.stderr)
        return 2

    files = md_files(root)
    check_types(files, root)
    inbound = check_links(files, root)
    check_index_coverage(root)
    check_source_raw_parity(root)
    check_orphans(inbound, root)

    if not args.quiet:
        print(f"Scanned {len(files)} markdown files under {root.name}/")
    for w in warnings:
        print(f"  WARN  {w}")
    for e in errors:
        print(f"  ERROR {e}")
    print(f"\n{len(errors)} error(s), {len(warnings)} warning(s).")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
