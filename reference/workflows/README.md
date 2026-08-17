# Reference workflows (optional)

The eight [Claude Code Workflow](https://claude.com/claude-code) scripts the method was first built with — JavaScript that fans out subagents with real control flow. The original run was roughly 700 agent invocations across these eight files.

**You do not need these.** The `/channel-to-kb` skill drives the same pipeline conversationally, with human checkpoints, and is the supported path. These are here for two reasons: they document the method precisely enough to reproduce, and they are the starting point if you want to automate a large build with fan-out subagents instead of a conversation.

They are a **reference implementation, not a turnkey CLI**. They assume the bundle layout from `SCHEMA.md`, they are generalized rather than parameterized (see below), and they were written for one channel before being stripped of its specifics.

## Run order

| Script | Phase | What it does |
|---|---|---|
| `01-extract-canonicalize.mjs` | Extract + Canonicalize | One agent per transcript mines candidates with timestamped quotes; then aggregate, cluster, dedup per cluster, and cross-merge into the frozen `manifest.json` + `taxonomy.json` |
| `02-write-pages.mjs` | Write | Splits the manifest into per-page specs plus a precomputed relative-link index, then writes all pages in parallel |
| `03-polish.mjs` | Polish | Normalizes ASR proper-noun errors across authored pages; rewrites entity `## Related` into typed subheadings |
| `04-qa-answerability.mjs` | Validate | Answers real + trap questions by navigating the bundle, then independently judges each answer |
| `05-recall-coverage.mjs` | Validate | Samples videos, extracts core ideas, checks whether each has a page |
| `06-gap-detect.mjs` | Gap sweep | Scans every video for durable ideas lacking a page; canonicalizes into an add-list |
| `07-notability-triage.mjs` | Gap sweep | Rubric-scores single-video candidates KEEP/DROP so sponsor reads never become pages |
| `08-gap-fill.mjs` | Gap sweep | Writes the approved pages with cited quotes and wires reciprocal backlinks |

## What you must fill in

Channel-specific content was removed. Before running, supply:

| File | Fill in |
|---|---|
| all | `CHANNEL` — the display name used in prompts (or pass `args.channel`) |
| `01`, `06` | `N` — the transcript count (or pass `args.count`) |
| `01` | `POC` — canonical slugs to seed convergence. Empty on a cold build; refill from a first batch before running the rest. This is the highest-leverage knob in the whole pipeline. |
| `03` | `GLOSSARY` — the proper nouns this channel repeats, and the specific ways auto-captions mangle them. Harvest candidates by grepping `raw/` for near-misses of names you know. |
| `03` | `N_AUTHORED`, `N_ENTITIES` — page counts to sweep |
| `04` | `QUESTIONS` — ~30 answerable + ~10 traps. The traps are the point. |

Every script takes the bundle path as `args.bundle`, falling back to `$OKF_BUNDLE` and then the working directory.

## A note on the shape of these files

They use top-level `return` and rely on injected globals (`args`, `log`, `phase`, `agent`, `parallel`), because the Workflow runtime evaluates them as function bodies rather than as ES modules. `node --check` will report `Illegal return statement` on all eight — that is expected and not a defect.
