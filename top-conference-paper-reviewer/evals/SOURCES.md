# Public evaluation sources

The executor receives only the manuscript file and the eval prompt. Public
reviews, meta-reviews, and decisions are reserved for the independent judge.

## 1. TOFU

- Title: *TOFU: A Task of Fictitious Unlearning for LLMs*
- Venue: COLM 2024
- OpenReview forum: https://openreview.net/forum?id=B41hNBoWLo
- Frozen executor manuscript: https://arxiv.org/pdf/2401.06121v1
- Version date: 2024-01-11 (arXiv v1; no earlier public revision found)
- Review-version certainty: pre-review public version, but not proven byte-identical
  to the COLM submission.
- Downloaded: 2026-07-31 (Asia/Singapore)
- SHA-256: `b747069131e44f1f07b8984dc2762ecc0c2e84ddf25af029a0ca3c1476b61a4b`
- Intended role: strong accepted benchmark paper; tests false-positive burden,
  evidence precision, baseline/evaluation analysis, and score calibration.
- Local manuscript: `files/tofu-submission.pdf`

## 2. AutoHall

- Title: *AutoHall: Automated Hallucination Dataset Generation for Large Language Models*
- Venue: ICLR 2024 submission
- OpenReview forum: https://openreview.net/forum?id=LlG0jR7Yjh
- Frozen executor manuscript: https://arxiv.org/pdf/2310.00259v1
- Version date: 2023-09-30 (arXiv v1; later v2 postdates public reviews)
- Review-version certainty: uploaded shortly after the ICLR submission date, but
  not proven byte-identical to the submitted PDF.
- Downloaded: 2026-07-31 (Asia/Singapore)
- SHA-256: `9f76597f13a920fc7b94057bc1af94c3eafffce22391add80d7948787f22fc59`
- Intended role: rejected paper with substantive methodological and empirical
  concerns; tests issue recall and severity calibration.
- Local manuscript: `files/autohall-submission.pdf`

## 3. Estimating Fréchet bounds for validating programmatic weak supervision

- Later OpenReview title: *Weak Supervision Performance Evaluation via Partial
  Identification*
- Venue: NeurIPS 2024
- OpenReview forum: https://openreview.net/forum?id=VOVyeOzZx0
- Frozen executor manuscript: https://arxiv.org/pdf/2312.04601v1
- Version date: 2023-12-07 (arXiv v1; later v2 postdates public reviews)
- Review-version certainty: clearly predates NeurIPS review and also identifies
  a NeurIPS 2023 workshop version; it may omit changes made for the 2024 main
  conference submission.
- Downloaded: 2026-07-31 (Asia/Singapore)
- SHA-256: `88a9bc38de206413f9e6fc7a0f9d50b744268fa7a5603bac6fb0d9aeb86b636a`
- Intended role: theory-heavy accepted paper; tests theorem/proof discipline,
  applicability analysis, and avoidance of fabricated mathematical errors.
- Local manuscript:
  `files/weak-supervision-partial-identification-submission.pdf`

## Version discipline

Prefer the earliest public manuscript revision that preceded official reviews.
The three fixtures above use arXiv v1 rather than attempting to reconstruct a
private conference upload. Author names and arXiv layout are fixture artifacts:
executors must treat anonymity, page limits, and conference-template compliance
as unverifiable, not as violations.

For each replacement file, record:

- source URL;
- OpenReview note or revision identifier when available;
- download timestamp;
- SHA-256;
- whether it is certainly the reviewed revision or only the earliest retrievable
  public version.

If the reviewed revision cannot be established, keep the case but label that
limitation in the judge metadata. Do not score an issue as missed when it may
have been fixed between the reviewed and retrieved versions.

## Leakage controls

- Do not include forum reviews, decisions, paper ratings, or review-derived
  search terms in executor prompts.
- Ask executors not to search the target title/authors or open the paper’s own
  OpenReview/arXiv page, later revisions, reviews, rebuttal, meta-review, or
  decision.
- Treat any executor run that crosses one of those boundaries as contaminated
  and rerun it from a fresh context.
- External related-work search may use the manuscript, cited papers, proceedings,
  arXiv, and official benchmark pages.
- The judge may use public reviews as non-exhaustive reference evidence; a
  generated finding can still be valid if it is independently grounded in the
  manuscript.
