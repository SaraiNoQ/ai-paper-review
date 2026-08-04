# Repair and Re-review Protocol

Use this protocol after the review bundle passes deterministic validation.
The objective is to remove verified decision risk with the smallest supported
change, not to make every reviewer comment disappear.

## 1. Finding eligibility and priority

Repair only retained findings with verifier verdict `confirmed` or `revised`.
Use `revision_priority` from the ledger:

- `P0`: submission-blocking or decision-critical work;
- `P1`: important credibility, positioning, or reproducibility work;
- `P2`: low-risk polish.

Order work by shared root cause, then P0, P1, and P2. One edit may close
multiple findings, but each finding keeps its own outcome and evidence.

Allowed repair statuses are:

- `applied`: the complete defensible repair was made;
- `partially_applied`: a safe portion was made but material risk remains;
- `blocked_experiment`: new empirical evidence is necessary;
- `blocked_evidence`: required evidence or an author decision is unavailable;
- `not_applicable`: inspection proves the finding does not apply to the frozen
  source; include the decisive locator.

An applied edit is not a resolved finding until re-review confirms it.

## 2. Repair classes

### Source-grounded manuscript changes

May be repaired automatically when the source and evidence determine the
change:

- align abstract, introduction, method, experiments, and conclusion claims;
- narrow an explicitly overstated claim to the demonstrated scope;
- add a missing limitation or implementation disclosure;
- correct a deterministic number, symbol, unit, reference, label, or caption;
- add a verified primary citation and accurately state its relation;
- move required main-paper information from an appendix when space and venue
  rules permit;
- improve accessibility without changing scientific content.

Do not rewrite unaffected prose. Preserve terminology unless the finding is
about ambiguous or inconsistent terminology.

### Deterministic code, configuration, and data changes

May be repaired when the defect and expected behavior are established by
existing artifacts:

- fix a code/config mismatch with the method description;
- correct a deterministic metric implementation, seed disclosure, or label;
- repair a table-generation or figure-label path without generating new
  experimental measurements;
- add a minimal check for non-trivial repaired logic.

Trace callers before changing shared code. Reuse existing helpers and installed
dependencies. Do not introduce an abstraction or dependency for one repair.

### Evidence-blocked changes

Use `blocked_evidence` when the repair requires an unsupported theorem step,
unknown methodological choice, unavailable dataset, missing implementation,
author intent, inaccessible primary source, or evidence beyond the supplied
scope. State the smallest missing decision or artifact.

### Experiment-blocked changes

Use `blocked_experiment` when resolving the finding requires new training,
evaluation, ablation, human annotation, data collection, benchmark results, or
other empirical measurement.

Do not write experiment code, launch jobs, estimate results, edit result tables,
or claim the finding is fixed. Produce one experiment plan per independent
scientific question; let one plan cover multiple findings when it can answer
them together.

An experiment plan contains:

- `id` and `finding_ids`;
- `objective` and falsifiable `hypothesis`;
- `datasets` and required data splits;
- `baselines` and `controls`;
- `metrics` with direction and aggregation;
- `seeds_and_statistics`;
- `minimum_design` describing the smallest decisive comparison;
- `expected_artifacts`, such as raw logs, per-seed metrics, tables, and plots;
- `paper_update_rule` describing how each possible outcome changes the claim;
- `blocking_reason` and optional resource constraints.

The plan must not contain a predicted result or a number presented as if
observed, including inside nested metadata or provenance objects.
Experiment-plan objects use only the contract fields; extension objects are
not accepted in this safety-sensitive handoff.

For similarity, equivalence, absence, or no-effect claims, failure to reject a
difference is not confirmation. The plan must state an equivalence margin or
interval-based decision rule, effect sizes, multiplicity handling when several
tests support one claim, and a defensible seed/sample-size or power rationale.

## 3. Safe editing procedure

For each root-cause group:

1. Reopen all anchors and affected source files.
2. Search for repeated statements, labels, macros, citations, table values,
   figure references, code callers, and dependent generalizations to models or
   datasets not covered by the cited evidence.
3. Check whether a source-grounded edit can close the issue without new
   evidence.
4. Record the proposed file set before editing.
5. Apply the minimal consistent change.
6. Reopen all affected locations and compare the patch with the finding.
7. Resolve only manifest-listed non-experiment checks, then run an exact
   command only when the current user or parent invocation separately
   authorized the same `argv` and `cwd`.
8. Record before/after hashes and concise validation evidence.

Do not silently combine drafts. Do not modify files omitted from the material
manifest merely because they are nearby.

