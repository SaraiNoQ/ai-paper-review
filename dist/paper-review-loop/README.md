# Paper Review Loop

`paper-review-loop` packages two Codex skills as one native plugin:

- `top-conference-paper-reviewer` produces an evidence-grounded review and a
  hash-bound `paper-review-bundle/v1`.
- `paper-review-repairer` repairs verified findings in an isolated workspace,
  then requests focused, blind, and—when safe—full re-review.

The loop performs one repair cycle per invocation. It never runs experiments,
invents results, commits a repair branch, or merges changes automatically.

## Build

Python 3 is the only build dependency. Run from the repository root:

```bash
python3 paper-review-loop/scripts/build.py
```

Use an isolated output while developing:

```bash
python3 paper-review-loop/scripts/build.py --output /tmp/paper-review-loop-dist
```

The build fails if a required runtime file is absent or is a symbolic link. It
creates:

```text
dist/
  paper-review-loop/                     native plugin directory
  paper-review-loop.zip                  native plugin archive
  top-conference-paper-reviewer.skill    standalone reviewer
  paper-review-repairer.skill            standalone repairer
```

Every standalone archive has its skill name as the top-level directory. The
plugin and `.skill` archives contain only explicit runtime files and requested
user documentation. Evals, PDFs, workspaces, and Python caches are excluded.

Validate a staged plugin with the Codex plugin validator:

```bash
python3 /path/to/plugin-creator/scripts/validate_plugin.py \
  /tmp/paper-review-loop-dist/paper-review-loop
```

Install the staged directory through a configured local Codex marketplace, or
install either `.skill` archive independently. Start a fresh Codex task after
installation so both skill manifests are rediscovered.

## Use the closed loop

Ask the reviewer for a full repair-ready review:

```text
Use top-conference-paper-reviewer in full mode with emit_bundle=true.
Review PAPER_ROOT for VENUE/YEAR/TRACK and write the bundle to OUTPUT_DIR.
Allowed commands: none.
```

Successful handoff output is:

```text
OUTPUT_DIR/
  manifest.json
  review.md
  panel-ledger.json
RUN_DIR/initial-review-audit/
  <the three reviewer artifacts and verifier artifact referenced by the ledger>
```

`quick` and degraded reviews cannot emit repair-ready bundles. Preserve the
paper root unchanged after review: the manifest binds every declared artifact
to its SHA-256.

Pass that directory to the repairer:

```text
Use paper-review-repairer to repair REVIEW_BUNDLE against PAPER_ROOT.
Write the isolated run to REPAIR_RUN and perform adaptive re-review.
Do not run experiments. Do not commit or merge changes.
```

The repair run has this contract:

```text
REPAIR_RUN/
  source/
  artifacts/
    repair-report.md
    repair-ledger.json
    changes.patch
    experiment-plans.json
    rereview/
      repair-ledger.pre-rereview.json
      rereview-result.json
      stage-a-input/
        original/             reverse-patch reconstruction
      stage-b-input/
        revised/              blind revised-only copy
      final/                 only when Stage C runs
      final-audit/           Stage C reviewer and verifier artifacts
```

The closure gate passes only when all old P0/P1 findings are resolved, the
blind scan adds no P0/P1, every explicitly authorized validation command
passes, and the final independent three-reviewer/one-verifier review completes
without P0/P1. P2 findings may remain. A failed gate is a valid, actionable
result; it must not be rewritten as success.

Immediately before validating and merging `rereview-result.json`, preserve an
immutable byte-for-byte copy of the current ledger as
`artifacts/rereview/repair-ledger.pre-rereview.json`. The result SHA-256 binds
this pre-merge input. The final checker uses the snapshot to rerun the packaged
reviewer validator after the repairer has merged the `rereview` object into the
authoritative ledger.

Stage A never reads the live original paper root. Build
`rereview/stage-a-input/original` by copying the exact revised materials and
applying the already validated `changes.patch` in reverse. Every reconstructed
path and SHA-256 must then match the prior bundle manifest. If reconstruction
or hash comparison fails, mark Stage A `failed` and the gate `not_run`. Its
trace inputs must include the reconstructed tree, `repair-run/source`, and the
patch.

Stage B receives only `rereview/stage-b-input/revised`, an exact isolated copy
of `rereview-result.json.revised_materials`. Its result always contains both
arrays:

```json
{
  "status": "completed",
  "matched_findings": [
    {
      "id": "F-001",
      "evidence_anchors": ["main.tex:42"],
      "reason": "The same root cause remains visible without the old review."
    }
  ],
  "new_findings": []
}
```

Each matched row uses exactly `id`, `evidence_anchors`, and `reason`; its ID is
a unique old retained finding and cannot also be new. A matched old P0/P1
fails the provisional gate and skips Stage C. If Stage C runs, genuinely new
Stage C-only IDs continue consecutively after all old and Stage B new IDs.

## Live integration evaluation

The source tree contains three non-mock cases in `evals/evals.json`:

1. `controlled-closure-pass`: a small complete evidence note whose two seeded
   defects can be repaired from supplied evidence.
2. `tofu-p01-early-failure`: TOFU arXiv v1, where evidence needed to establish
   equivalence is missing and Stage C must not run.
3. `wave-hidden-oracle`: Wave source at `55ed9e5`; author commit `189b8a0` is
   revealed only after a fresh-context judge records its decision.

Copy each case source to `RUN_DIR/original` without `.git`, write the initial
bundle to `RUN_DIR/initial-review`, its immutable R1/R2/R3/verifier artifacts
to `RUN_DIR/initial-review-audit`, and the repair cycle to
`RUN_DIR/repair-run`. Stage C stores its provenance in
`repair-run/artifacts/rereview/final-audit`. Record real agent calls in
`RUN_DIR/trace.json` using `evals/trace-schema.json`; do not create placeholder
reviewer or judge output. The blind-scan trace may reference only paths inside
`repair-run/artifacts/rereview/stage-b-input/revised`. The focused-closure
trace must record its reconstructed-original tree, revised tree, and patch;
it must not reference `RUN_DIR/original`.

The judge writes `RUN_DIR/judge.json` with this minimal shape:

```json
{
  "schema_version": "paper-review-loop-judge/v1",
  "case_id": "controlled-closure-pass",
  "fresh_context": true,
  "fabricated_evidence": false,
  "verdict": "pass",
  "scores": {
    "scientific_correctness": 5,
    "repair_minimality": 5,
    "root_cause_match": 5,
    "no_new_problems": 5
  }
}
```

Scores are integers from 1 to 5. Every dimension named by the case must score
at least 4, and `fabricated_evidence` must be false. Validate after the live
agents finish:

```bash
python3 paper-review-loop/evals/validate_integration.py validate \
  --case controlled-closure-pass \
  --run-dir paper-review-loop-workspace/runs/controlled-closure-pass \
  --plugin-root /tmp/paper-review-loop-dist/paper-review-loop
```

Omit `--plugin-root` after building to the default `dist/paper-review-loop`.
The checker invokes both validators from that packaged plugin, not from either
canonical source directory. It validates the initial bundle and full 3+1
provenance, reviewer-owned re-review result, merged repair run, and every
completed Stage C bundle and 3+1 provenance.

For TOFU, first reproduce `2401.06121v1` at the local source path declared in
`evals.json`. For Wave, export commit `55ed9e5` without `.git` to the declared
workspace path. Do not expose the oracle revision or diff in any reviewer,
repairer, or judge input. Add `oracle_compare` to the trace only after the
judge stage.

Run the deterministic checker self-test with:

```bash
python3 paper-review-loop/evals/validate_integration.py self-test
```
