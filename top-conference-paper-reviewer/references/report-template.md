# Report Template

Use the paper’s terminology and the target venue’s verified field names. Keep
the formal review concise, put complete evidence in the second layer, and put
priorities in the third. Refer to finding IDs instead of repeating criticism.

# 顶会论文投稿前自审报告

## 0. 审稿范围与规则来源

- **目标会议 / 年份 / Track：**
- **审稿模式：**
- **已审材料：**
- **未提供或无法解析的材料：**
- **官方规则来源：** `[页面名称](URL)`，规则年份，检索日期
- **规则回退：** 无 / 使用上一年规则（provisional）/ 通用顶会标准
- **外部检索范围：** 精确 query、已打开的一手 URL、检索日期与 pre-cutoff/later 分类；较长时可放可审计附表
- **Review panel：** requested=3；completed=；failed=；degraded=yes/no
- **统一 reviewer prompt：** SHA-256 或无歧义短前缀
- **独立 verifier：** completed / partial after failed retry / unavailable
- **Verifier decisions：** `confirmed=n; revised=n; unverified=n; rejected=n`
- **Repair-ready bundle：** not requested / emitted and validated / unavailable
- **覆盖限制：**

Repair-ready reports include exactly one machine-readable line, derived from
the retained ledger and sorted by numeric finding ID with no spaces after
commas:

```text
Priority projection: P0=[F-001,F-002]; P1=[F-003]; P2=[]
```

Include this line in `formal-review-only` output too. Do not hand-edit it.

## 第一层：正式模拟审稿

### 1. Paper Summary

用一段话准确说明问题、方法、主要证据和贡献。不要加入论文未声明的动机或结果。

### 2. Evidence-backed Strengths

列出真正影响审稿判断的 3–6 项优点。每项给出简短证据定位。

### 3. Main Weaknesses

按影响排序，通常保留 3–7 项。格式：

#### [F-001] 问题标题 — Major

- **状态 / 证据置信度：**
- **Panel support / verifier：** `2/3 majority` / `confirmed`
- **证据摘要：** 只列最关键定位；完整证据见 Issue Register
- **问题及审稿影响：** 一段简述
- **最小修复：** 一句话并引用详细条目

`Fatal` 单独置顶。不要在这里堆叠 typo；它们进入详细附录。
不要在本节复制 Issue Register 的完整字段。

### 4. Questions for Authors

只列能改变正确性、严重度、评分或必要修改的 3–7 个问题。不要把建议伪装成问题。

### 5. Venue-form Scores

若已核验会议表单，使用其原生字段、选项和尺度，并在表格后给出证据化理由。
每个评分字段同时披露三个 reviewer 的原始值或分类投票，以及 verifier
检查后的最终值。最终值是证据化判断，不是机械多数票。

若没有可核验的会议表单，使用下列通用字段：

| Dimension | Score | Rationale |
|---|---:|---|
| Technical soundness | 1–5 | |
| Experimental quality | 1–5 | |
| Novelty | 1–5 | |
| Significance | 1–5 | |
| Clarity | 1–5 | |
| Reproducibility | 1–5 | |
| Overall readiness | 1–5 | |
| Reviewer confidence | 1–5 | |

- **Why not higher：**
- **Why not lower：**

不要把通用尺度称为会议官方尺度，不输出录用概率。

### 6. Meta-review

- **Overall assessment：**
- **Panel score distribution：**
- **Verified strengths：**
- **Unanimous/majority weaknesses：**
- **Verified isolated findings：**
- **Reviewer disagreement：**
- **Most decision-relevant issue：**
- **Rebuttal/clarification potential：** high / medium / low，并解释哪些问题能靠澄清解决、哪些需要新证据。
- **Qualitative readiness：** ready / borderline / not ready；若会议表单要求 recommendation，则同时给 venue-native 选项。

若少于三个 reviewer 完成，改写为 “Degraded review observations”，不得使用
consensus、majority 或 unanimous。

## 第二层：详细证据审计

在 `formal-review-only` 模式省略本层。

### 7. Claim–Evidence Matrix

| Claim ID | Paper claim | Supporting evidence | Contradicting/missing evidence | Assessment |
|---|---|---|---|---|

覆盖所有 central claims，但不要罗列普通背景句。

### 8. Issue Register

按论文逻辑或 section 分组。Issue Register 是完整 finding 字段（包括
panel/verifier provenance）的唯一来源；不要在它之前再复制一张同内容的
provenance 表。每个 finding 使用：

#### [F-xxx] 标题

- **Dimension：**
- **Severity / Status / Evidence confidence：**
- **Revision priority：** `P0 | P1 | P2`
- **Panel support / Support level：**
- **Source candidates / Severity votes：**
- **Verifier verdict：**
- **Affected claim：**
- **Evidence anchors：**
- **Counter-evidence checked：**
- **Issue：**
- **Why it matters：**
- **Minimal fix：**

建议分组：

- Introduction / positioning / claims
- Method / algorithm / implementation
- Theory / proofs
- Experiments / statistics / reproducibility
- Figures / tables / numeric consistency
- Related work / novelty
- Writing / references / compliance
- Ethics / privacy / safety / limitations

没有问题的分组可以省略。只有在完成相关检查后才能写“未发现显著问题”。

### 9. External Literature and Baseline Audit

| External work | Primary source | Relation to this paper | Already discussed? | Timing/cutoff | Review implication |
|---|---|---|---|---|---|

区分“应补充比较”“应重新定位 novelty”“仅作为投稿后出现的相关方向”。

### 10. Unverified Items and Review Limitations

列出因材料缺失、解析失败、未执行代码、数据不可得、外部来源不足或专业边界而无法确认的事项。不要让这些事项在别处伪装成 confirmed defects。

同时汇总 verifier 处理结果：confirmed、revised、unverified、rejected 的数量。
作者可见报告不得列出 rejected candidate 的 ID、内容或删除原因；这些只保留在
development-only panel ledger。

## 第三层：修订路线

在 `formal-review-only` 模式省略本层。

### 11. P0 — Must Fix Before Submission

仅列不修会维持 fatal/major 风险的问题。引用 finding ID 和最小可交付修复；
不要复制证据与影响段落。本节必须逐项投影 ledger 中
`revision_priority=P0` 的 finding；本节出现的 F-ID 集合必须与 ledger
精确相等，不得在写报告时重新分类。

### 12. P1 — Strongly Recommended

逐项投影 ledger 中 `revision_priority=P1` 的 finding；F-ID 集合必须精确相等。

### 13. P2 — Polish

逐项投影 ledger 中 `revision_priority=P2` 的 finding；F-ID 集合必须精确相等。

### 14. 最小新增实验包

仅在实验是主要瓶颈时给出。优先选择能同时回答多个 major concern 的最小实验，不生成愿望清单。

### 15. Deadline Plan

只有用户给出明确截止时间时生成。按真实可用天数和依赖顺序安排，不默认七天。

## Mode adaptations

- **Quick:** reviewer=1、verifier=1；保留 0–6、10–13，把 skipped checks
  写入第 0 和第 10 节；不得输出 panel consensus 或 `n/3`。
- **Formal-review-only:** 仍运行 reviewer=3、verifier=1，输出第 0–6 和第 10 节。
- **Offline:** 保留完整结构，但外部文献部分只写未经核验的研究方向，并明确不能判定具体漏引。
- **English:** 翻译标题和解释；保留 venue-native form labels、paper quotes、titles, and technical terms where clarity benefits.
