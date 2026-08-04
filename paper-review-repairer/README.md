# Paper Review Repairer

[简体中文](README.zh-CN.md)

`paper-review-repairer` is a Codex skill that turns a verified paper review
into a controlled revision cycle:

```text
verified review bundle
  → isolated repair workspace
  → evidence-grounded edits
  → experiment handoffs for missing evidence
  → adaptive re-review
  → machine-checked closure gate
```

It is designed as one component of a larger autonomous research agent. It
does not try to make every criticism disappear. It repairs findings that are
supported by existing evidence, stops when new scientific evidence is needed,
and asks `top-conference-paper-reviewer` to verify the revision independently.

## What it does

- Repairs verified findings in LaTeX, code, configuration, tables, and data.
- Preserves stable finding IDs from the original review.
- Works in an isolated copy or Git worktree; it never edits the supplied paper
  root in place.
- Recomputes deterministic values from supplied data rather than guessing.
- Produces a structured experiment plan when a finding needs new experiments.
- Resolves exact build/test/static-check requests; the host runs one only after
  separate current-user or parent-agent authorization.
- Checks whether old P0/P1 findings are resolved and whether new P0/P1
  findings appeared.
- Produces both human-readable and machine-readable artifacts.

## What it does not do

- It does not generate the initial paper review.
- It does not run or implement new experiments.
- It does not invent results, citations, theorem steps, or missing evidence.
- It does not edit a rendered PDF when editable source is unavailable.
- It does not write rebuttals or perform ordinary copyediting without a review
  bundle.
- It does not commit, merge, push, or delete the repair worktree.
- It does not output an acceptance probability.

## Adaptive integration

`paper-review-repairer` and `top-conference-paper-reviewer` use the versioned
handoff in
[`references/handoff-contract.md`](references/handoff-contract.md). The
reviewer writes `rereview/rereview-result.json`; it never edits the repair
ledger. The repairer validates that result against the current bundle,
pre-merge ledger, patch, and revised-file hashes, then atomically merges only
its `rereview` object.

The validator is an integrity checker, not an execution sandbox or a signed
attestation service. It checks files, hashes, schemas, command records, and gate
invariants; the Codex host must enforce process permissions, and the reviewer
must enforce fresh-context independence.

## Requirements

- Codex with local file access.
- Python 3; the runtime validator uses only the standard library.
- `top-conference-paper-reviewer` for adaptive re-review.
- Fresh-context subagents for the blind scan and final review panel.
- Git is optional.
- Web access is optional unless a citation must be verified against a primary
  source.

Supported editable inputs in the first version are UTF-8 LaTeX, source code,
configuration files, tables, and text data. Binary artifacts remain unchanged.
A PDF-only bundle can be inspected, but its findings cannot be applied directly.

## Installation

From this repository, import the packaged skill through the Codex skill
installation flow:

```text
dist/paper-review-repairer.skill
```

For local development, point Codex at the source directory:

```text
paper-review-repairer/
```

Install or expose `top-conference-paper-reviewer` in the same Codex runtime.
The repairer deliberately does not embed a second copy of the review logic.

## Required input

Every run needs two paths:

1. `paper_root`: the exact editable paper version that was reviewed.
2. `review_bundle`: a directory containing the verified review handoff.

An optional third path, `repair_workspace`, selects where the isolated run is
created.

### Paper project

A paper project may look like:

```text
paper/
  main.tex
  sections/
    method.tex
    experiments.tex
  references.bib
  src/
    metrics.py
  configs/
    main.yaml
  tables/
    results.csv
```

Every file the repairer may inspect or modify must appear in the review
bundle's material manifest. Missing includes or dependencies are blockers, not
permission to inspect neighboring projects.

### Review bundle

```text
review-bundle/
  manifest.json
  review.md
  panel-ledger.json
```

`review.md` is the author-facing review. `panel-ledger.json` is the verified
finding source of truth. `manifest.json` binds both files to the exact reviewed
paper bytes.

Minimal `manifest.json`:

```json
{
  "schema_version": "paper-review-bundle/v1",
  "review_run_id": "RVW-20260801-001",
  "created_at": "2026-08-01T00:00:00Z",
  "mode": "full",
  "venue": {
    "name": "NeurIPS",
    "year": 2027,
    "track": "main",
    "search_cutoff": "2027-05-15"
  },
  "paper": {
    "root_name": "paper",
    "artifacts": [
      {
        "path": "main.tex",
        "sha256": "<64 lowercase hex characters>",
        "role": "main_tex",
        "editable": true
      }
    ]
  },
  "review": {
    "path": "review.md",
    "sha256": "<64 lowercase hex characters>"
  },
  "ledger": {
    "path": "panel-ledger.json",
    "sha256": "<64 lowercase hex characters>"
  },
  "allowed_commands": []
}
```

