# Evidence and Review Checklist

Use this checklist to generate candidate findings. Apply only the checks relevant to the supplied paper; “not applicable” is better than boilerplate.

## Evidence anchors

Use the most precise locator available:

- PDF: `PDF p. 6, §4.2, Eq. (7)` or `PDF p. 8, Table 2, row “Method X”`.
- TeX: `sections/method.tex:142, label eq:objective`.
- Algorithm/figure: `Algorithm 1, lines 8–12`; `Figure 3, x-axis and caption`.
- Data: `results.csv, row=seed_3, column=accuracy`; `workbook.xlsx, Results!F12`.
- Code/log: `src/train.py:91`; `run-04.log, epoch 12`.
- External: paper title plus a direct primary-source URL and retrieval date.

Do not invent page, line, equation, figure, table, or citation identifiers. When only coarse location is available, use the section heading and a short verifiable quote.

## Reviewer candidate schema

Each independent reviewer gives its candidates local IDs such as `C-001`.
Canonical `F-xxx` IDs are assigned only after panel merging.

```text
Candidate ID:
Dimension:
Severity: fatal | major | moderate | minor
Status:
Evidence confidence: high | medium | low
Affected claim:
Evidence anchors:
Counter-evidence checked:
Issue:
Why it matters:
Minimal fix:
```

## Canonical finding schema

Every retained final finding uses:

```text
ID: F-001
Revision priority: P0 | P1 | P2
Dimension:
Severity: fatal | major | moderate | minor
Status:
Evidence confidence: high | medium | low
Panel support: 3/3 | 2/3 | 1/3
Support level: unanimous | majority | isolated
Source candidates:
Severity votes:
Verifier verdict: confirmed | revised
Affected claim:
Evidence anchors:
Counter-evidence checked:
Issue:
Why it matters:
Minimal fix:
```

Omit panel-support fields in a degraded run with fewer than three valid
reviewers. Do not replace them with invented consensus.

`revision_priority` is a repair-order decision, not another severity scale:

- `P0`: a retained fatal/major risk that blocks a credible submission;
- `P1`: important credibility, positioning, or reproducibility work;
- `P2`: localized polish or a non-blocking improvement.

Assign it once after verification and store it in the ledger. The report's
P0/P1/P2 sections are projections of that value. Do not independently
reclassify a finding while writing the report.

Panel support measures how often independent reviewers reproduced a concern.
It is not a probability that the concern is true. Evidence confidence measures
how directly the inspected evidence supports the finding after counter-evidence
and verifier checks:

- `high`: a manuscript, data, or primary-source locator directly demonstrates
  the issue and the verifier confirms it.
- `medium`: the concern is supported, but scope, causality, or missing context
  prevents a direct demonstration.
- `low`: the concern remains plausible but incomplete; keep it as an author
  question or unverified item rather than a confirmed Fatal/Major.

Allowed verifier verdicts during processing are:

- `confirmed`: retain the finding as written.
- `revised`: retain only the complete verifier-corrected version; it is the
  verifier-confirmed final finding.
- `unverified`: move it to limitations or an author question.
- `rejected`: delete it from all final judgment sections.

Allowed status values:

- `confirmed_error`: a contradiction, invalid step, wrong calculation, impossible procedure, or reporting error is directly demonstrable.
- `unsupported_or_overstated_claim`: the claim is broader or stronger than the verified evidence.
- `missing_disclosure`: necessary methodological, experimental, ethical, or reproducibility information is absent from the supplied complete material.
- `external_novelty_risk`: verified prior work narrows novelty or exposes a missing directly comparable baseline.
- `unverified_missing_material`: the concern cannot be decided because a relevant file or detail was not supplied.

## Severity calibration

- `fatal`: a verified flaw invalidates the central result, makes the main evaluation uninterpretable, breaches a non-negotiable submission rule, or leaves no credible contribution without substantial new work.
- `major`: likely changes a reviewer’s overall judgment; repairing it requires a meaningful new experiment, proof repair, method clarification, or claim reduction.
- `moderate`: important but localized; it weakens confidence without overturning the paper’s main story.
- `minor`: presentation, notation, typo, or small reporting issue with a local fix.

