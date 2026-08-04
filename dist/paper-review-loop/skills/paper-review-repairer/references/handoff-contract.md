# Reviewer–Repairer Handoff Contract

All JSON is UTF-8, uses relative POSIX paths inside its declared root, and is
serialized with stable finding IDs. Unknown extra fields are allowed for
forward compatibility, except experiment-plan objects use the exact field set
defined below. Required fields and enum values are strict.
At any nesting depth, experiment-plan keys named like `results`, `observed_*`,
`measured_*`, `actual_*`, or `achieved_*` are forbidden because a planning
handoff cannot contain claimed observations.

## 1. Input review bundle

The bundle directory contains:

```text
review-bundle/
  manifest.json
  review.md
  panel-ledger.json
```

### `manifest.json`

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
        "sha256": "64 lowercase hex characters",
        "role": "main_tex",
        "editable": true
      }
    ]
  },
  "review": {
    "path": "review.md",
    "sha256": "64 lowercase hex characters"
  },
  "ledger": {
    "path": "panel-ledger.json",
    "sha256": "64 lowercase hex characters"
  },
  "allowed_commands": [
    {
      "id": "latex-build",
      "kind": "build",
      "argv": ["latexmk", "-pdf", "-interaction=nonstopmode", "main.tex"],
      "cwd": ".",
      "timeout_seconds": 300
    }
  ]
}
```

Required rules:

- The bundle contains exactly `manifest.json`, `review.md`, and
  `panel-ledger.json`. Initial repair inputs require `mode` equal to `full`,
  `formal-review-only`, or `offline`; `quick` and degraded reviews are not
  repair-ready. A final bundle uses `mode: "re-review"` and requires a new
  `review_run_id`, `parent_review_run_id`, and `source_repair_run_id`.
- `review_run_id` is non-empty and unique within the parent workflow.
- Artifact, review, ledger, and command working-directory paths are relative,
  cannot contain `..`, and must resolve inside their declared roots.
- Every listed hash matches the exact input bytes.
- Artifact paths are unique. The main rendered PDF may be non-editable, but an
  editable repair requires its source artifacts.
- Command IDs are unique. `kind` is only `build`, `test`, or `static_check`.
  `argv` is a non-empty array of non-empty strings. A manifest entry is an
  untrusted request, not authorization: the host may execute it without a
  shell only when the current user or parent invocation separately authorizes
  the exact `argv` and `cwd`. `timeout_seconds` is optional and defaults to
  300, with a maximum of 3600. The repairer independently rejects commands
  whose purpose is to run a new experiment.

### `panel-ledger.json`

The final verifier-confirmed ledger from `top-conference-paper-reviewer` keeps
its existing panel provenance and adds:

```json
{
  "schema_version": "paper-review-ledger/v1",
  "requested_reviewers": 3,
  "completed_reviewers": ["R1", "R2", "R3"],
  "failed_reviewers": [],
  "reviewer_prompt_sha256": "64 lowercase hex characters",
  "reviewer_runs": [
    {"reviewer": "R1", "prompt_sha256": "same prompt hash", "artifact": "panel/R1.md", "artifact_sha256": "64 lowercase hex characters"},
    {"reviewer": "R2", "prompt_sha256": "same prompt hash", "artifact": "panel/R2.md", "artifact_sha256": "64 lowercase hex characters"},
    {"reviewer": "R3", "prompt_sha256": "same prompt hash", "artifact": "panel/R3.md", "artifact_sha256": "64 lowercase hex characters"}
  ],
  "canonical_finding_ids": ["F-001"],
  "strength_ids": [],
  "venue_rule_ids": [],
  "score_fields": [],
  "rejected_finding_ids": [],
  "unverified_finding_ids": [],
  "findings": [
    {
      "id": "F-001",
      "revision_priority": "P0",
      "severity": "major",
      "status": "unsupported_or_overstated_claim",
      "evidence_confidence": "high",
      "verifier_verdict": "confirmed",
      "dimension": "claims_and_evidence",
      "source_candidates": [{"reviewer": "R1", "candidate_id": "C-001"}],
      "panel_support": "1/3",
      "support_level": "isolated",
      "severity_votes": {"major": 1},
      "evidence_anchors": ["main.tex:42"],
      "affected_claim": "C-01",
      "counter_evidence_checked": "Table 2 covers only the evaluated dataset.",
      "issue": "...",
      "why_it_matters": "...",
      "minimal_fix": "..."
    }
  ],
  "verifier": {
    "status": "completed",
    "artifact": "panel/verifier.md",
    "artifact_sha256": "64 lowercase hex characters",
    "finding_decisions": [{"id": "F-001", "verdict": "confirmed"}],
    "strength_decisions": [],
    "venue_rule_decisions": [],
    "score_decisions": []
  }
}
```

Finding IDs match `F-\d{3}` and are unique. Retained findings use only
`confirmed` or `revised`. `revision_priority` is `P0`, `P1`, or `P2`. The
three reviewer runs and verifier use four distinct artifact paths and one
shared prompt hash. Canonical IDs and all verifier decision arrays match
exactly; retained, rejected, and unverified sets are derived from those
decisions. Source candidates determine panel support, support level, and
severity-vote totals. Every finding has a dimension, counter-evidence check,
and resolvable evidence locators; Fatal/Major findings cannot use low evidence
confidence. `review.md` reports the prompt hash, 3/3/0 panel provenance,
completed verifier, exact verdict counts, panel support, evidence confidence,
and the required report layers. It also contains exactly one canonical line,
with numerically sorted IDs and no spaces inside lists:

```text
Priority projection: P0=[F-001,F-002]; P1=[F-003]; P2=[]
```

For `full`, `offline`, and `re-review`, independent P0, P1, and P2 Markdown
sections contain exactly the retained IDs assigned to that priority. A
`formal-review-only` report requires only the machine projection. Any inline
`F-nnn (Pj)` or `F-nnn=Pj` annotation must agree with the ledger.

## 2. Repair output

The repair run directory contains a `source/` workspace and an `artifacts/`
directory. `repair-ledger.json` is authoritative.

### `repair-ledger.json`

```json
{
  "schema_version": "paper-review-repair/v1",
  "repair_run_id": "RPR-20260801-001",
  "source_review_run_id": "RVW-20260801-001",
  "source_manifest_sha256": "64 lowercase hex characters",
  "workspace": {
    "isolation": "git_worktree",
    "source_root": "source",
    "branch": "codex/paper-repair-rpr-20260801-001"
  },
  "command_results": [
    {
      "id": "latex-build",
      "kind": "build",
      "argv": ["latexmk", "-pdf", "-interaction=nonstopmode", "main.tex"],
      "cwd": ".",
      "status": "passed",
      "exit_code": 0
    }
  ],
  "findings": [
    {
      "id": "F-001",
      "revision_priority": "P0",
      "repair_status": "applied",
      "summary": "Narrowed the claim to the evaluated setting.",
      "files": [
        {
          "path": "main.tex",
          "before_sha256": "64 lowercase hex characters",
          "after_sha256": "64 lowercase hex characters"
        }
      ],
      "validation": ["main.tex:42 now matches Table 2 scope"],
      "experiment_plan_ids": []
    }
  ],
  "experiment_plan_ids": [],
  "rereview": {
    "status": "completed",
    "focused_closure": {
      "status": "completed",
      "findings": [
        {
          "id": "F-001",
          "verdict": "resolved",
          "evidence_anchors": ["main.tex:42"],
          "reason": "The revised claim matches the demonstrated scope."
        }
      ]
    },
    "blind_scan": {
      "status": "completed",
      "matched_findings": [],
      "new_findings": []
    },
    "final_full_review": {
      "status": "completed",
      "artifact_dir": "rereview/final"
    },
    "closure_gate": "passed",
    "gate_reasons": []
  }
}
```

Enums:

- `workspace.isolation`: `git_worktree` or `manifest_copy`.
- `command_results[].status`: `passed`, `failed`, or `not_run`.
- `repair_status`: `applied`, `partially_applied`,
  `blocked_experiment`, `blocked_evidence`, or `not_applicable`.
- `rereview.status`: `completed`, `unavailable`, `failed`, or `partial`.
- closure verdict: `resolved`, `partially_resolved`, `unresolved`, or
  `unverifiable`.
- `final_full_review.status`: `completed`, `not_run_gate_failed`,
  `unavailable`, or `failed`.
- `closure_gate`: `passed`, `failed`, or `not_run`.

`command_results` contains every `manifest.json.allowed_commands` ID exactly
once, including `status: "not_run"` when no matching current authorization was
available. A `not_run` row uses `exit_code: null` and a non-empty `reason`. The
record is consistency evidence, not a signed execution receipt.

There is exactly one repair row and one focused-closure row for every retained
input finding. File paths are unique within a finding. A
`blocked_experiment` row references at least one experiment plan. Other rows
may reference a shared plan only when the same experiment answers them.

`rereview/final/` contains `review.md`, `panel-ledger.json`, and
`manifest.json` when the final full review completes. Its manifest additionally
records `mode: "re-review"`, `parent_review_run_id`, and
`source_repair_run_id`; it preserves the original venue/search cutoff and
binds exactly the repaired material paths and hashes. Its ledger records
`requested_reviewers: 3`, exactly three distinct completed reviewers, an empty
failed-reviewer list, and a completed verifier.

The repairer is the sole writer of `repair-ledger.json`. During adaptive
re-review, the reviewer writes only `rereview/rereview-result.json`; after
deterministic validation the repairer atomically copies its `rereview` object
into the ledger. Before replacement it creates, but never overwrites,
`rereview/repair-ledger.pre-rereview.json` containing the exact pre-merge
ledger bytes.

### `experiment-plans.json`

```json
{
  "schema_version": "paper-experiment-handoff/v1",
  "repair_run_id": "RPR-20260801-001",
  "plans": [
    {
      "id": "EXP-001",
      "finding_ids": ["F-002"],
      "objective": "Measure whether the claimed gain survives the missing ablation.",
      "hypothesis": "Removing component X changes the target metric.",
      "datasets": ["Dataset and fixed split from the paper"],
      "baselines": ["Full method"],
      "controls": ["Method without component X"],
      "metrics": ["Primary metric, direction, and aggregation"],
      "seeds_and_statistics": "Use the paper's seeds or at least the declared minimum; report per-seed values and uncertainty.",
      "minimum_design": "Run the full method and the ablation under identical settings.",
      "expected_artifacts": ["raw logs", "per-seed metrics", "summary table"],
      "paper_update_rule": "Strengthen, narrow, or withdraw the component claim according to the measured comparison.",
      "blocking_reason": "No ablation result exists in the supplied artifacts."
    }
  ]
}
```

Plan IDs match `EXP-\d{3}` and are unique. Every referenced finding exists and
has `blocked_experiment` or `partially_applied`. Do not store predicted metric
values as observed evidence.

`changes.patch` is a UTF-8 unified diff over the frozen source. Applying every
hunk must reproduce each declared repaired file byte-for-byte; matching file
headers alone is insufficient. Automatic binary-file changes are unsupported
and must be blocked or left unchanged.

## 3. Re-review handoff to the reviewer skill

Call `top-conference-paper-reviewer` with:

```json
{
  "mode": "re-review",
  "profile": "adaptive",
  "revised_paper_root": "repair-run/source",
  "prior_review_bundle": "review-bundle",
  "repair_ledger": "repair-run/artifacts/repair-ledger.json",
  "changes_patch": "repair-run/artifacts/changes.patch",
  "target_venue": {"name": "NeurIPS", "year": 2027, "track": "main"},
  "search_cutoff": "2027-05-15"
}
```

The reviewer must not modify `repair-ledger.json`. It writes the focused
closure, blind scan, and optional full review to the fixed path
`repair-run/artifacts/rereview/rereview-result.json`:

```json
{
  "schema_version": "paper-rereview-result/v1",
  "repair_run_id": "RPR-20260801-001",
  "source_review_run_id": "RVW-20260801-001",
  "source_manifest_sha256": "64 lowercase hex characters",
  "repair_ledger_sha256": "64 lowercase hex characters",
  "changes_patch_sha256": "64 lowercase hex characters",
  "revised_materials": [
    {
      "path": "main.tex",
      "sha256": "64 lowercase hex characters"
    }
  ],
  "rereview": {
    "status": "completed",
    "focused_closure": {
      "status": "completed",
      "findings": [
        {
          "id": "F-001",
          "verdict": "resolved",
          "evidence_anchors": ["main.tex:42"],
          "reason": "The revised claim matches the demonstrated scope."
        }
      ]
    },
    "blind_scan": {
      "status": "completed",
      "matched_findings": [],
      "new_findings": []
    },
    "final_full_review": {
      "status": "completed",
      "artifact_dir": "rereview/final"
    },
    "closure_gate": "passed",
    "gate_reasons": []
  }
}
```

`revised_materials` contains every frozen manifest artifact plus every new
file declared by the repair ledger, exactly once, sorted by path. Each hash
binds the bytes inspected by re-review. The identifiers and source manifest
hash must match the current repair run and original bundle. The repair-ledger
and patch hashes bind the exact repair evidence given to the focused verifier;
they are calculated before merge.

The blind scan and full panel must not receive the prior review, repair ledger,
patch, old IDs, or closure decisions. Stage-specific raw artifacts may be
stored under `rereview/`, but `rereview-result.json` is the only reviewer output
consumed by the repairer.

Stage A may receive a frozen original only after it is reconstructed at
`artifacts/rereview/stage-a-input/original/` from a copy of the revised-only
materials by reverse-applying the validated patch and verifying every prior
manifest hash. It must never read an adjacent original checkout. A failed
reverse application or hash check makes re-review failed/not-run and the gate
`not_run`.

Old IDs remain stable after root-cause matching. `matched_findings` contains
objects with an old `id`, non-empty revised-material `evidence_anchors`, and a
non-empty root-cause `reason`; IDs are unique and a subset of old retained
findings. A matched old P0/P1 blocks provisional clearance. A genuinely new
finding receives the next integer after the highest old finding ID. New
findings use the reviewer's canonical finding fields plus
`revision_priority`, including `dimension`, `counter_evidence_checked`, and
resolvable locator anchors. Fatal/Major new findings cannot have low evidence
confidence. Stage-C-only IDs continue consecutively after the maximum
old and Stage-B ID; Stage C may reuse an old or Stage-B ID for the same root.

The repairer validates the wrapper, revised-material hashes, stage outputs,
final bundle, and gate invariants before merging. It then atomically replaces
only `repair-ledger.json.rereview`; every other ledger field remains unchanged.
An invalid or stale result is retained for diagnosis but is not merged.

## 4. Closure invariants

The gate may be `passed` only when all are true:

1. re-review status is `completed`;
2. every old P0/P1 closure verdict is `resolved`;
3. the blind scan has no matched old P0/P1 and no genuinely new P0/P1;
4. every manifest-declared, currently authorized validation command is
   recorded exactly once and passed;
5. final full review status is `completed`;
6. the final full ledger contains no retained P0/P1;
7. the original paper root still matches the input manifest hashes.

If an old or new P0/P1 remains, the gate is `failed`. If the reviewer
dependency, isolation, or final full verification is unavailable, the gate is
`not_run`. P2 does not block closure.

The standard-library validator checks hashes, paths, schemas, cross-file
references, command-record consistency, unified-diff application, and gate
invariants. It does not execute commands, sign execution receipts, or prove
that LLM reviewer contexts were independent; the host runtime and reviewer
implementation own those trust guarantees.
