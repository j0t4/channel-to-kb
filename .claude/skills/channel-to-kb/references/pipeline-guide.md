# Pipeline Guide: Raw Transcripts to an OKF Knowledge Base

How a directory of `raw/*.md` transcripts becomes a synthesized, cited, cross-linked [Open Knowledge Format](https://github.com/GoogleCloudPlatform/knowledge-catalog) wiki. Read this after the transcripts are fetched; the bundle's own `SCHEMA.md` is the contract every page must obey.

**The architecture: extract wide, canonicalize once, write wide.** Two parallel passes with one serial barrier in the middle.

## Why the barrier exists

The naive build is one page per video. That produces a transcript archive, not a wiki. The valuable knowledge is *cross-cutting*: a core technique might appear in 20 videos. A useful page for it synthesizes all 20.

That creates a hard constraint. Process videos in parallel with independent agents and each one invents its own page for the same idea (`the-loop`, `feedback-loop`, `plan-act-verify`), leaving duplicates with divergent content. Process them sequentially so each agent sees the growing wiki and the build takes forever while later agents drown in context.

The fix: **freeze the taxonomy between the two parallel passes.** Extraction fans out. Canonicalization is serial and decides *what pages exist*. Writing fans out again against a frozen manifest, where no structural decisions remain — so parallelism is safe by construction.

## Phase 1: Extract (parallel, one unit per transcript)

For each `raw/<slug>.md`, read the full transcript and emit **structured JSON only — no prose pages yet** — to `scripts/extractions/<slug>.json`.

Process in batches of ~10 transcripts. For each video: read it, identify the concepts (ideas, techniques, patterns, mental models) and entities (tools, people, organizations) it *substantively teaches*, and capture 1-3 verbatim timestamped quotes per item.

```json
{
  "slug": "<video-slug>",
  "thesis": "one-sentence thesis of the video",
  "summary": "2-3 paragraph synthesized summary (not a transcript dump)",
  "tags": ["3-7 lowercase topic tags"],
  "key_moments": [{"ts": "H:MM:SS", "note": "what happens here"}],
  "concepts": [
    {
      "slug": "kebab-case-id",
      "name": "Display Name",
      "one_liner": "one-sentence definition",
      "tags": ["topic-tags"],
      "quotes": [{"ts": "H:MM:SS", "text": "verbatim quote, <=240 chars"}],
      "related": ["other-slugs"]
    }
  ],
  "entities": [
    {
      "slug": "kebab-case-id",
      "name": "Display Name",
      "subtype": "tool|person|organization",
      "one_liner": "what it is / why it matters here",
      "resource": "canonical URL if clearly known, else omit",
      "quotes": [{"ts": "H:MM:SS", "text": "verbatim quote"}]
    }
  ]
}
```

**Rules that make the later merge work:**
- Use **stable, general slugs** so the same idea across videos collapses later: `context-engineering`, not `engineering-your-context`.
- **Seed convergence.** After the first batch, collect the slugs already used and pass them into every later batch as a "reuse these when a candidate matches" list. This single trick removes most duplicate work at the barrier.
- Only extract what the video **actually teaches substantively** — typically 5-20 concepts and 3-15 entities. Older or off-topic videos legitimately yield fewer.
- Quotes must be **verbatim** from that transcript at real timestamps. They are checked later by `validate.py`, so invented quotes will be caught.
- Skip sponsor reads, one-off tool name-drops, and channel housekeeping.

## Phase 2: Canonicalize (serial, once — the barrier)

Load every extraction JSON and merge into one frozen taxonomy. **Do this exactly once, after all extractions are complete.**

1. **Aggregate.** Group concept candidates by normalized slug across all extractions. For each group collect: slug, name variants, distinct video count, all one-liners, the union of tags, and all quotes tagged with their source video.
2. **Cluster** by dominant tag so the dedup work can be split into manageable groups.
3. **Deduplicate** within each cluster: merge candidates meaning the same thing into one canonical page (`the-loop` + `feedback-loop` + `plan-act-verify` → one page).
4. **Cross-cluster merge:** resolve duplicates that landed in different clusters, canonicalize entity subtypes by majority vote, and keep canonical URLs.
5. **Apply the page-creation threshold.** A concept earns its own page if it appears in **>=2 videos**, or is the subject of **one clearly substantial deep-dive**. Below that bar it is a mention inside a parent page, not a file.
6. **Assign a theme** to every surviving page. These drive the indexes.
7. **Freeze** two files:
   - `scripts/manifest.json` — every canonical page with its description, related slugs, source videos, and per-video quotes.
   - `scripts/taxonomy.json` — `{"concept_themes": [["Theme", ["slug", ...]], ...], "tool_themes": [...], "source_clusters": [...]}`.

Expect roughly **4x compression** here (hundreds of candidates → a taxonomy a fraction the size). That compression *is* the synthesis. If you are not compressing, you are building an archive.

**The manifest is the contract.** After this step no structural decisions remain — writers execute against it and never invent or merge pages.

## Phase 3: Write (parallel, batches of ~7 pages)

Precompute a `slug_index.json` mapping every slug to its relative path from each directory, and hand it to the writers. Resolving links through a precomputed index eliminates broken links **by construction** rather than catching them in review.

Every page needs YAML frontmatter with a non-empty `type` (the one hard OKF rule). Full schemas are in the bundle's `SCHEMA.md` §4.

### 3a. Source pages (`sources/<slug>.md`) — one per video

Frontmatter per SCHEMA §4, including `youtube_id`, `url`, `published`, `duration`, and `raw: "../raw/<slug>.md"`. Body: the 2-3 paragraph synthesized summary, then `## Concepts covered` (links), `## Entities` (links), `## Key moments` (timestamped), `## Transcript` (link to raw).

### 3b. Concept pages (`concepts/<slug>.md`)

Each synthesizes **every** video that discusses the concept. Open by *defining* the concept, anchored to a verbatim timestamped quote. Then typed-edge sections (`## Prerequisites`, `## Builds on`, `## Contrasts with`, `## Implemented by`, `## Tools`, `## Related`). Target **250-600 words** of synthesis and link liberally.

End every page with the mandatory `## Sources`:

```markdown
## Sources

- [Video Title](../sources/video-slug.md) - "[H:MM:SS] verbatim quote from the video"
- [Another Video](../sources/another-slug.md) - "[H:MM:SS] another quote"
```

`validate.py` parses exactly this shape to verify citations, so keep the format literal: a link to `../sources/<slug>.md`, then ` - `, then the quote in double quotes opening with `[H:MM:SS]`.

### 3c. Entity pages (`entities/{tools,people,organizations}/<slug>.md`)

What it is and how it is used in this channel's context. Typed edges: `## Realizes`, `## Contrasts with`, `## Works with`, `## Related`. Mandatory `## Sources`.

### Linking rules (critical)

- All links are **relative markdown paths**: `[Name](../concepts/slug.md)`, `[Name](../entities/tools/slug.md)`.
- **Never `[[wikilinks]]`** — OKF requires standard markdown links.
- **Bidirectional:** if A links to B, B links back to A.
- The **section heading types the edge**, since OKF links carry no type themselves.

## Phase 4: Polish

Two sweeps that materially raise quality:

- **ASR normalization.** Auto-captions garble proper nouns ("Enthropic", "Lang graph", "pantic"). Build a glossary of the channel's recurring names and sweep every *authored* page, correcting them while preserving quote meaning and timestamps exactly. **Leave `raw/` untouched** — verbatim provenance must stay auditable, and `validate.py` checks quotes against it.
- **Typed relationships.** Rewrite bare `## Related` lists into typed subheadings with a one-line description per link.

## Phase 5: Index

```bash
python scripts/build_indexes.py --bundle <bundle>
```

Regenerates every `index.md` from `taxonomy.json` + page frontmatter. Anything on disk but missing from the taxonomy lands under "Other", so nothing is silently dropped.

Then **hand-write the root `index.md`**: the coverage banner (video count, date range, page counts) and the *Themes* section, where each theme lists the 4-8 hub concepts an agent should enter through. The root index is what an agent reads to decide where to go — it is the product, so invest in it rather than leaving it generated.

## Phase 6: Validate

```bash
python scripts/lint.py --bundle <bundle>        # must be 0 errors
python scripts/validate.py --bundle <bundle>    # citations, thin pages, leakage, graph
```

Fix everything and re-run until clean. The check that matters most is **citation integrity**: it extracts every quote and diffs it against the raw transcript at the claimed timestamp. This is the antidote to the biggest risk in an LLM-built knowledge base — confident, fabricated quotes. Aim for >=95% verified; investigate anything below.

`lint.py` catches structure. `validate.py` catches substance. Neither catches whether the wiki is *useful* — that is the next phase.

## Phase 7: Gap sweep (what makes it complete)

Precision and recall are different questions, and only the second one finds missing pages.

1. **Recall test.** Sample videos, extract their core ideas independently, and check whether each durable idea has a page. A first build typically lands near 85-90%.
2. **Gap detect.** Scan every video for durable ideas with no covering page; canonicalize the mentions into a deduped add-list.
3. **Notability triage — do not skip this.** Rubric-score every single-video candidate KEEP/DROP *before* writing anything. Sponsor reads and micro-tools nobody will ask about must be dropped: **thin pages about unimportant things actively degrade a knowledge base.** More pages is not better; more *answerable questions* is better.
4. **Gap fill.** Write the approved pages with cited quotes, and wire reciprocal backlinks from existing related pages so nothing lands orphaned.

## Phase 8: Answerability QA

Write ~30 real questions the bundle should answer and ~10 **traps** — questions that are out of scope or contain a false premise ("What did they say about <thing never discussed>?"). Answer each by navigating the bundle, then judge the answers against the pages actually cited.

A knowledge base that answers the traps is worse than useless. **All traps must be declined.** If a realistic in-scope question is not answerable by navigation, that is a bug in the index or the linking — fix the structure, not just the page.

## Batching for large channels

For 50+ videos, work in stages and save state between sessions:

| Stage | Batch size | Notes |
|---|---|---|
| Extract | 10-15 videos | Resumable; skip slugs that already have an extraction JSON |
| Canonicalize | once | Never partially — it needs every extraction to dedup correctly |
| Write | 7-10 pages | Resumable; skip pages that already exist |
| Gap sweep | 20-25 videos | After the first full validation pass |

Persist `scripts/extractions/`, `scripts/manifest.json`, and `scripts/taxonomy.json` between sessions — they are the resume points.

## Lessons worth keeping

1. **Put the barrier where the duplication risk is.** Everything else fans out; only canonicalization is serial.
2. **Separate structure from prose.** Agents that decide *what pages exist* should not also write them.
3. **Precompute link targets.** Prevention beats detection for broken links.
4. **Test recall, not just precision.** "Is anything missing?" finds far more than "is this right?"
5. **Curate the gap list.** Reject the noise before writing it.
6. **Keep the raw layer immutable.** Polished pages plus verbatim transcripts gets you readable *and* auditable.