The directory must contain exactly those three files. Initial bundle mode is
`full`, `formal-review-only`, or `offline`; quick/degraded output cannot enter
the repair loop. The ledger must carry complete 3+1 provenance: ordered
R1/R2/R3 runs plus a verifier, four distinct artifact paths, one prompt hash,
exact verifier decisions, and report counts consistent with the ledger.
It also requires a canonical ledger-derived line such as
`Priority projection: P0=[F-001,F-002]; P1=[F-003]; P2=[]`. Full, offline,
and re-review reports have separate P0/P1/P2 Markdown sections with exactly
the corresponding IDs; formal-review-only requires the projection alone.

Every retained finding in `panel-ledger.json` needs at least:

```json
{
  "id": "F-001",
  "revision_priority": "P0",
  "severity": "major",
  "status": "unsupported_or_overstated_claim",
  "evidence_confidence": "high",
  "verifier_verdict": "confirmed",
  "evidence_anchors": ["main.tex:42"],
  "affected_claim": "C-01",
  "issue": "The claim exceeds the evaluated scope.",
  "why_it_matters": "The central conclusion is not supported.",
  "minimal_fix": "Restrict the claim to the evaluated setting."
}
```

Only `confirmed` and fully verifier-corrected `revised` findings are repaired.
The complete schemas are in
[`references/handoff-contract.md`](references/handoff-contract.md).

## Optional command requests

The skill never discovers project commands by itself. An exact argument vector
may be listed in `manifest.json` when compilation or testing might be useful:

```json
{
  "id": "latex-build",
  "kind": "build",
  "argv": ["latexmk", "-pdf", "-interaction=nonstopmode", "main.tex"],
  "cwd": ".",
  "timeout_seconds": 300
}
```

Allowed kinds are `build`, `test`, and `static_check`. Because a review bundle
is untrusted, listing a command is a request, not authorization. The current
user or parent invocation must separately authorize the exact `argv` and
`cwd`; the host then runs that vector without a shell. Shell interpreters,
inline interpreter commands, and experiment jobs remain outside the supported
boundary even if they appear in the manifest.

## Quick start

After installing both skills, give Codex the paths and the desired scope:

```text
Use paper-review-repairer to repair all verified findings in this review.

Paper root:
/absolute/path/to/paper

Review bundle:
/absolute/path/to/review-bundle

Repair workspace:
/absolute/path/to/repair-workspace

Treat manifest commands as requests; run only an exact vector I separately
authorize in this invocation. Do not run or implement new experiments. After
editing, invoke top-conference-paper-reviewer in adaptive
re-review mode and return the closure gate plus artifact paths.
```

Chinese prompts work equally well:

```text
请使用 paper-review-repairer，根据 review bundle 修复全部已验证 finding。
在独立工作区修改，不要运行或实现新实验。修改后调用
top-conference-paper-reviewer 的 adaptive re-review，并返回 closure gate、
未解决问题和全部产物路径。
```

## Execution workflow

### 1. Validate and freeze

The skill validates paths, hashes, finding IDs, priorities, verifier verdicts,
and required fields. A hash mismatch means that the review belongs to a
different draft; no repair is attempted.

### 2. Create an isolated workspace

- A clean Git repository uses a new
  `codex/paper-repair-<run-id>` worktree.
- A non-Git project uses a manifest-scoped copy.
- A dirty Git repository stops before editing. Supply a clean snapshot or an
  existing isolated copy.

The original paper root is checked again after the repair to prove it was not
modified.

### 3. Classify each finding

Every retained input finding receives exactly one repair row:

| Repair status | Meaning |
|---|---|
| `applied` | The complete source-grounded repair was made. |
| `partially_applied` | A safe edit was made, but material risk remains. |
| `blocked_experiment` | New empirical evidence is required. |
| `blocked_evidence` | Required evidence or an author decision is unavailable. |
| `not_applicable` | Inspection proves the finding does not apply to the frozen source. |

An `applied` edit is not yet a resolved finding. Resolution is decided by
re-review.

### 4. Apply the smallest supported change

The repairer reopens all evidence anchors, searches affected statements or
callers, groups shared root causes, and modifies only the necessary files. It
also checks captions, appendix summaries, abstract/conclusion restatements, and
cross-model or cross-dataset generalizations that depend on the same evidence.
It preserves unrelated prose, comments, data, formatting, and code.

Typical automatic repairs include:

- narrowing an overstated claim to the demonstrated scope;
- adding an existing seed, limitation, or implementation disclosure;
- correcting deterministic arithmetic, units, symbols, labels, or captions;
- aligning code/configuration with the described method;
- adding a verified primary citation;
- fixing table or figure generation without inventing measurements.

