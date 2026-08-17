---
name: channel-to-kb
description: "Build a complete Open Knowledge Format (OKF) knowledge base from any YouTube channel, end to end: fetch transcripts, synthesize cross-linked concept/entity/source pages, validate citations, and hand back a query-ready folder any AI can read with zero setup. Free by default (yt-dlp), no API key needed. Invoke with /channel-to-kb @ChannelHandle"
argument-hint: <@ChannelHandle or channel-URL> [target-folder]
---

# Channel to Knowledge Base

Turn any YouTube channel into a synthesized, cited, cross-linked knowledge base in [Open Knowledge Format](https://github.com/GoogleCloudPlatform/knowledge-catalog) — Google's open standard for LLM-readable knowledge bases. Plain markdown + YAML frontmatter, navigated by index and relative links: no database, no embeddings, no API keys. Any AI reads the output with zero setup.

Everything needed ships inside this skill. It writes a **new self-contained folder** that carries its own validators, so the finished bundle never depends on this skill again.

**Ask the human at every checkpoint marked ⏸️ below.** Use the AskUserQuestion tool — these are the decisions that change what gets built, and they are cheap to ask and expensive to guess wrong. Between checkpoints, work autonomously.

## What you produce

```
<target-folder>/
├── index.md, SCHEMA.md, README.md, CLAUDE.md, roadmap.md, log.md
├── concepts/      one page per durable idea, synthesizing every video that covers it
├── entities/      tools/ people/ organizations/
├── sources/       one summary page per video
├── raw/           immutable timestamped transcripts + manifest.json
└── scripts/       lint.py, validate.py, build_indexes.py, taxonomy.json
```

## Step 0 — Preflight

Confirm `uv` is available (`uv --version`). If it is missing, fall back to `pip install yt-dlp` and plain `python`. The scripts are stdlib-only except the fetcher, whose dependencies are declared inline for `uv run`.

Note the skill directory as `$SKILL` — every path below is relative to it.

## Step 1 — ⏸️ Scope the build

Run a dry run first. It enumerates the channel and writes `enumeration.json` **without fetching anything**:

```bash
uv run $SKILL/scripts/fetch_transcripts.py <channel> --output-dir <target>/raw --dry-run
```

Read the result, then **ask the human** with the real numbers in hand:

1. **Coverage** — all N videos, the most recent 25/50, or everything since a date? Report the total and the date range you found. A 200-video channel is a long build; a 25-video slice validates the whole pipeline in one session.
2. **Shorts** — the fetcher skips anything under 180s by default. Say how many that excludes and confirm, since some channels teach substantively in short videos.
3. **Target folder** — confirm the destination if the human did not give one. Default to `./<channel-slug>-knowledge-base`.

If enumeration fails entirely, the error names which methods were tried. `--method supadata` (needs `SUPADATA_API_KEY`) is the fallback when YouTube blocks the host IP — ask before assuming the human has a key.

## Step 2 — Scaffold and fetch

```bash
python $SKILL/scripts/init_bundle.py <target> --channel <channel> --name "<Display Name>"
uv run $SKILL/scripts/fetch_transcripts.py <channel> --output-dir <target>/raw [--limit N] [--since YYYY-MM-DD] [--resume]
```

`init_bundle.py` creates the tree, renders the bundle's own docs, and copies `lint.py`, `validate.py`, and `build_indexes.py` into `<target>/scripts/`.

The fetcher is resumable: `--resume` skips videos already fetched, so an interrupted run costs nothing. Report how many transcripts landed and how many were skipped (`manifest.json` records every skip reason).

## Step 3 — ⏸️ Choose build depth

Read `$SKILL/references/pipeline-guide.md` now — it is the full method. Before starting the expensive part, **ask the human** which depth to run:

- **Standard** — extract → canonicalize → write → index → validate. The complete wiki.
- **Deep** — standard, plus the gap sweep (Phase 7) and answerability QA (Phase 8). Catches the 10-15% of durable ideas a first pass misses. Recommended for a channel you will query often.
- **Sources only** — one summary page per video, no synthesis. Fast, but it is an archive, not a wiki. Only when the human explicitly wants a transcript index.

## Step 4 — Extract (parallel)

Per the pipeline guide Phase 1: batches of ~10 transcripts, each emitting JSON only to `<target>/scripts/extractions/<slug>.json`. No prose pages yet.

Feed the slugs already used into each later batch so independent batches converge on the same names. Skip transcripts that already have an extraction file, so this stage resumes cleanly.

## Step 5 — ⏸️ Canonicalize (the barrier)

Per Phase 2: aggregate → cluster → dedup → cross-merge → freeze `manifest.json` + `taxonomy.json`. **Do this once, only after every extraction is done.**

This is the one serial step and the one that decides what pages exist, so **stop and show the human** before writing a single page:

- how many candidates collapsed into how many canonical pages (expect ~4x compression — if not, the dedup is too timid),
- the theme groupings,
- any merges that were judgment calls,
- the count of single-video pages that barely cleared the threshold.

Ask whether to proceed, adjust the threshold, or merge further. Fixing the taxonomy now costs minutes; fixing it after writing costs the whole write pass.

## Step 6 — Write pages (parallel)

Per Phase 3: precompute `slug_index.json`, then write in batches of ~7 against the frozen manifest. Writers make **no structural decisions** — they never invent, merge, or rename a page.

Every page ends with `## Sources` in exactly the documented format; `validate.py` parses it literally to verify citations.

## Step 7 — Polish, index, validate

```bash
python <target>/scripts/build_indexes.py --bundle <target>
python <target>/scripts/lint.py --bundle <target>
python <target>/scripts/validate.py --bundle <target>
```

Do the ASR proper-noun sweep over authored pages first (Phase 4), leaving `raw/` untouched. Then hand-write the root `index.md`: the coverage banner and the *Themes* section with hub links. The generated indexes are inventory; the root index is the product.

Iterate until `lint.py` reports **0 errors** and `validate.py` reports citation integrity **>=95%**. Report both numbers to the human rather than just claiming success.

## Step 8 — ⏸️ Gap sweep and QA (if Deep)

Per Phases 7-8: recall test → gap detect → **notability triage** → gap fill, then answerability QA with ~30 real and ~10 trap questions.

Show the human the triage list before writing the new pages. Rejecting sponsor reads and micro-tools is the point — thin pages about things nobody asks about actively degrade a knowledge base.

## Step 9 — Hand off

Append a build entry to `<target>/log.md`, then give the human:

- final counts (videos, concepts, entities, sources) and the date range covered,
- lint and validation results, stated plainly including anything still failing,
- the copy-paste prompt from the bundle's `README.md` for pointing any agent at it,
- the refresh command: re-run the fetcher with `--resume`, ingest only the new transcripts, rebuild indexes, re-validate.

## Scripts reference

| Script | Purpose |
|---|---|
| `scripts/fetch_transcripts.py` | Enumerate + fetch transcripts. `--method auto\|ytdlp\|api\|supadata`, `--dry-run`, `--resume`, `--limit`, `--since`, `--min-duration` |
| `scripts/init_bundle.py` | Scaffold the bundle, render its docs, copy validators in |
| `scripts/build_indexes.py` | Regenerate every `index.md` from `taxonomy.json` |
| `scripts/lint.py` | OKF conformance: `type` frontmatter, link resolution, index coverage, source/raw parity, orphans |
| `scripts/validate.py` | Citation integrity, thin/duplicate pages, taxonomy drift, leakage, graph health |

All of them take `--bundle` (or honor `$OKF_BUNDLE`) and auto-detect the bundle root when run from inside one. Nothing has a hardcoded path.

## Rules

- **Synthesis, not accretion.** Never one page per video. Each durable idea is one page citing every video that taught it.
- **Quotes are verbatim** at real timestamps. `validate.py` checks them against `raw/`, so fabrication is caught.
- **`raw/` is immutable.** Never hand-edit a transcript, not even to fix ASR errors.
- **Relative markdown links only**, never `[[wikilinks]]`.
- **Say what failed.** If citation integrity lands at 82%, report 82% — do not round up to "validated".
