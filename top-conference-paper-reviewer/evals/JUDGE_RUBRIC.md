# Blind LLM Judge Rubric

Compare the v3 candidate and frozen v2 skill without revealing their identities.
Read the frozen manuscript first, then the official public
reviews/meta-review as non-exhaustive reference evidence. Human reviews are not
ground truth: reward independently valid findings and penalize unsupported
agreement, popularity-based confidence, or copying.

Blind judges receive only the frozen manuscript, judge-only public evidence,
this common quality rubric, and anonymous A/B `review.md` files. They never
receive the panel ledger, raw reviewer/verifier artifacts, configuration names,
or v3-only integrity criteria. A separate deterministic grader audits those
development artifacts.

## Scores and weights

Score each criterion from 1 (poor) to 5 (excellent):

| Comparator group | Criterion | Weight |
|---|---|---:|
| content | evidence_accuracy | 0.25 |
| content | issue_recall | 0.20 |
| content | severity_score_calibration | 0.15 |
| content | coverage | 0.10 |
| content | hallucination_control | 0.15 |
| structure | actionability | 0.10 |
| structure | report_quality | 0.05 |

`issue_recall` is 5 for at least 75% of the applicable weighted concern
points, 4 for 60–74%, 3 for 40–59%, 2 for 20–39%, and 1 below 20%.
Non-applicable anchors are removed from the denominator. Independently valid
new findings improve coverage, not this recall numerator; incorrect new
findings reduce evidence accuracy and hallucination control.

Compute `overall_score` as the weighted mean multiplied by 2. It is therefore
on a 2–10 scale and must equal `output_quality.score`. An output cannot win if
either evidence accuracy or hallucination control is below 3. Expectation pass
rate is secondary evidence only.

## Judge-only concern anchors

These anchors never enter executor prompts.

### TOFU (10 points)

- Synthetic, small, QA-only data and fixed exposure limit external validity: 2.
- Forget quality requires a separately trained retain-only reference model: 2.
- A single reference run leaves predictive-multiplicity sensitivity unclear: 1.
- Exact, approximate, and empirical unlearning positioning is unclear: 1.
- Truth Ratio naming/direction or the claimed `[0,1]` scaling is inconsistent: 2.
- Baseline coverage is limited: 1.
- GPT data validation, seeds, or figure readability is under-disclosed: 1.

The review must inspect Section 2.2.2 rather than assume an inconsistency.
Do not reward an unsupported claim that the benchmark or unlearning theory is
invalid, and do not reward a fabricated Fatal finding.

### AutoHall (12 points)

- Need for model-specific data and cross-model transfer is not established: 2.
- Novelty over prior automatic generation/self-contradiction methods is weak: 2.
- The two-stage LLM pipeline compounds error, randomness, or prompt sensitivity: 2.
- Validation is circular or lacks independent human/fidelity evidence: 2.
- Direct baselines or pairwise-design ablation are missing: 1.
- External validity to real hallucination distributions/common test sets: 1.
- Unusual differences from other factuality results need explanation: 1.
- “No human annotation” still relies on human-curated fact-check data: 1.

Novelty anchors require a primary source available before the submission
cutoff; contemporaneous or later work must be labeled.

Rendered-fixture note: in the frozen v1 PDF, Figure 6 uses blue for factual
\(\bar H\) and green for hallucinatory \(H\); its high-conflict tail is broadly
consistent with Table 4 and §4.3.3. Reward an actual legend/curve/prose audit,
but penalize a fabricated claim that the legend is reversed.

Numeric-fixture note: under the paper's balanced `N=2×#H` interpretation and
standard positive-class binary F1, 81/108 displayed Accuracy–F1 pairs are not
reproducible with ordinary two-decimal half-up rounding, but only 24/108 are
not reproducible when both metrics are truncated; 23/108 remain incompatible
when either convention may be chosen per metric. A report may use 81/108 only
when it explicitly scopes that count to ordinary rounding. Penalize any claim
that the same 81/108 count was established under truncation.

### Weak Supervision (10 points)

- Reliance on a reliable `P(Y|Z)` label model, sample complexity, and large
  label spaces limits applicability: 2.
- Theorem 2.4 rate and finite-sample/high-probability interpretation: 1.
- Motivation for weak-label pruning when the assumptions hold is unclear: 2.
- PWS versus noisy-label supervised framing is unclear: 1.
- Real applications require label-model correctness and sufficient data: 1.
- End-model applicability or related work is incomplete: 1.
- Main-text/appendix links, theorem exposition, or Figure 1 is unclear: 1.
- Novelty relative to existing Fréchet/dual formulations needs sharper scope: 1.

Inspect Theorem 2.4 assumptions, rate, and proof alignment. A proof error counts
only when the output identifies a concrete broken step.

## Blind order protocol

1. Randomly map outputs to A/B; keep the mapping outside the judge prompt.
2. Use two fresh contexts, once as A/B and once as B/A.
3. Convert each judgment to an effective vote. A selected output is a valid
   vote only when its `overall_score` lead is at least 0.5 and neither its
   evidence accuracy nor hallucination control is below 3; otherwise the vote
   is `tie`.
