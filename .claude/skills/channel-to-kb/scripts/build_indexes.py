#!/usr/bin/env python
"""
build_indexes.py - regenerate every directory index.md from the taxonomy + frontmatter.

Deterministic and idempotent. Reads each page's `title` + `description` frontmatter and
writes grouped, progressive-disclosure listings. The thematic groupings are NOT hardcoded
here: they live in <bundle>/scripts/taxonomy.json, produced by the canonicalize pass, so
growing the bundle never means editing this script. Anything on disk but absent from the
taxonomy lands under "Other", so nothing is silently dropped. A missing taxonomy.json is
fine - every page just lands under "Other".

Stdlib only. Portable: pass --bundle, set $OKF_BUNDLE, or run from inside a bundle.

    python build_indexes.py --bundle ./mykb

taxonomy.json shape:
{
  "concept_themes":  [["Theme name", ["slug", ...]], ...],
  "tool_themes":     [["Theme name", ["slug", ...]], ...],
  "source_clusters": [["Cluster name", ["slug", ...]], ...]
}
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

FM_TITLE = re.compile(r"^title:\s*(.+?)\s*$", re.MULTILINE)
FM_DESC = re.compile(r"^description:\s*(.+?)\s*$", re.MULTILINE)
FM_DUR = re.compile(r"^duration:\s*(.+?)\s*$", re.MULTILINE)


def find_bundle(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit).resolve()
    if os.environ.get("OKF_BUNDLE"):
        return Path(os.environ["OKF_BUNDLE"]).resolve()
    for base in (Path.cwd(), Path(__file__).resolve().parent):
        for cand in (base, *base.parents):
            if (cand / "concepts").is_dir() and (cand / "sources").is_dir():
                return cand
    return Path.cwd().resolve()


def meta(p: Path) -> tuple[str, str, str]:
    text = p.read_text(encoding="utf-8")
    fm = text[3 : text.find("\n---", 3)] if text.startswith("---") else ""
    t, d, dur = FM_TITLE.search(fm), FM_DESC.search(fm), FM_DUR.search(fm)
    title = (t.group(1) if t else p.stem).strip().strip('"').strip("'")
    desc = (d.group(1) if d else "").strip().strip('"').strip("'")
    # Brackets in a display title break markdown link syntax [a [b]](url); soften them.
    title = title.replace("[", "(").replace("]", ")")
    return title, desc, (dur.group(1).strip().strip('"') if dur else "")


def bullet(rel: str, title: str, desc: str) -> str:
    return f"- [{title}]({rel})" + (f" - {desc}" if desc else "")


def write(path: Path, lines: list[str], root: Path, n: int, label: str) -> None:
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    print(f"  wrote {path.relative_to(root)} ({n} {label})")


def grouped_index(directory: Path, themes, header: str, intro: str, root: Path) -> None:
    if not directory.is_dir():
        return
    present = {p.stem: p for p in directory.glob("*.md") if p.name != "index.md"}
    listed: set[str] = set()
    lines = [f"# {header}", "", intro, ""]
    for name, ids in themes:
        rows = []
        for i in ids:
            if i in present:
                t, d, _ = meta(present[i])
                rows.append(bullet(f"{i}.md", t, d))
                listed.add(i)
        if rows:
            lines += [f"## {name}", *rows, ""]
    leftover = sorted(set(present) - listed)
    if leftover:
        lines.append("## Other")
        for i in leftover:
            t, d, _ = meta(present[i])
            lines.append(bullet(f"{i}.md", t, d))
        lines.append("")
    write(directory / "index.md", lines, root, len(present), "pages")


def flat_index(directory: Path, header: str, intro: str, root: Path) -> None:
    if not directory.is_dir():
        return
    pages = sorted(p for p in directory.glob("*.md") if p.name != "index.md")
    lines = [f"# {header}", "", intro, ""]
    for p in pages:
        t, d, _ = meta(p)
        lines.append(bullet(p.name, t, d))
    write(directory / "index.md", lines, root, len(pages), "pages")


def sources_index(root: Path, clusters) -> None:
    directory = root / "sources"
    if not directory.is_dir():
        return
    present = {p.stem: p for p in directory.glob("*.md") if p.name != "index.md"}
    lines = ["# Sources", "",
             "One synthesized summary per video, with provenance to the immutable "
             "[raw transcript](../raw/index.md). Grouped by theme.", ""]
    listed: set[str] = set()
    for name, slugs in clusters:
        rows = []
        for s in slugs:
            if s in present:
                t, d, _ = meta(present[s])
                rows.append(bullet(f"{s}.md", t, d))
                listed.add(s)
        if rows:
            lines += [f"## {name}", *rows, ""]
    leftover = sorted(set(present) - listed)
    if leftover:
        lines.append("## Other")
        for s in leftover:
            t, d, _ = meta(present[s])
            lines.append(bullet(f"{s}.md", t, d))
        lines.append("")
    write(directory / "index.md", lines, root, len(present), "pages")


def raw_index(root: Path) -> None:
    directory = root / "raw"
    if not directory.is_dir():
        return
    pages = sorted((p for p in directory.glob("*.md") if p.name != "index.md"),
                   key=lambda p: p.stem)
    lines = ["# Raw Transcripts", "",
             "Immutable, timestamped transcripts (the source of truth); never hand-edit. "
             "Synthesized summaries live in [sources/](../sources/index.md).", ""]
    for p in pages:
        t, _, dur = meta(p)
        lines.append(f"- [{t}]({p.name})" + (f" - {dur}" if dur else ""))
    write(directory / "index.md", lines, root, len(pages), "transcripts")


def entities_root(root: Path) -> None:
    d = root / "entities"
    if not d.is_dir():
        return
    lines = ["# Entities", "",
             "Nameable things that exist across the videos, split by kind.", "",
             "## Groups", ""]
    for sub, label in (("tools", "Tools & products"), ("people", "People"),
                       ("organizations", "Organizations")):
        if (d / sub).is_dir():
            lines.append(f"- [{label}]({sub}/index.md)")
    lines.append("")
    write(d / "index.md", lines, root, 1, "index")


def main() -> int:
    ap = argparse.ArgumentParser(description="Regenerate OKF bundle indexes")
    ap.add_argument("--bundle", default=None, help="Bundle root (default: auto-detect)")
    args = ap.parse_args()

    root = find_bundle(args.bundle)
    if not (root / "concepts").is_dir():
        print(f"Not a bundle (no concepts/ dir): {root}", file=sys.stderr)
        return 2

    tax_path = root / "scripts" / "taxonomy.json"
    tax = json.loads(tax_path.read_text(encoding="utf-8")) if tax_path.exists() else {}
    if not tax_path.exists():
        print("No scripts/taxonomy.json - everything lands under 'Other'.")

    print(f"Building indexes for {root.name}/ ...")
    grouped_index(root / "concepts", tax.get("concept_themes", []), "Concepts",
                  "Ideas, techniques, patterns, and mental models mined from the videos. "
                  "Grouped by theme.", root)
    entities_root(root)
    grouped_index(root / "entities" / "tools", tax.get("tool_themes", []), "Tools & Products",
                  "Tools, products, and frameworks referenced across the videos.", root)
    flat_index(root / "entities" / "people", "People",
               "Creators and voices referenced in the videos.", root)
    flat_index(root / "entities" / "organizations", "Organizations",
               "The companies and research labs behind the tools and ideas.", root)
    sources_index(root, tax.get("source_clusters", []))
    raw_index(root)
    print("Done.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
