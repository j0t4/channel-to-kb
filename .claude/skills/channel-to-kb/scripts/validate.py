#!/usr/bin/env python
"""
validate.py - deep quality checks for an OKF knowledge-base bundle.

Runs the checks lint.py cannot: frontmatter completeness, thin/duplicate pages,
taxonomy drift, citation integrity (every quote really appears in the transcript it
cites, near the timestamp it claims), agent-artifact leakage, encoding gremlins, and
link-graph health.

Stdlib only. Portable: pass --bundle, set $OKF_BUNDLE, or run from inside a bundle.

    python validate.py --bundle ./mykb
    python validate.py --checks citations,graph      # subset
    python validate.py --strict                      # warnings become failures

Checks: structure, citations, leakage, graph.  Exit code 1 if any check fails.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter
from pathlib import Path

ALL_CHECKS = ("structure", "citations", "leakage", "graph")
MIN_WORDS = 120           # below this a page is "thin"
QUOTE_OVERLAP = 0.55      # fraction of quote words that must appear near the timestamp
WINDOW_BEFORE, WINDOW_AFTER = 45, 120   # seconds around a cited timestamp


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


def fm_and_body(text: str) -> tuple[dict, str]:
    if not text.startswith("---"):
        return {}, text
    end = text.find("\n---", 3)
    if end < 0:
        return {}, text
    fm = {}
    for line in text[3:end].splitlines():
        m = re.match(r"^(\w+):\s*(.*)$", line)
        if m:
            fm[m.group(1)] = m.group(2).strip()
    return fm, text[end + 4:]


def pages(root: Path, *rel: str) -> list[Path]:
    out: list[Path] = []
    for r in rel:
        d = root / r
        if d.is_dir():
            out += [p for p in d.glob("*.md") if p.name != "index.md"]
    return out


def to_sec(ts: str) -> int:
    parts = [int(x) for x in ts.split(":")]
    while len(parts) < 3:
        parts.insert(0, 0)
    return parts[-3] * 3600 + parts[-2] * 60 + parts[-1]


def norm(t: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", t.lower())).strip()


# ----------------------------------------------------------------- checks
def check_structure(root: Path, problems: list) -> dict:
    concepts = pages(root, "concepts")
    tools = pages(root, "entities/tools")
    people = pages(root, "entities/people")
    orgs = pages(root, "entities/organizations")
    sources = pages(root, "sources")
    raws = pages(root, "raw")
    raw_slugs = {p.stem for p in raws}

    print("=== STRUCTURE ===")
    print(f"concepts={len(concepts)} tools={len(tools)} people={len(people)} "
          f"orgs={len(orgs)} sources={len(sources)} raw={len(raws)}")

    titles: dict[str, list[str]] = {}
    for p in concepts:
        fm, body = fm_and_body(p.read_text(encoding="utf-8"))
        for k in ("type", "title", "description"):
            if not fm.get(k):
                problems.append(f"concept-fm: {p.name} missing {k}")
        if fm.get("type") != "concept":
            problems.append(f"concept-fm: {p.name} type != concept")
        if "[" not in fm.get("videos", ""):
            problems.append(f"concept-fm: {p.name} missing videos[]")
        titles.setdefault(fm.get("title", "").lower(), []).append(f"concepts/{p.name}")
        if len(body.split()) < MIN_WORDS:
            problems.append(f"thin: concepts/{p.name} only {len(body.split())} words")
        if "## Sources" not in body:
            problems.append(f"sources-sec: concepts/{p.name} has no ## Sources")

    for plist, sub in ((tools, "tool"), (people, "person"), (orgs, "organization")):
        for p in plist:
            fm, body = fm_and_body(p.read_text(encoding="utf-8"))
            if fm.get("type") != "entity":
                problems.append(f"entity-fm: {p.name} type != entity")
            if fm.get("subtype") != sub:
                problems.append(f"entity-fm: {p.name} subtype != {sub} (got {fm.get('subtype')})")
            for k in ("title", "description"):
                if not fm.get(k):
                    problems.append(f"entity-fm: {p.name} missing {k}")
            titles.setdefault(fm.get("title", "").lower(), []).append(f"{p.parent.name}/{p.name}")
            if len(body.split()) < MIN_WORDS:
                problems.append(f"thin: {p.parent.name}/{p.name} only {len(body.split())} words")
            if "## Sources" not in body:
                problems.append(f"sources-sec: {p.parent.name}/{p.name} has no ## Sources")

    for p in sources:
        fm, _ = fm_and_body(p.read_text(encoding="utf-8"))
        for k in ("type", "title", "youtube_id", "url", "slug", "raw", "published", "duration"):
            if not fm.get(k):
                problems.append(f"source-fm: {p.name} missing {k}")
        rawlink = fm.get("raw", "").strip('"')
        if rawlink and not (p.parent / rawlink).resolve().exists():
            problems.append(f"source-raw: {p.name} raw link broken: {rawlink}")
        if p.stem not in raw_slugs:
            problems.append(f"parity: source {p.stem} has no raw transcript")

    for t, ps in titles.items():
        if t and len(ps) > 1:
            problems.append(f"dup-title: '{t}' on {ps}")

    tax_path = root / "scripts" / "taxonomy.json"
    if tax_path.exists():
        tax = json.loads(tax_path.read_text(encoding="utf-8"))
        tax_c = [s for _, ss in tax.get("concept_themes", []) for s in ss]
        file_c = {p.stem for p in concepts}
        if len(tax_c) != len(set(tax_c)):
            problems.append("taxonomy: a concept appears in more than one theme")
        missing = sorted(set(tax_c) - file_c)[:5]
        extra = sorted(file_c - set(tax_c))[:5]
        if missing or extra:
            problems.append(f"taxonomy: in-tax-not-on-disk={missing} on-disk-not-in-tax={extra}")
    return {"concepts": len(concepts), "sources": len(sources), "raw": len(raws)}


def check_citations(root: Path, problems: list) -> None:
    print("\n=== CITATION INTEGRITY ===")
    raw_index: dict[str, dict] = {}
    for p in pages(root, "raw"):
        txt = p.read_text(encoding="utf-8")
        segs = [(to_sec(m.group(1)), norm(m.group(2)))
                for m in re.finditer(r"\*\*\[(\d+:\d+:\d+)\]\*\*\s*(.*?)(?=\n\*\*\[|\Z)", txt, re.S)]
        raw_index[p.stem] = {"segs": segs, "full": norm(txt)}

    qre = re.compile(r"\]\((?:\.\./)+sources/([a-z0-9][a-z0-9-]*)\.md\)\s*-\s*\"\[(\d+:\d+:\d+)\]\s*(.+?)\"")
    quotes = []
    for p in pages(root, "concepts", "entities/tools", "entities/people",
                   "entities/organizations", "sources"):
        for m in qre.finditer(p.read_text(encoding="utf-8")):
            quotes.append((p.name, m.group(1), m.group(2), m.group(3)))

    if not quotes:
        print("no ## Sources quotes found to verify")
        return

    verified, suspicious = 0, []
    for page, slug, ts, quote in quotes:
        if slug not in raw_index:
            suspicious.append((page, slug, ts, quote[:70], "no matching raw transcript"))
            continue
        r = raw_index[slug]
        qwords = [w for w in norm(quote).split() if len(w) >= 4]
        if not qwords:
            verified += 1
            continue
        sec = to_sec(ts)
        win = " ".join(t for s, t in r["segs"] if sec - WINDOW_BEFORE <= s <= sec + WINDOW_AFTER)
        hay = win if len(win) > 40 else r["full"]
        frac = sum(1 for w in qwords if w in hay) / len(qwords)
        if frac >= QUOTE_OVERLAP:
            verified += 1
        else:
            full = sum(1 for w in qwords if w in r["full"]) / len(qwords)
            suspicious.append((page, slug, ts, quote[:70], f"window={frac:.2f} full={full:.2f}"))

    pct = 100 * verified // len(quotes)
    print(f"quotes checked: {len(quotes)}   verified near cited timestamp: {verified} ({pct}%)")
    print(f"suspicious: {len(suspicious)}")
    for row in suspicious[:15]:
        print(f"   {row[0]} | {row[1]} {row[2]} | {row[4]} | {row[3]}")
    if pct < 95:
        problems.append(f"citations: only {pct}% of quotes verified (want >=95%)")


def check_leakage(root: Path, problems: list) -> None:
    print("\n=== LEAKAGE & ENCODING ===")
    # Patterns that mean an agent's scaffolding leaked into a page. Deliberately narrow,
    # because this check fails builds: "large language model" is legitimate subject matter,
    # "which I cannot wait for" is a real quote, and "todo app" is a real example app.
    # TODO/FIXME are matched case-SENSITIVELY so prose about a "todo app" does not trip them.
    leak_pats = [
        (r"\bas an AI language model\b", re.I),
        (r"\bI'm sorry,? (but )?I\b", re.I),
        (r"\bI cannot (assist|provide|comply|help with that)\b", re.I),
        (r"\bTODO\b", 0),
        (r"\bFIXME\b", 0),
        (r"\blorem ipsum\b", re.I),
        (r"<slug>", re.I),
        (r"\bplaceholder text\b", re.I),
        (r"\bHere is the (JSON|output|content)\b", re.I),
        (r"^ACK:", re.M),
        (r"\bI will now (write|create|generate|proceed)\b", re.I),
    ]
    hits = Counter()
    examples = []
    for p in pages(root, "concepts", "entities/tools", "entities/people",
                   "entities/organizations", "sources"):
        t = p.read_text(encoding="utf-8")
        for pat, flags in leak_pats:
            for m in re.finditer(pat, t, flags | re.M):
                hits[pat] += 1
                if len(examples) < 10:
                    examples.append((p.name, pat, t[max(0, m.start() - 30):m.start() + 40].replace("\n", " ")))
    print(f"agent-artifact hits: {dict(hits) if hits else 'NONE'}")
    for e in examples:
        print(f"   {e[0]} | {e[1]} | {e[2]}")
    if hits:
        problems.append(f"leakage: {sum(hits.values())} agent-artifact pattern hits")

    gremlins = {"mojibake": "Ã|â€|â‚¬", "replacement-char": "�", "nbsp": " "}
    grem = Counter()
    for p in root.rglob("*.md"):
        if ".git" in p.parts:
            continue
        t = p.read_text(encoding="utf-8", errors="replace")
        for name, pat in gremlins.items():
            grem[name] += len(re.findall(pat, t))
    found = {k: v for k, v in grem.items() if v}
    print(f"encoding gremlins: {found or 'NONE'}")
    if found:
        problems.append(f"encoding: {found}")


def check_graph(root: Path, problems: list) -> None:
    print("\n=== LINK GRAPH ===")
    md = [p for p in root.rglob("*.md") if ".git" not in p.parts]
    allpaths = {p.resolve(): p for p in md}
    link_re = re.compile(r"\]\(([^)]+\.md)\)")
    inbound: Counter = Counter()
    for p in md:
        if p.name == "index.md":
            continue
        for l in link_re.findall(p.read_text(encoding="utf-8")):
            if l.startswith(("http", "mailto:")):
                continue
            dest = (p.parent / l.split("#")[0]).resolve()
            if dest in allpaths:
                inbound[dest] += 1
    ce = [p for p in pages(root, "concepts", "entities/tools", "entities/people",
                           "entities/organizations")]
    if not ce:
        print("no concept/entity pages yet")
        return
    counts = [inbound.get(p.resolve(), 0) for p in ce]
    weak = [p for p in ce if inbound.get(p.resolve(), 0) == 0]
    print(f"pages={len(ce)} min={min(counts)} max={max(counts)} avg={sum(counts)/len(counts):.1f}")
    print(f"orphans (0 inbound): {len(weak)}")
    for p in weak[:10]:
        print(f"   {p.parent.name}/{p.name}")
    top = sorted(((inbound.get(p.resolve(), 0), f"{p.parent.name}/{p.name}") for p in ce), reverse=True)[:5]
    print("top hubs:")
    for c, n in top:
        print(f"   {c:>4}  {n}")
    if weak:
        problems.append(f"graph: {len(weak)} orphan pages with no inbound links")


# ----------------------------------------------------------------- main
def main() -> int:
    ap = argparse.ArgumentParser(description="Deep validation for an OKF bundle")
    ap.add_argument("--bundle", default=None, help="Bundle root (default: auto-detect)")
    ap.add_argument("--checks", default="all",
                    help=f"Comma-separated subset of {','.join(ALL_CHECKS)} (default: all)")
    ap.add_argument("--strict", action="store_true", help="Fail on any problem, including thin pages")
    args = ap.parse_args()

    root = find_bundle(args.bundle)
    if not (root / "concepts").is_dir():
        print(f"Not a bundle (no concepts/ dir): {root}", file=sys.stderr)
        return 2
    selected = ALL_CHECKS if args.checks == "all" else tuple(c.strip() for c in args.checks.split(","))

    print(f"Validating {root}\n")
    problems: list[str] = []
    if "structure" in selected:
        check_structure(root, problems)
    if "citations" in selected:
        check_citations(root, problems)
    if "leakage" in selected:
        check_leakage(root, problems)
    if "graph" in selected:
        check_graph(root, problems)

    print("\n=== PROBLEMS ===")
    if not problems:
        print("NONE")
        return 0
    kinds = Counter(p.split(":")[0] for p in problems)
    for k, n in kinds.most_common():
        print(f"[{k}] {n}")
    for p in problems[:40]:
        print(f"  {p}")
    if len(problems) > 40:
        print(f"  ... and {len(problems) - 40} more")
    print(f"\nTOTAL PROBLEMS: {len(problems)}")

    soft = {"thin", "dup-title"}
    hard = [p for p in problems if p.split(":")[0] not in soft]
    return 1 if (args.strict and problems) or hard else 0


if __name__ == "__main__":
    raise SystemExit(main())
