# channel-to-kb

Turn any YouTube channel into a knowledge base an AI can actually use.

`/channel-to-kb @SomeChannel` fetches every transcript, synthesizes them into a cross-linked wiki of concepts and entities, verifies that every quote really appears in the video it cites, and hands back a folder any coding agent can read with **zero setup** — no database, no embeddings, no API keys.

The output is an [Open Knowledge Format](https://github.com/GoogleCloudPlatform/knowledge-catalog) (OKF v0.1) bundle and a Karpathy-style [LLM wiki](https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f): plain markdown + YAML frontmatter, navigated by index and relative links.

## Install

Copy the skill into either location:

```bash
# available in every project on this machine
cp -r .claude/skills/channel-to-kb ~/.claude/skills/

# or scoped to one project
cp -r .claude/skills/channel-to-kb /path/to/project/.claude/skills/
```

Then, in Claude Code:

```
/channel-to-kb @3blue1brown
```

**Requirements:** Python 3.10+. `uv` is used if present (dependencies are declared inline); otherwise `pip install yt-dlp` and the skill falls back to plain `python`. Everything except the fetcher is stdlib-only.

## What you get

```
<your-channel>-knowledge-base/
├── index.md, SCHEMA.md, README.md, CLAUDE.md, roadmap.md, log.md
├── concepts/      one page per durable idea, synthesizing every video that covers it
├── entities/      tools/ people/ organizations/
├── sources/       one summary page per video
├── raw/           immutable timestamped transcripts + manifest.json
└── scripts/       lint.py, validate.py, build_indexes.py, taxonomy.json
```

The bundle is **self-contained**: it carries its own validators and never depends on this project again. Drop it next to a codebase and point any agent at it.

## Why it is not one page per video

That would be a transcript archive. The valuable knowledge is cross-cutting — a technique taught across 20 videos deserves *one* page that synthesizes all 20 and cites each.

Getting that from parallel agents is the hard part: run them independently and each invents its own page for the same idea; run them sequentially and the build never finishes. The fix is a **canonicalization barrier**: extract wide → freeze the taxonomy once, serially → write wide against the frozen manifest, where no structural decisions remain.

That architecture, and the validation that keeps it honest, is documented in [`docs/METHODOLOGY.md`](docs/METHODOLOGY.md).

## Human checkpoints

The skill stops and asks before anything expensive or irreversible:

| Checkpoint | Why it is yours to decide |
|---|---|
| **Scope** | After a `--dry-run` enumeration, with real counts in hand: all N videos, the recent 25, or since a date |
| **Depth** | Standard build, or deep (adds the gap sweep and answerability QA) |
| **The taxonomy** | Shown *before* the write pass — fixing it now costs minutes, fixing it after costs the whole pass |
| **Notability triage** | Which single-video candidates become pages; rejecting sponsor reads is the point |

## Transcripts

`--method auto` falls through three sources and reports what it tried:

| Method | Key | Notes |
|---|---|---|
| `ytdlp` | none | Most reliable, real durations. The default. |
| `api` | none | pytubefix + youtube-transcript-api. Can be IP-blocked on cloud hosts. |
| `supadata` | `SUPADATA_API_KEY` | Managed, ~1 credit/video, AI fallback for uncaptioned videos. |

Useful flags: `--dry-run` (enumerate without fetching), `--resume` (skip what you have — an interrupted 200-video fetch costs nothing), `--limit`, `--since`, `--min-duration` (filters Shorts, default 180s).

## Validation

Two gates, both re-runnable from any clone of a finished bundle:

```bash
python scripts/lint.py        # type frontmatter, link resolution, index coverage, source/raw parity, orphans
python scripts/validate.py    # citation integrity, thin/duplicate pages, taxonomy drift, leakage, graph health
```

The one that matters most is **citation integrity**: every quote is diffed against the raw transcript at the timestamp it claims. It is the antidote to the biggest risk in an LLM-built knowledge base — confident, fabricated quotes.

## Layout

```
channel-to-kb/
├── .claude/skills/channel-to-kb/   the skill: SKILL.md, scripts/, references/
├── docs/METHODOLOGY.md             the architecture and why each piece exists
└── reference/workflows/            the original subagent orchestrators (optional)
```

`reference/workflows/` holds the eight Claude Code Workflow scripts the method was first built with, generalized. The skill does not need them — it drives the same pipeline conversationally. They are there for anyone who wants to automate the build with fan-out subagents instead. See [`reference/workflows/README.md`](reference/workflows/README.md).

## Provenance

The method was developed while building a knowledge base from [Cole Medin's](https://www.youtube.com/@ColeMedin) channel — 198 videos, ~925k words of transcript, 485 synthesized pages, 99% citation integrity. This project is the generalized tooling; it contains none of that knowledge base's content.