### 5. Hand experiment findings off

If a finding needs new training, evaluation, annotation, data collection, or
an ablation, the paper is not changed to pretend that the evidence exists.
Instead, `experiment-plans.json` records:

- objective and falsifiable hypothesis;
- datasets, baselines, controls, and metrics;
- seeds and statistical treatment;
- minimum decisive design;
- required logs, tables, and other artifacts;
- rules for updating the paper under each possible outcome.

The plan contains no predicted value presented as an observed result,
including inside nested metadata or provenance objects.
Experiment-plan objects accept only the documented contract fields.
For similarity or no-effect claims, it must use an equivalence margin/test or
interval-based rule rather than treating a non-significant difference as proof
of equality; it also records effect sizes, multiplicity handling, and a
seed/sample-size rationale.

### 6. Run adaptive re-review

Re-review has three stages:

1. A focused verifier checks every old finding against the original and
   revised source.
2. A fresh-context blind reviewer sees only the revised paper and searches for
   newly introduced or previously missed issues.
3. If no old or new P0/P1 remains, the reviewer skill runs its full
   three-reviewer panel and independent verifier.

Stage A never reads a neighboring source checkout. It reconstructs the frozen
original only under `artifacts/rereview/stage-a-input/original/` by copying the
revised-only materials, reverse-applying the validated patch, and verifying
the prior manifest hashes. Reconstruction failure makes the gate `not_run`.

Stages 1 and 2 run in separate fresh contexts; the blind reviewer receives
only an isolated revised-paper view. The reviewer serializes the complete
outcome to `rereview-result.json`. The repairer validates all bindings and
gate invariants before atomically merging the result into its ledger.

Old findings keep their IDs. A rediscovered root cause is recorded in
`blind_scan.matched_findings`; a matched old P0/P1 blocks Stage C. A genuinely
new root cause receives the next consecutive `F-nnn`, and Stage-C-only IDs
continue after all old and Stage-B IDs.
New findings require a dimension, counter-evidence check, resolvable locators,
and cannot combine Fatal/Major severity with low evidence confidence.

Before merging, the repairer creates the exact-byte, never-overwritten
`rereview/repair-ledger.pre-rereview.json` snapshot, revalidates every binding,
and atomically changes only `repair-ledger.json.rereview`.

Focused closure verdicts are:

| Verdict | Meaning |
|---|---|
| `resolved` | The root cause and decision risk are removed. |
| `partially_resolved` | The revision helps, but material risk remains. |
| `unresolved` | The issue remains or the repair missed its root cause. |
| `unverifiable` | The supplied evidence cannot establish closure. |

### 7. Enforce the closure gate

| Gate | Meaning |
|---|---|
| `passed` | All old P0/P1 findings are resolved, no matched/new P0/P1 exists, every approved check passed, and the final full review completed. |
| `failed` | An old/new P0/P1 remains or an approved check failed or was not run. |
| `not_run` | The reviewer dependency, isolation, or full independent verification was unavailable. |

P2 findings may remain without blocking the gate.

## Output

```text
<repair-run>/
  source/
  artifacts/
    repair-report.md
    repair-ledger.json
    experiment-plans.json
    changes.patch
    rereview/
```

- `source/` is the repaired copy or worktree.
- `repair-report.md` is the concise author-facing result.
- `repair-ledger.json` is the machine-readable source of truth.
- `experiment-plans.json` is the handoff to a future experiment-execution
  skill.
- `changes.patch` is a UTF-8 unified diff containing only declared source
  changes; validation applies every hunk and requires an exact byte match with
  `source/`. Binary-file edits are not supported.
- `rereview/` contains focused, blind, and optional final full-review
  artifacts. `rereview-result.json` is the reviewer-owned result consumed by
  the repairer.

The final Codex response reports the workspace path, gate, resolved and
blocked finding IDs, new finding IDs, experiment plan IDs, validation status,
and artifact paths.

## Validator CLI

Validate an input bundle before editing:

```bash
python3 scripts/validate_run.py bundle \
  --bundle /absolute/path/to/review-bundle \
  --paper-root /absolute/path/to/paper
```

Resolve one manifest command request without executing it:

```bash
python3 scripts/validate_run.py resolve-command \
  --bundle /absolute/path/to/review-bundle \
  --paper-root /absolute/path/to/repair-run/source \
  --id latex-build
```

Compare the printed `argv` and `cwd` with the current explicit authorization,
then use the host's sandboxed process tool to run that exact vector. The
validator intentionally has no command-execution subcommand.

Before ledger merge, validate the fixed reviewer output path:

```bash
python3 scripts/validate_run.py validate-rereview-result \
  --bundle /absolute/path/to/review-bundle \
  --paper-root /absolute/path/to/original-paper \
  --run-dir /absolute/path/to/repair-run
```