## 4. Adaptive re-review

The repairer orchestrates re-review but does not duplicate the reviewer skill.
The `top-conference-paper-reviewer` implementation owns review judgment.
The reviewer writes its decision to
`artifacts/rereview/rereview-result.json` and never edits
`repair-ledger.json`. The repairer validates the result's run identifiers,
source manifest, pre-merge ledger and patch hashes, revised-material hashes,
stage schemas, final bundle, and gate before atomically merging only the
`rereview` object into its ledger.

### Stage A: Focused closure verification

Do not obtain the original from an adjacent checkout or user project. Build
`artifacts/rereview/stage-a-input/original/` from the isolated revised source:
copy the revised-only material set, reverse-apply the already validated
`changes.patch` (including removal of patch-declared new files), then compare
every reconstructed artifact with the prior manifest SHA-256. Only this
verified reconstruction may be passed as the frozen original. A reverse-patch
or hash failure makes Stage A unavailable/failed and the gate `not_run`.

Give a fresh-context verifier:

- the old retained finding fields and anchors;
- the frozen original and revised materials;
- the repair ledger and patch;
- the original venue rules and search cutoff.

For every old finding, return exactly one:

- `resolved`: the root cause and decision risk are removed;
- `partially_resolved`: a useful change exists but material risk remains;
- `unresolved`: the issue remains or the repair misses the root cause;
- `unverifiable`: supplied evidence cannot establish the outcome.

Return revised-material anchors and a reason. An `applied` repair status does
not bias the verdict.

### Stage B: Blind new-issue scan

Launch one fresh-context reviewer. It receives only the revised materials, the
target venue/rules, and search boundary. Hide the old review, repair ledger,
patch, closure verdicts, and old finding IDs.

It performs the complete checklist in compressed form and returns candidate
findings. After it finishes, the coordinator matches candidates to old
findings by affected claim, root cause, evidence direction, and minimal repair.

- A rediscovered old root cause keeps its old ID and makes that finding
  unresolved or partially resolved; the coordinator records it in
  `blind_scan.matched_findings` with revised-material anchors and a reason.
- A genuinely new root cause receives the next consecutive `F-nnn` after the
  highest old ID.
- Sharing a section, keyword, or symptom is not enough to reuse an ID.

Every genuinely new finding includes `dimension`,
`counter_evidence_checked`, resolvable evidence locators, and the other
canonical finding fields. Fatal/Major findings cannot use low evidence
confidence.

If Stage A has any unresolved, partially resolved, or unverifiable P0/P1,
Stage B matches an old P0/P1, or Stage B has any genuinely new P0/P1, set the
closure gate to `failed` and do not spend a full panel run merely to reconfirm
failure.

### Stage C: Final full review

Only when Stages A and B provisionally clear P0/P1, invoke the reviewer's full
three-reviewer plus independent-verifier workflow over the revised materials.
The three reviewers receive the same frozen brief and do not see old findings
or repairs. After verification, match retained findings to old IDs by root
cause and assign new consecutive IDs as above.

The final full review must record three valid reviewers and one completed
verifier. Any retained P0/P1 makes the closure gate fail. Missing or degraded
independence makes the gate `not_run`, not passed.

After the reviewer finishes, run `validate-rereview-result`. If it succeeds,
run `merge-rereview-result`; never copy verdicts into the ledger manually. A
stale or malformed result remains under `rereview/` for diagnosis and cannot
affect the closure gate recorded by the repairer.

The merge first creates
`artifacts/rereview/repair-ledger.pre-rereview.json` with the exact current
ledger bytes and never overwrites that snapshot. It then revalidates the
wrapper, patch, ledger, materials, stages, and gate before atomically replacing
only `repair-ledger.json.rereview`.

## 5. Closure and reporting

The machine-readable gate is authoritative:

- `passed`: every old P0/P1 is resolved, no final P0/P1 exists, every approved
  check passed, and the full review plus verifier completed;
- `failed`: an old or new P0/P1 remains, or an approved check failed or was not
  run;
- `not_run`: dependency, isolation, or full-review completion was unavailable.

P2 findings do not block the gate. Report them without claiming a perfect
paper. Do not output an acceptance probability.

Keep the report compact:

1. source review and repaired workspace;
2. gate and short reason;
3. applied or partially applied finding IDs;
4. blocked finding IDs and experiment plan IDs;
5. approved command results;
6. old-finding closure outcomes and genuinely new findings;
7. paths to the patch, ledger, plans, and re-review artifacts.
