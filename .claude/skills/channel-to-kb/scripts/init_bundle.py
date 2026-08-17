#!/usr/bin/env python
"""
init_bundle.py - scaffold a new, self-contained OKF knowledge-base bundle.

Creates the directory tree, renders the bundle's own docs (SCHEMA.md, README.md,
CLAUDE.md, index.md, roadmap.md, log.md) from the skill's templates, and copies the
validators in so the finished bundle validates itself with no dependency on this skill.

Stdlib only.

    python init_bundle.py ./mykb --channel @3blue1brown --name "3Blue1Brown"
"""
from __future__ import annotations

import argparse
import re
import shutil
import sys
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
TEMPLATES = HERE.parent / "references" / "bundle-templates"

DIRS = ["concepts", "entities/tools", "entities/people", "entities/organizations",
        "sources", "raw", "scripts", "docs"]

# template file -> destination path inside the bundle
RENDER = {
    "SCHEMA.md.tmpl": "SCHEMA.md",
    "README.md.tmpl": "README.md",
    "CLAUDE.md.tmpl": "CLAUDE.md",
    "index.md.tmpl": "index.md",
    "roadmap.md.tmpl": "roadmap.md",
    "log.md.tmpl": "log.md",
    "gitignore.tmpl": ".gitignore",
}

# validators copied in so the bundle is standalone
COPY_SCRIPTS = ["lint.py", "build_indexes.py", "validate.py"]


def slugify(s: str) -> str:
    return re.sub(r"-{2,}", "-", re.sub(r"[^a-z0-9]+", "-", s.lower())).strip("-")


def main() -> int:
    ap = argparse.ArgumentParser(description="Scaffold a new OKF knowledge-base bundle")
    ap.add_argument("path", help="Directory to create the bundle in")
    ap.add_argument("--channel", required=True, help="Channel @handle or URL")
    ap.add_argument("--name", default=None, help="Display name (default: derived from --channel)")
    ap.add_argument("--force", action="store_true", help="Write into a non-empty directory")
    args = ap.parse_args()

    root = Path(args.path).resolve()
    if root.exists() and any(root.iterdir()) and not args.force:
        print(f"{root} exists and is not empty. Use --force to write into it.", file=sys.stderr)
        return 1
    if not TEMPLATES.is_dir():
        print(f"Templates not found at {TEMPLATES}", file=sys.stderr)
        return 1

    handle = args.channel if args.channel.startswith(("@", "http")) else f"@{args.channel}"
    name = args.name or handle.lstrip("@").split("/")[-1]
    url = handle if handle.startswith("http") else f"https://www.youtube.com/{handle}"
    subs = {
        "{{CHANNEL_NAME}}": name,
        "{{CHANNEL_HANDLE}}": handle,
        "{{CHANNEL_URL}}": url,
        "{{BUNDLE_NAME}}": root.name,
        "{{BUNDLE_SLUG}}": slugify(root.name),
        "{{DATE}}": date.today().isoformat(),
    }

    for d in DIRS:
        (root / d).mkdir(parents=True, exist_ok=True)

    for tmpl, dest in RENDER.items():
        src = TEMPLATES / tmpl
        if not src.exists():
            print(f"  ! missing template {tmpl}, skipped", file=sys.stderr)
            continue
        text = src.read_text(encoding="utf-8")
        for k, v in subs.items():
            text = text.replace(k, v)
        (root / dest).write_text(text, encoding="utf-8")
        print(f"  wrote {dest}")

    for s in COPY_SCRIPTS:
        src = HERE / s
        if src.exists():
            shutil.copy2(src, root / "scripts" / s)
            print(f"  copied scripts/{s}")

    # Stub indexes so the tree is navigable (and lint-clean) before any pages exist.
    stubs = {
        "concepts/index.md": "# Concepts\n\nNo pages yet.\n",
        "entities/index.md": "# Entities\n\n- [Tools & products](tools/index.md)\n"
                             "- [People](people/index.md)\n- [Organizations](organizations/index.md)\n",
        "entities/tools/index.md": "# Tools & Products\n\nNo pages yet.\n",
        "entities/people/index.md": "# People\n\nNo pages yet.\n",
        "entities/organizations/index.md": "# Organizations\n\nNo pages yet.\n",
        "sources/index.md": "# Sources\n\nNo pages yet.\n",
        "raw/index.md": "# Raw Transcripts\n\nNo transcripts yet.\n",
    }
    for rel, body in stubs.items():
        p = root / rel
        if not p.exists():
            p.write_text(body, encoding="utf-8")

    print(f"\nBundle scaffolded at {root}")
    print(f"Next: fetch transcripts into {root / 'raw'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