Then let the repairer atomically merge the validated result. Do not edit the
ledger by hand:

```bash
python3 scripts/validate_run.py merge-rereview-result \
  --bundle /absolute/path/to/review-bundle \
  --paper-root /absolute/path/to/original-paper \
  --run-dir /absolute/path/to/repair-run
```

Finally, validate the completed repair run and prove the original is
unchanged:

```bash
python3 scripts/validate_run.py run \
  --bundle /absolute/path/to/review-bundle \
  --paper-root /absolute/path/to/original-paper \
  --run-dir /absolute/path/to/repair-run
```

Run the validator's deterministic self-check:

```bash
python3 scripts/validate_run.py self-test
```

Successful validation prints `OK` and exits with code `0`. Invalid input or a
failed run validation exits non-zero and prints precise errors to stderr.

## Troubleshooting

### The bundle is stale

One or more paper hashes differ from `manifest.json`. Regenerate the review
bundle for the current draft. Do not update only the hashes, because that would
attach old findings to unreviewed content.

### The Git repository is dirty

Create a clean snapshot or supply an already isolated repair copy. The skill
will not commit the user's uncommitted work automatically.

### The re-review result is rejected

Keep the result file for diagnosis. Regenerate it from the exact current
repair workspace when a run ID, source-manifest hash, revised-file hash, stage
schema, final bundle, or closure invariant does not match. Never copy rejected
verdicts into `repair-ledger.json` manually.

### The closure gate failed

Read `gate_reasons`, focused closure verdicts, new blind-scan findings, and
command results in `repair-ledger.json`. A future parent agent may invoke one
more repair cycle with the new verified review bundle.

### A finding needs an experiment

Do not edit results or mark the finding resolved. Send the corresponding entry
from `experiment-plans.json` to a separate experiment-execution skill, then
review the produced evidence before running this repair skill again.

### The validator rejects a completed run

Fix metadata only when the underlying source and evidence are already correct.
Never change scientific content solely to satisfy the schema.

## Using it from a parent autonomous-research agent

A parent agent should treat the skill as a single-cycle component:

1. Obtain a verified review bundle from `top-conference-paper-reviewer`.
2. Invoke `paper-review-repairer` once.
3. If the gate is `passed`, continue to the next research workflow stage.
4. If the gate is `failed` because of an experiment plan, invoke a separate
   experiment-execution skill.
5. If the gate is `failed` for a repairable new finding, invoke the repairer
   again with the new review bundle.
6. Stop on `not_run` until the missing dependency or isolation is restored.

Do not let the parent agent convert `blocked_experiment` into `applied` without
new inspectable evidence.

## Development and evaluation

The source checkout includes three synthetic fixtures covering:

- a fully repairable LaTeX review;
- an experiment-dependent P0 that must remain blocked;
- a blind re-review that discovers a new P1.

Run the core checks with:

```bash
python3 scripts/validate_run.py self-test
python3 scripts/validate_run.py bundle \
  --bundle evals/files/textual-fix/bundle \
  --paper-root evals/files/textual-fix/paper
```

The initial A/B evaluation passed 16/16 assertions with the skill and 14/16
without it. The discriminating case was the experiment boundary: the skill
kept the manuscript unchanged and produced an experiment handoff, while the
baseline rewrote a central attribution.

A second, fresh-context blind evaluation used three public real-paper sources:
an author-corrected wave-modulation formula, TOFU's metric-control discussion,
and AutoHall's appendix cross-references/accessibility. With one run per
configuration, the skill passed 15/15 predeclared assertions and the no-skill
baseline passed 11/15. Open-ended judging then found one residual TOFU
cross-model claim not covered by the original rubric. After adding dependent-
claim consistency and equivalence-statistics rules, a blind before/after
regression improved from 4/6 to 6/6. Time/token telemetry was unavailable and
is not estimated. Real manuscript sources and evaluation workspaces are not
included in the installable package.

Source provenance: [wave-modulation repository](https://github.com/wavesgroup/wave-modulation-paper),
[TOFU v1](https://arxiv.org/abs/2401.06121v1), and
[AutoHall v1](https://arxiv.org/abs/2310.00259v1).

## Repository layout

```text
paper-review-repairer/
  SKILL.md
  README.md
  README.zh-CN.md
  references/
    handoff-contract.md
    repair-protocol.md
  scripts/
    validate_run.py
  evals/
    evals.json
    files/
```

The packaged `.skill` archive excludes `evals/` but includes the runtime
instructions, references, validator, and these READMEs.

## Design principle

The skill optimizes for the smallest evidence-grounded repair, not the largest
amount of generated text. An unresolved scientific question is a valid output;
fabricated closure is not.
