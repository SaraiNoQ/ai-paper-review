# AI Paper Review

`top-conference-paper-reviewer` is a Codex skill for evidence-grounded,
conference-aware pre-submission review of AI/ML/NLP papers.

It reviews PDFs, TeX projects, appendices, figures, tables, experiment data,
logs, and code; verifies current venue rules; runs independent technical,
experimental, and novelty audits; and produces:

- a conference-style formal review;
- a detailed evidence and compliance audit;
- a P0/P1/P2 revision plan.

## Repository layout

- `top-conference-paper-reviewer/`: skill source, report/checklist references,
  and reproducible evaluation definitions.
- `dist/top-conference-paper-reviewer.skill`: validated installable archive.
- `top-conference-paper-reviewer/evals/SOURCES.md`: frozen public-paper source
  URLs, versions, hashes, and leakage controls.

Public manuscript PDFs and generated evaluation workspaces are intentionally
not committed. Download the exact revisions listed in `SOURCES.md` before
running the evaluations.

## Validation

The final matched A/B evaluation used TOFU, AutoHall, and Weak Supervision
Performance Evaluation via Partial Identification:

- the skill won all three order-swapped blind comparisons;
- all 18 deterministic checks passed;
- expectation pass rate was 100% with the skill and 40% without it.

See `top-conference-paper-reviewer/evals/JUDGE_RUBRIC.md` for the protocol and
acceptance thresholds.