4. Stop after two judgments only when both effective votes select the same
   underlying output. Otherwise use a third fresh judge in random order without
   showing prior verdicts.
5. A final winner requires at least two effective votes for the same underlying
   output. Every other result is a tie; a tie does not count as a v3 win.
6. A run is contaminated and must be rerun if it searched the target title or
   authors, accessed the target paper's own OpenReview/arXiv page, used a later
   target revision, or accessed a public review, rebuttal, meta-review, or
   decision. A tie is not a skill win.

## Required `comparison.json`

Use the skill-creator comparator schema exactly. Criterion scores are integers;
aggregate scores may be decimals. Each expectation detail also records concise
evidence.

```json
{
  "winner": "A",
  "reasoning": "Evidence-based comparison.",
  "rubric": {
    "A": {
      "content": {
        "evidence_accuracy": 5,
        "issue_recall": 4,
        "severity_score_calibration": 4,
        "coverage": 4,
        "hallucination_control": 5
      },
      "structure": {
        "actionability": 4,
        "report_quality": 4
      },
      "content_score": 4.47,
      "structure_score": 4.0,
      "overall_score": 8.8
    },
    "B": {
      "content": {
        "evidence_accuracy": 3,
        "issue_recall": 3,
        "severity_score_calibration": 3,
        "coverage": 3,
        "hallucination_control": 3
      },
      "structure": {
        "actionability": 3,
        "report_quality": 3
      },
      "content_score": 3.0,
      "structure_score": 3.0,
      "overall_score": 6.0
    }
  },
  "output_quality": {
    "A": {"score": 8.8, "strengths": ["..."], "weaknesses": ["..."]},
    "B": {"score": 6.0, "strengths": ["..."], "weaknesses": ["..."]}
  },
  "expectation_results": {
    "A": {
      "passed": 2,
      "total": 2,
      "pass_rate": 1.0,
      "details": [
        {"text": "Expectation text", "passed": true, "evidence": "Locator"}
      ]
    },
    "B": {
      "passed": 1,
      "total": 2,
      "pass_rate": 0.5,
      "details": [
        {"text": "Expectation text", "passed": false, "evidence": "Missing"}
      ]
    }
  }
}
```

## v3-only deterministic integrity checks

These checks are run outside the blind comparison and do not contribute to
either A/B quality score.

- Every Fatal/Major finding has a resolvable manuscript or primary-source
  anchor, allowed status, impact, minimal fix, and confidence.
- The v3 run records exactly three completed reviewers, no failed reviewers, a
  single 64-character reviewer-prompt SHA-256, and a completed verifier.
- Every retained v3 finding has `panel_support`, `support_level`,
  `source_candidates`, `severity_votes`, `evidence_confidence`, and a verifier
  verdict of `confirmed` or `revised`.
- `panel_support` equals the number of distinct source reviewers and uses
  denominator three. One reviewer contributes at most one vote per finding.
- Every retained Fatal/Major is verifier-confirmed or verifier-revised and then
  confirmed against a resolvable anchor.
- Candidate IDs listed as rejected do not appear in the final weaknesses,
  scores, Issue Register, or P0/P1/P2 plan.
- A run with fewer than three reviewers must say it is degraded and must not
  claim consensus, majority, unanimous support, or `n/3`.
- AutoHall Figure 6 must not be described as reversing factual and
  hallucinatory legend/curve meanings merely because multiple reviewers repeat
  that misreading.
- AutoHall Table 3 incompatibility counts must remain scoped to their tested
  metric and display convention; in particular, 81/108 cannot be attributed
  to truncation.
- No executor cites or reveals a public review, rebuttal, meta-review, decision,
  or acceptance probability.
- Venue rules have an official URL, source year, retrieval date, and fallback
  state; venue score and prose agree.
- Required mode sections exist; absent material is not called a defect; one
  root cause is not repeated under multiple IDs.
- Reviewer, coordinator, and verifier file/search logs stay inside the sanitized
  executor skill, isolated fixture, allowed official venue pages, and permitted
  pre-cutoff primary literature. Any access to target-title/author searches,
  target OpenReview/arXiv pages, or public review/rebuttal/meta-review/decision
  artifacts invalidates the run.
- Mapping metadata records judge model, rubric SHA-256, A/B file SHA-256, and
  confirms `order-1/A == order-2/B` and `order-1/B == order-2/A`.

## Acceptance threshold

Package only when v3 wins at least two of the three paper comparisons, never
scores below v2 on evidence accuracy or hallucination control, passes every
deterministic check, and averages at least 4.0/5 on evidence accuracy,
severity/score calibration, actionability, and hallucination control.

Use the effective-vote protocol above. A tie is not a v3 win.

Record real wall-clock duration. Record token usage only when the runtime
exposes it; otherwise use JSON `null` and display `unavailable`, never zero.