Do not use `fatal` merely for a missing citation, a desired extra experiment, or unavailable user material. When uncertain between two levels, use the lower level and explain the uncertainty.

## 1. Claim consistency

- Does the title promise a broader method, setting, or guarantee than the paper supports?
- Does every abstract contribution exist in the method and evaluation?
- Are “first,” “general,” “robust,” “efficient,” “private,” “safe,” “state of the art,” and “significant” claims operationally defined and tested?
- Do the introduction, formal problem, implementation, experiments, and conclusion describe the same system?
- Are limitations acknowledged where the evidence stops?
- Does the appendix repair a main-paper omission that reviewers must understand to evaluate the method?

## 2. Technical soundness and algorithms

- Are inputs, outputs, variables, domains, objectives, and update rules defined?
- Are train-time and inference-time features actually available at the point where they are used?
- Are dimensions, indices, units, signs, normalizations, and optimization directions consistent?
- Do prose, equations, figures, and pseudocode specify the same operation?
- Are empty sets, zero denominators, missing classes/roles, ties, initialization, convergence, and failure paths defined?
- Are claimed complexity, memory, communication, or latency properties derived from the implemented procedure?
- Are components necessary, or are they familiar modules assembled without a demonstrated interaction?
- Does code/static configuration match the paper’s claimed model, data, objective, and evaluation?

## 3. Theory and proofs

- Does the theorem add content beyond an assumption or definition?
- Are quantifiers, probability spaces, conditioning events, independence assumptions, regularity conditions, and parameter ranges explicit?
- Does the proof establish the exact theorem, including inequality direction and constants?
- Are FPR/FDR, correlation/causation, expectation/high-probability, empirical/population, and necessary/sufficient conditions kept distinct?
- Are lemmas used within their stated conditions?
- Is a simplified theoretical object being presented as a guarantee for a richer implemented method?
- Are asymptotic claims meaningful at the reported scale?
- Check boundary cases and construct the smallest counterexample when possible.

Treat a suspected proof flaw as a question until the invalid step or counterexample is verified.

## 4. Experiments and statistics

- Do datasets and splits represent the stated deployment setting?
- Is there train/test, temporal, subject, prompt, retrieval, or benchmark contamination?
- Are baseline implementations directly comparable in model, data, tuning, compute, and information access?
- Are strong classical, simple, and current baselines included?
- From class prevalence and the metric definition, derive every applicable
  zero-information baseline: majority class, always-positive/negative, random,
  constant output, and oracle ceiling. Check both aggregate and per-group
  results against them.
- Do ablations isolate each claimed component rather than changing multiple factors?
- Are sample counts, seeds, variance/error bars, confidence intervals, or appropriate significance analyses supplied?
- Are repeated measurements independent, or clustered by client, task, subject, dataset, or prompt?
- Are metrics defined per task, including extraction, invalid outputs, aggregation, and evaluator model/prompt?
- When a finding reports a recomputed count, are its formula, denominator,
  integer/search domain, rounding or truncation rule, and aggregation convention
  explicit, and was the count recomputed separately under every named rule?
- Are hyperparameters and stopping/model-selection rules chosen without test leakage?
- Are failure cases, negative transfer, worst/tail groups, OOD tests, robustness, and sensitivity examined when central to the claim?
- Do experiments support causal language or only association?

## 5. Numeric, table, and figure audit

- Recompute means, weighted means, deltas, relative gains, ranks, best/second-best formatting, and totals.
- Compare abstract/text numbers with main tables, appendix tables, raw data, and logs.
- Check whether different tables silently use different models, datasets, seeds, metrics, units, or sample sets.
- Before declaring two displays inconsistent, establish that model, split,
  seed/run, checkpoint, metric definition, and aggregation are the same;
  otherwise keep the point as an author question or unverified item.
- Verify axes, units, legends, error bars, baselines, truncation, color distinguishability, resolution, and caption claims.
- Reconcile each key figure's rendered legend, colors/markers, plotted series,
  caption, and surrounding prose. Text extraction alone is insufficient.
- For each headline metric, verify formula, mathematical range, direction,
  normalization, aggregation, unit, and every displayed value agree.
- Look for impossible ranges, duplicated values, swapped columns, missing entries, inconsistent significant digits, and unexplained exclusions.
- Confirm statistical plots show the quantity claimed, not a proxy.

