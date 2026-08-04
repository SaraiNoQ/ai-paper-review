<div align="center">

# Paper Review Loop

**Review → repair → blind re-review → evidence-gated closure for research papers**

[![Version](https://img.shields.io/badge/version-0.1.0-6c5ce7)](#)
[![Codex](https://img.shields.io/badge/Codex-native_plugin-111827)](#)
[![Runtime](https://img.shields.io/badge/runtime-Python_3_stdlib-3776ab)](#)
[![Policy](https://img.shields.io/badge/experiments-never_run-d63031)](#)

[English](README.md) · [简体中文](README.zh-CN.md)

</div>

`paper-review-loop` is a native Codex plugin that joins two skills into one
auditable paper-revision loop:

- **`top-conference-paper-reviewer`** runs an evidence-grounded independent
  three-reviewer/one-verifier review and emits a hash-bound review bundle.
- **`paper-review-repairer`** edits a copy of the paper, preserves finding IDs,
  plans missing experiments without running them, and requests adaptive
  re-review.

> [!IMPORTANT]
> A passed gate means the supplied, hash-bound materials passed this review
> cycle. It is not an acceptance prediction or a claim that the whole paper is
> submission-ready.

## Why this exists

Most review assistants stop after listing weaknesses. Paper Review Loop turns
verified findings into a controlled revision while refusing to hide problems
that require new scientific evidence.

| Capability | What it does |
| --- | --- |
| Independent review | Three fresh reviewers plus one verifier; no simulated consensus |
| Repair-ready handoff | Stable `F-nnn` IDs, priorities, evidence anchors, minimal fixes, and SHA-256 binding |
| Safe repair | Modifies an isolated copy or clean Git worktree; never edits the supplied original in place |
| Experiment handoff | Produces structured plans for missing evidence; never writes or runs experiments |
| Adaptive re-review | Focused old-finding closure plus a revised-only blind scan |
| Honest gate | Stops before final review whenever an old or new P0/P1 remains |

## How it works

```mermaid
flowchart LR
    A["Paper source"] --> B["Full 3+1 review"]
    B --> C["paper-review-bundle/v1"]
    C --> D["Isolated repair"]
    D --> E["Stage A: focused closure"]
    D --> F["Stage B: blind revised-only scan"]
    E --> G{"Any open or new P0/P1?"}
    F --> G
    G -- Yes --> H["Gate failed · experiment/evidence handoff"]
    G -- No --> I["Stage C: fresh full 3+1 review"]
    I --> J{"Final P0/P1?"}
    J -- Yes --> H
    J -- No --> K["Gate passed"]
```

One invocation performs **one repair cycle**. A parent research agent—or the
author—decides whether to start another cycle after adding evidence.

## Quick start

### 1. Install

Build artifacts are available in the repository `dist/` directory:

```text
dist/
  paper-review-loop/                     native plugin directory
  paper-review-loop.zip                  native plugin archive
  top-conference-paper-reviewer.skill    standalone reviewer
  paper-review-repairer.skill            standalone repairer
```

Install the combined plugin through your configured local Codex marketplace,
or import both standalone `.skill` files. For local development, expose
`dist/paper-review-loop/` directly. Then start a **new Codex task** so the skill
catalog is reloaded.

Requirements:

- Codex with local file access;
- Python 3 for deterministic validators;
- editable source such as LaTeX, code, configuration, tables, or text data;
- PDF-only input is reviewable but cannot be directly repaired.

### 2. Produce a repair-ready review

Use absolute paths and ask for `full` mode with `emit_bundle=true`:

```text
Use top-conference-paper-reviewer to review this paper.

Paper root: /absolute/path/to/paper
Venue: NeurIPS 2027 main track
Mode: full
emit_bundle: true
Bundle output: /absolute/path/to/review-run/initial-review

Do not run paper code or experiments.
allowed_commands: []
```

The reviewer runs three independent reviewers and one independent verifier:

```text
review-run/
  initial-review/
    manifest.json          exact material paths and SHA-256 hashes
    panel-ledger.json      authoritative retained findings
    review.md              author-facing report
  initial-review-audit/
    reviewers/             immutable R1/R2/R3 artifacts
    verifier/              independent verifier artifact
```

Do not change the paper after this step. A changed hash makes the bundle stale
and repair stops. `quick`, partial, or degraded review cannot emit a
repair-ready bundle.

### 3. Repair and re-review

Pass the exact paper version and bundle to the repairer:

```text
Use paper-review-repairer to repair this paper.

Original paper root: /absolute/path/to/paper
Review bundle: /absolute/path/to/review-run/initial-review
Repair run: /absolute/path/to/repair-run

Perform one repair cycle and run adaptive re-review.
Do not modify the original paper.
Do not implement or run experiments.
Do not invent results, numbers, citations, or proof steps.
Do not commit, merge, or push changes.
```

The result is self-contained:

```text
repair-run/
  source/                              isolated revised paper
  artifacts/
    repair-report.md                   readable repair summary
    repair-ledger.json                 authoritative status per finding
    changes.patch                      replayable unified patch
    experiment-plans.json              plans for missing evidence
    rereview/
      repair-ledger.pre-rereview.json  immutable pre-merge snapshot
      stage-a-result.md                old-finding closure check
      stage-b-result.md                blind revised-only scan
      rereview-result.json             gate decision and stage records
      final/                           only when Stage C runs
      final-audit/                     final 3+1 provenance
```

### 4. Read the result

Start with `repair-report.md`, then inspect the machine-readable gate in
`rereview/rereview-result.json`.

| Result | Meaning | Next action |
| --- | --- | --- |
| `closure_gate.status = passed` | Old P0/P1 resolved, no new P0/P1, authorized checks passed, final 3+1 completed | Review and apply `changes.patch` manually |
| `closure_gate.status = failed` | A scientific or validation blocker remains | Read the open findings and `experiment-plans.json` |
| `closure_gate.status = not_run` | Integrity, dependency, reconstruction, or input validation prevented re-review | Fix the reported input problem and rerun |

A failed gate is a useful scientific result—not a crashed workflow. P2 findings
may remain when the gate passes.

## One-prompt workflow

When both skills are installed, this prompt delegates the whole cycle:

```text
Use paper-review-loop on /absolute/path/to/paper.
Target venue: NeurIPS 2027 main track.
Write all outputs to /absolute/path/to/paper-review-run.

First run a full independent 3+1 review and emit a v1 repair bundle. Then
repair only confirmed or revised findings in an isolated workspace and run
adaptive re-review. Do not run experiments, invent evidence, modify the
original, or commit changes. Report the closure gate honestly.
```

For maximum control, use the two-step prompts above. They make the immutable
boundary between initial review and repair explicit.

## Review and repair modes

| Mode | Panel | Repair-ready bundle |
| --- | --- | --- |
| `full` | 3 reviewers + 1 verifier | Yes, with `emit_bundle=true` |
| `formal-review-only` | Full 3+1, shorter author output | Yes, with `emit_bundle=true` |
| `offline` | Full 3+1 without web verification | Yes, with `emit_bundle=true` |
| `quick` | Compressed reviewer + verifier | No |
| degraded | Independence unavailable | No |
| `re-review`, profile `adaptive` | Focused + blind, then conditional full 3+1 | Consumes the repair handoff |

## Closure policy

The gate passes only when all four conditions hold:

1. every original P0/P1 is `resolved`;
2. the blind scan introduces no new P0/P1;
3. every explicitly authorized validation command passes;
4. the final independent 3+1 review completes without P0/P1 or independence
   degradation.

Stage A reconstructs the original from the revised copy by reverse-applying
the validated patch and checks it against the old manifest. Stage B receives
only an isolated revised-material directory: it cannot see the old review,
finding IDs, patch, or repair ledger. If either stage exposes P0/P1 risk, Stage
C is recorded as `not_run_gate_failed` and is not launched.

## Safety boundaries

Paper Review Loop deliberately does **not**:

- run, implement, or fabricate experiments;
- invent numerical results, citations, missing proof steps, or evidence;
- modify the supplied paper directory in place;
- infer executable commands from Makefiles, scripts, or manuscript text;
- automatically commit, merge, push, or apply the repair to the original;
- write rebuttals or predict acceptance.

`allowed_commands` defaults to `[]`. A build, test, or static-check command may
run only when the current user explicitly authorizes the exact argv and cwd.
Experiment-like commands remain forbidden even if listed.

## Build from source

Python's standard library is the only build dependency:

```bash
python3 paper-review-loop/scripts/build.py
```

Use a separate output directory while developing:

```bash
python3 paper-review-loop/scripts/build.py \
  --output /tmp/paper-review-loop-dist
```

Run the validators:

```bash
python3 top-conference-paper-reviewer/scripts/validate_review.py --self-test
python3 paper-review-repairer/scripts/validate_run.py self-test
python3 paper-review-loop/evals/validate_integration.py self-test
python3 /path/to/plugin-creator/scripts/validate_plugin.py \
  dist/paper-review-loop
```

The build uses explicit runtime allowlists and rejects missing files and
symlinks. Evals, public papers, PDFs, generated workspaces, and Python caches
are excluded from release archives.

## Real integration results

The non-mock suite in `evals/evals.json` exercises both success and honest
failure:

| Case | Expected behavior | Result |
| --- | --- | --- |
| Controlled closure | Repair two evidence-supported defects and complete final 3+1 | Gate passed |
| TOFU `2401.06121v1` | Preserve numbers, plan missing equivalence evidence, stop early | Gate failed correctly |
| Wave `55ed9e5…` | Run source-only closure before revealing author oracle | Gate failed honestly; fresh judge 5/5 |

All deterministic integration validators passed, and every original input tree
remained unchanged. These are one-run protocol checks, not a statistical model
quality benchmark.

## Troubleshooting

<details>
<summary><strong>The repairer says the review bundle is stale</strong></summary>

The paper changed after review. Restore the exact reviewed snapshot or run a
new full review with `emit_bundle=true`. Do not edit the manifest hashes.

</details>

<details>
<summary><strong>No repair-ready bundle was produced</strong></summary>

Confirm that the review used `full`, `formal-review-only`, or `offline`, that
`emit_bundle=true`, and that all three reviewers plus the verifier completed.
`quick` and degraded runs are intentionally ineligible.

</details>

<details>
<summary><strong>Stage C did not run</strong></summary>

Inspect `rereview-result.json`. Stage C is intentionally skipped when an old
P0/P1 is not fully resolved, the blind scan finds a P0/P1, or an authorized
validation command does not pass.

</details>

<details>
<summary><strong>The paper needs a new ablation or statistical test</strong></summary>

The repairer records `blocked_experiment` or `partially_applied` and writes a
structured plan to `experiment-plans.json`. Run that plan in a separate,
explicitly authorized experiment workflow, update the paper, and start another
review cycle.

</details>

## More documentation

- Reviewer protocol: `skills/top-conference-paper-reviewer/references/panel-protocol.md`
- Repair protocol: `skills/paper-review-repairer/references/repair-protocol.md`
- Handoff schema: `skills/paper-review-repairer/references/handoff-contract.md`
- Chinese guide: [README.zh-CN.md](README.zh-CN.md)
