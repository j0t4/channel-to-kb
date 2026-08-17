# Methodology

How a pile of video transcripts becomes a knowledge base that answers questions with citations — and, just as important, declines the questions it cannot answer.

This is the reasoning behind the pipeline. The executable steps live in [`../.claude/skills/channel-to-kb/references/pipeline-guide.md`](../.claude/skills/channel-to-kb/references/pipeline-guide.md); the contract each page obeys is written into every bundle as its own `SCHEMA.md`.

## The core problem: synthesis, not accretion

The naive build is one page per video. That produces a transcript archive, not a wiki.

The knowledge worth having is **cross-cutting**. A channel's core technique might appear in twenty videos, each adding a caveat, a refinement, or a change of mind. The useful page for that technique synthesizes all twenty and cites each one. The useless version is twenty summaries that each mention it in passing.

So the unit of knowledge is **the idea, not the video**. A video's own page is a summary and a provenance record — not where the knowledge lives.

## The constraint that shapes everything

Synthesis across videos fights with parallelism.

- Process transcripts **in parallel** with independent agents, and each one invents its own name for the same idea (`core-loop`, `the-core-loop`, `plan-act-verify`). You get duplicates with divergent content and no way to merge them cleanly afterward.
- Process them **sequentially** so each agent sees the growing wiki, and the build takes forever while later agents drown in a context window full of everything written so far.

Neither is acceptable at 100+ videos. The resolution is to notice that these are two *different kinds of work*:

1. Deciding **what pages exist** — inherently global, must see everything at once.
2. Writing **what a page says** — inherently local, needs only one page's sources.

Only the first genuinely resists parallelism. So put a barrier between them.

## The architecture: extract wide → canonicalize once → write wide

```
[1] SOURCE        transcripts -> raw/*.md (immutable, timestamped)
        |
[2] EXTRACT       one unit per transcript, parallel
        |         -> candidate concepts/entities + timestamped quotes (JSON, no prose)
        |
[3] CANONICALIZE  aggregate -> cluster -> dedup -> cross-merge
        |         -> FROZEN manifest.json + taxonomy.json   (the contract)
        |
[4] WRITE         parallel against the frozen manifest -> pages, cross-linked
        |
[5] POLISH        ASR proper-noun normalization + typed relationship sections
        |
[6] VALIDATE      lint + citation integrity + leakage + graph health
        |
[7] GAP SWEEP     detect uncovered ideas -> notability triage -> fill
        |
[8] QA            real questions + traps, answered by navigation, then judged
```

Phase 3 is the only serial step, and it is where every duplication risk is concentrated. Once the manifest is frozen, parallelism is safe **by construction** — writers cannot diverge because they make no structural decisions at all.

Expect roughly **4x compression** at the barrier: hundreds of raw candidates collapse into a taxonomy a fraction the size. That compression *is* the synthesis. If you are not compressing, you are building an archive with extra steps.

## Why each phase is shaped the way it is

**Extract emits JSON, never prose.** An agent that writes a page while deciding whether the page should exist will do both worse. Separating structure from prose removes a whole class of divergence bugs.

**Seed the extractors.** Feed slugs already in use into later batches as "reuse these when a candidate matches." Independent agents then converge on the same names without coordination. This one trick removes most of the work at the barrier.

**Precompute link targets.** Hand writers a resolved index of every slug's relative path. Broken links become impossible rather than something you catch in review. Prevention beats detection.

**Keep the raw layer immutable.** Polish the synthesized pages — auto-captions garble proper nouns relentlessly — but never touch `raw/`. You get readable pages *and* auditable provenance, and the citation checker has ground truth to diff against.

**Triage the gap list.** A coverage sweep will propose more pages than it should, including sponsor reads and micro-tools nobody will ever ask about. Reject them. **Thin pages about unimportant things actively degrade a knowledge base**: they dilute the index an agent navigates by, and they make the wiki look like it covers things it does not. More pages is not better; more *answerable questions* is better.

## Validation: how you know it works

Structure and substance fail differently, so they need different checks.

| Check | What it proves |
|---|---|
| `lint.py` | Conformance: every page has a `type`, every link resolves, every page is indexed, sources and raw agree, nothing is orphaned |
| `validate.py` — structure | Frontmatter completeness, thin pages, duplicate titles, taxonomy drift |
| `validate.py` — **citations** | Every quote really appears in the transcript it cites, near the timestamp it claims |
| `validate.py` — leakage | No agent scaffolding ("as an AI language model", `TODO`) leaked into a page |
| `validate.py` — graph | Inbound-link distribution; orphans and hubs |
| Recall test | Do the videos' core ideas actually *have* pages? |
| Answerability QA | Can real questions be answered by navigation — and are traps declined? |

Two of these deserve emphasis, because they catch what nothing else does.

**Citation integrity** is the antidote to the biggest risk in an LLM-built knowledge base: confident, fabricated quotes. A page that cites a timestamp that says something else is worse than a page with no citation, because it manufactures trust. Extracting every quote and diffing it against the transcript at its claimed timestamp makes provenance a fact rather than a promise. Aim for >=95%.

**Adversarial QA** tests the opposite failure. Include ~10 questions that are out of scope or built on a false premise — plausible enough that a sloppy knowledge base would confabulate an answer. A knowledge base that answers those is worse than useless. All of them must be declined.

**Test recall, not just precision.** "Is this page right?" and "is anything missing?" are different questions, and only the second one finds the ideas that never got a page. On a first full build, expect to be near 85-90% and to close the rest with a dedicated sweep.

## Lessons worth stealing

1. **Put the barrier where the duplication risk is.** Everything else fans out; only canonicalization is serial.
2. **Separate structure from prose.** Freezing the manifest first eliminates divergence by construction.
3. **Precompute link targets** rather than validating links afterward.
4. **Test recall, not just precision.** The second question finds far more than the first.
5. **Curate the gap list.** Reject the noise before writing it, not after.
6. **Keep the raw layer immutable.** Readable *and* auditable is achievable; pick both.
7. **Make the root index the product.** It is what an agent reads to decide where to go. Generated indexes are inventory; the root index is navigation, and it is worth hand-writing.

## Origin

This method was developed building a knowledge base from a 198-video channel (~925k words of transcript → 485 synthesized pages, 2,567 quotes at 99% verified citation integrity, 0 lint errors, all adversarial traps declined). The numbers are not the point; the shape of the pipeline is, and it holds at 20 videos as well as at 200.