## 6. Novelty, related work, and significance

- Reduce the contribution to mechanism-level claims rather than names or application domains.
- State the observed variables, assumptions, estimand, intervention, and
  deployment step that distinguish the paper from the closest standard problem
  framing; do not treat renamed noisy-label, filtering, pruning, retrieval, or
  selection settings as distinct without this comparison.
- Test necessity against the strongest correctly specified, no-intervention,
  simple, or oracle-access control that is meaningful for the paper. If the
  proposed component only helps when an auxiliary model fails, require evidence
  that the failure regime is realistic and detectable without target labels.
- Make hidden reference/oracle resources and their acquisition, compute, or
  annotation cost part of the significance and applicability judgment.
- Find the closest work for each mechanism, objective, representation, training signal, aggregation rule, or evaluation setting.
- Explain direct comparability before calling a citation or baseline “missing.”
- Separate new algorithm, new system integration, new dataset/benchmark, new empirical finding, and new application.
- Test whether the contribution remains meaningful after removing branding and terminology.
- Check if reported gains or insights materially change what the community can do or understand.
- Respect the venue’s policy and submission cutoff for contemporaneous work.
- Cite later work as positioning help, not retroactive evidence against novelty.

## 7. Reproducibility

- Are data construction, filtering, annotation, prompts, templates, preprocessing, splits, and licenses specified?
- Are model/checkpoint versions, software, hardware, precision, seeds, batch sizes, learning rates, schedules, budgets, and runtime reported?
- Can all metrics, evaluators, thresholds, and extraction rules be reconstructed?
- Are code/data availability claims accurate and anonymity-compatible?
- Are API model dates and nondeterministic services pinned as far as possible?
- Are negative or failed runs omitted?

## 8. Writing, structure, and references

- Can a reviewer identify the problem, gap, contribution, and evidence without reconstructing the story?
- Are terms introduced once and used consistently?
- Are symbols overloaded or undefined?
- Are cross-references, bibliography entries, capitalization, and citations correct?
- Are figures/tables legible at final page size and discussed in the text?
- Flag concrete vagueness, repetition, unsupported adjectives, or logical jumps; do not claim to detect AI authorship.
- Check accessibility basics: color alone, tiny text, unexplained acronyms, and missing alternative descriptions where relevant.

## 9. Ethics, privacy, safety, and broader impact

- Are human data, consent, licenses, sensitive attributes, annotator conditions, and demographic limitations disclosed?
- Do privacy claims distinguish empirical risk reduction from formal guarantees?
- Are threat model, attacker knowledge, misuse, dual-use, and safety evaluation aligned with the claims?
- Are harmful-content or human-subject procedures adequately described?
- Are limitations candid and specific rather than generic?
- Does the work require an ethics flag or mandatory statement under the verified venue rules?

## 10. Venue compliance

- Check only against cited official rules for the correct year and track.
- Inspect anonymity leaks in author blocks, acknowledgements, self-citations, repository URLs, PDF metadata, supplementary files, and filenames.
- Verify main-text page count, reference/appendix treatment, font/layout constraints, checklist, limitations, ethics, and supplementary deadlines.
- Mark prior-year rules as provisional.
- Do not convert an uncertain format concern into a desk-reject claim.

## Final finding hygiene

Before handing candidates to the meta-review:

- reopen every locator;
- search for counter-evidence;
- merge only candidates with the same affected claim, root cause, evidence
  direction, and substantially identical minimal repair;
- count at most one vote per reviewer in each finding;
- preserve source candidate IDs, severity votes, and the union of valid anchors;
- blind the verifier to support counts and reviewer identity on its first pass;
- apply every verifier revision and remove every rejected candidate;
- require every retained finding to contain ID, severity, an allowed status,
  evidence confidence, anchors, impact, minimal fix, verifier verdict,
  `revision_priority`, and panel support when the full panel completed;
  P0/P1/P2 is not a severity;
- require Fatal/Major to be verifier-confirmed or a complete
  verifier-confirmed revised finding;
- remove findings based only on preference;
- separate confirmed defects from author questions;
- ensure strengths receive the same evidence discipline as weaknesses;
- retain only the 3–7 questions most likely to change the judgment.
