# Notice and attribution

This skill is an independent implementation created for evidence-grounded
pre-submission paper review.

Its review-panel framing, severity grouping, score justification, meta-review,
and prioritized revision concepts were informed by:

- Yule Cai, **AAAI-Review-Simulator**:
  https://github.com/Yule-Cai/aaai-review-simulator-prompt

The source project is distributed under the MIT License:

```text
MIT License

Copyright (c) 2026 Yule Cai

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

The two user-provided AI review samples informed the desired level of evidence,
section-level auditing, and report readability. Their text is not redistributed
with this skill.

The source-tree `evals/` directory is development-only. Distributable `.skill`
archives must exclude it; the installation payload contains `SKILL.md`, this
notice, the files under `references/`, and `scripts/validate_review.py`.
