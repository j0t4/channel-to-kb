# channel-to-kb

This project is **tooling that builds knowledge bases** — it is not a knowledge base itself. Do not add channel content, transcripts, or synthesized pages here; those belong in the bundles the skill produces, somewhere else on disk.

## Layout

- **`.claude/skills/channel-to-kb/`** — the skill. `SKILL.md` orchestrates; `scripts/` holds the executables; `references/pipeline-guide.md` is the build method; `references/bundle-templates/` are rendered into each new bundle.
- **`docs/METHODOLOGY.md`** — why the pipeline is shaped the way it is.
- **`reference/workflows/`** — the original subagent orchestrators, generalized. Optional, unsupported.

## Rules for changing the scripts

- **Stay portable.** No absolute paths, ever. Every script takes `--bundle`, honors `$OKF_BUNDLE`, and auto-detects the bundle root by walking up from the cwd. This was a real bug in the predecessor project; do not reintroduce it.
- **Stdlib only**, except `fetch_transcripts.py`, whose dependencies are declared inline for `uv run`. A bundle's validators must run on a bare Python install.
- **`lint.py`, `validate.py`, and `build_indexes.py` are copied into every bundle** by `init_bundle.py`. Changing them changes what future bundles ship with, so keep them dependency-free and self-locating.
- **Test against a real bundle before claiming a fix.** Scaffold one into a temp dir with `init_bundle.py`, or run against an existing bundle. Report the actual numbers.
- **Validation checks fail builds, so keep them precise.** A false positive is worse than a missing check — narrow the pattern rather than widening the exception list. (`TODO` is matched case-sensitively for exactly this reason: prose about a "todo app" is not leakage.)

## Verifying a change

```bash
python .claude/skills/channel-to-kb/scripts/init_bundle.py /tmp/testkb --channel @SomeChannel
python .claude/skills/channel-to-kb/scripts/lint.py --bundle /tmp/testkb        # expect 0 errors
python .claude/skills/channel-to-kb/scripts/validate.py --bundle /tmp/testkb    # expect NONE
```

A freshly scaffolded bundle must be lint-clean and validate-clean from birth. If it is not, the templates are wrong.
