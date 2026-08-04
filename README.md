# Paper Review Loop

This repository contains two Codex skills and their combined native plugin:

- `top-conference-paper-reviewer` produces evidence-grounded,
  conference-aware reviews and hash-bound `paper-review-bundle/v1` handoffs.
- `paper-review-repairer` repairs verified findings in an isolated workspace,
  plans evidence-blocked experiments without running them, and invokes an
  adaptive re-review.
- `paper-review-loop` packages both skills as one installable Codex plugin.

It reviews PDFs, TeX projects, appendices, figures, tables, experiment data,
logs, and code; verifies current venue rules; runs independent technical,
experimental, novelty, compliance, and presentation audits.

In the default full mode it runs three complete reviewers from the same frozen
review brief, merges equivalent findings by root cause, and sends the merged
result to a separate evidence verifier before producing:

- a conference-style formal review;
- a detailed evidence and compliance audit;
- a P0/P1/P2 revision plan.

Each retained finding distinguishes panel support (`1/3`, `2/3`, or `3/3`)
from evidence confidence and records the verifier verdict. Agreement is treated
as reproducibility, not as a probability that a criticism is true.

## Repository layout

- `top-conference-paper-reviewer/`: skill source, report/checklist references,
  and reproducible evaluation definitions.
- `paper-review-repairer/`: isolated repair protocol, handoff contract,
  validator, and bilingual usage guides.
- `paper-review-loop/`: native plugin manifest, deterministic build script,
  bilingual plugin guide, and live integration evaluations.
- `dist/`: two standalone `.skill` archives plus the combined plugin directory
  and ZIP.
- `top-conference-paper-reviewer/evals/SOURCES.md`: frozen public-paper source
  URLs, versions, hashes, and leakage controls.

Public manuscript PDFs and generated evaluation workspaces are intentionally
not committed. Download the exact revisions listed in `SOURCES.md` before
running the evaluations.

## Modes

- `full` (default): three independent reviewers plus one verifier.
- `quick`: one compressed reviewer plus one verifier; no consensus claim.
- `formal-review-only`: full review process, conference-style output only.
- `offline`: full panel without web search.
- `re-review` with `profile=adaptive`: focused closure and a blind revised-only
  scan, followed by a fresh full 3+1 panel only after the early gate clears.

## Build and use

Build every distributable with Python's standard library:

```bash
python3 paper-review-loop/scripts/build.py
```

See [the English plugin guide](paper-review-loop/README.md) or
[the Chinese plugin guide](paper-review-loop/README.zh-CN.md) for installation,
bundle production, repair, adaptive re-review, validation, and failure
semantics. A passed closure gate is limited to the supplied, hash-bound
materials; it is not a claim that the entire paper is submission-ready.

## Validation

The v2 matched A/B evaluation used TOFU, AutoHall, and Weak Supervision
Performance Evaluation via Partial Identification. The v3 evaluation compares
the three-reviewer workflow directly against the frozen v2 skill using the same
three manuscripts and order-swapped blind LLM judges.

- v3 won TOFU and Weak Supervision; AutoHall was a strict tie because all three
  raw v3 preferences had score gaps below the required 0.5. The 2/3 win target
  therefore passed.
- Evidence accuracy and hallucination control were no lower than v2 on any
  paper, and all 30 deterministic panel/verifier checks passed.
- Fixed expectation pass rates were 89.56% for v3 and 93.27% for v2. That gap
  comes from one TOFU report-level retrieval-date field and is not the blind
  quality signal.
- Recorded active time averaged 3320s for v3 and 1016s for v2 (3.27x). Token
  and tool-call telemetry were unavailable; only one matched run was made per
  paper/configuration.

The installable archive is validated with the current Codex system validator;
development evals, public PDFs, and generated workspaces are excluded.

The final two-Skill integration suite also ran three unmocked workflows:

- the controlled paper passed the full closure gate, including final 3+1
  confirmation;
- TOFU arXiv `2401.06121v1` correctly failed the early gate, preserved all
  protected numeric tokens, produced the missing-equivalence experiment plan,
  and did not start Stage C;
- Wave commit `55ed9e5…` correctly failed the source-only gate after focused
  and blind re-review retained P0/P1 issues. Its fresh-context judge passed all
  dimensions at 5/5 with no fabricated evidence; the later author diff was
  inspected only afterward and did not change the verdict.

All three integration validators passed and every original input tree remained
unchanged. The final static evaluation page is
`paper-review-loop-workspace/iteration-1/review.html`; its without-Skill rows
are explicit capability-absence controls, not invented LLM executions.

See `top-conference-paper-reviewer/evals/JUDGE_RUBRIC.md` for the protocol and
acceptance thresholds.
