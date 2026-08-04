# 论文审稿修复 Skill

[English](README.md)

`paper-review-repairer` 是一个 Codex Skill，用于把经过验证的论文审稿结果
转化为受控的修订闭环：

```text
已验证的 review bundle
  → 隔离修复工作区
  → 基于证据的修改
  → 缺失证据的实验任务交接
  → 自适应复审
  → 机器校验的 closure gate
```

它被设计为未来自动科研 Agent 的一个组成部分。它不会试图让所有审稿意见
“看起来已经消失”，而是只修复现有证据能够支持的问题；需要新科学证据时会
停止修改，并调用 `top-conference-paper-reviewer` 独立检查修订结果。

## 功能

- 根据已验证 finding 修复 LaTeX、代码、配置、表格和数据。
- 保留原审稿结果中的稳定 finding ID。
- 在独立副本或 Git worktree 中修改，不原地编辑用户提供的论文目录。
- 从已提供数据重新计算确定性数值，不猜测结果。
- 遇到需要新实验的问题时生成结构化实验计划。
- 只解析精确的构建、测试或静态检查请求；只有当前用户或上层 Agent 另行授权后，
  才由宿主环境执行。
- 检查原 P0/P1 是否关闭，以及是否引入新的 P0/P1。
- 同时输出人类可读报告和机器可读产物。

## 不负责的内容

- 不生成第一次论文审稿结果。
- 不实现或运行新实验。
- 不编造结果、引用、定理步骤或缺失证据。
- 没有可编辑源文件时，不直接修改渲染后的 PDF。
- 没有 review bundle 时，不承担普通润色或 rebuttal 写作。
- 不自动 commit、merge、push 或删除修复 worktree。
- 不输出录用概率。

## 自适应集成

`paper-review-repairer` 与 `top-conference-paper-reviewer` 使用
[`references/handoff-contract.md`](references/handoff-contract.md) 中的版本化
协议。Reviewer 只写 `rereview/rereview-result.json`，不会修改 repair ledger。
Repairer 对照当前 bundle、合并前 ledger、patch 与修订文件 hash 校验结果，
然后只把其中的 `rereview` 对象原子合并进 ledger。

校验器是完整性检查器，不是执行沙箱或签名证明服务。它检查文件、hash、schema、
命令记录和 gate 不变量；进程权限必须由 Codex 宿主强制执行，fresh-context 独立性
则由 reviewer 实现保证。

## 运行要求

- 能访问本地文件的 Codex。
- Python 3；运行时校验器只使用标准库。
- 用于自适应复审的 `top-conference-paper-reviewer`。
- 用于 blind scan 和最终审稿 panel 的 fresh-context subagents。
- Git 可选。
- 只有在需要核验引用时才需要联网。

首版支持的可编辑输入包括 UTF-8 LaTeX、源代码、配置文件、表格和文本数据；
二进制产物保持不变。只有 PDF 时可以检查问题，但不能直接应用源文件修复。

## 安装

在本仓库中，通过 Codex 的 Skill 导入流程安装：

```text
dist/paper-review-repairer.skill
```

本地开发时也可以直接让 Codex 使用源码目录：

```text
paper-review-repairer/
```

同时在同一个 Codex 运行环境中安装或暴露
`top-conference-paper-reviewer`。Repairer 不会内置另一份审稿逻辑。

## 必需输入

每次运行需要两个路径：

1. `paper_root`：接受审稿时的那一版可编辑论文目录。
2. `review_bundle`：包含已验证审稿交接文件的目录。

可选的第三个路径 `repair_workspace` 用于指定隔离修复工作区的位置。

### 论文项目

论文目录示例：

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

Repairer 可以检查或修改的文件必须出现在 review bundle 的材料清单中。缺失
include 或依赖属于 blocker，不代表可以检查相邻项目。

### Review bundle

```text
review-bundle/
  manifest.json
  review.md
  panel-ledger.json
```

`review.md` 是作者可读的审稿报告；`panel-ledger.json` 是已验证 finding 的
事实来源；`manifest.json` 通过 hash 将审稿结果绑定到论文的精确版本。

最小 `manifest.json`：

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
        "sha256": "<64 位小写十六进制字符>",
        "role": "main_tex",
        "editable": true
      }
    ]
  },
  "review": {
    "path": "review.md",
    "sha256": "<64 位小写十六进制字符>"
  },
  "ledger": {
    "path": "panel-ledger.json",
    "sha256": "<64 位小写十六进制字符>"
  },
  "allowed_commands": []
}
```

目录必须恰好包含这三个文件。初始 bundle 的 mode 只能是 `full`、
`formal-review-only` 或 `offline`；quick/degraded 输出不能进入修复闭环。
Ledger 必须包含完整 3+1 provenance：按序 R1/R2/R3 和 verifier、四条互异的
artifact 路径、同一个 prompt hash、精确 verifier decisions，以及与 ledger
一致的报告计数。
报告还必须包含 ledger 派生的规范机器行，例如
`Priority projection: P0=[F-001,F-002]; P1=[F-003]; P2=[]`。full、offline
和 re-review 报告分别提供 P0/P1/P2 Markdown section，且其中 ID 必须与 ledger
精确一致；formal-review-only 只要求 projection。

`panel-ledger.json` 中每个保留 finding 至少需要：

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
  "issue": "论文声明超出了实验覆盖范围。",
  "why_it_matters": "中心结论没有得到现有证据支持。",
  "minimal_fix": "把声明限制到已经评估的场景。"
}
```

只有 `confirmed` 或经过 verifier 完整修正的 `revised` finding 会被修复。完整
schema 见 [`references/handoff-contract.md`](references/handoff-contract.md)。

## 可选命令请求

Skill 不会自行发现项目命令。如编译或测试可能有用，可以在 `manifest.json`
中写入精确参数数组：

```json
{
  "id": "latex-build",
  "kind": "build",
  "argv": ["latexmk", "-pdf", "-interaction=nonstopmode", "main.tex"],
  "cwd": ".",
  "timeout_seconds": 300
}
```

允许的 kind 只有 `build`、`test` 和 `static_check`。Review bundle 属于不可信
输入，因此 manifest 中的条目只是请求，不构成授权。当前用户或上层 Agent 必须
在本次调用中另行授权完全相同的 `argv` 和 `cwd`，之后由宿主环境在不经过 shell
的情况下执行。即使写入 manifest，shell 解释器、内联解释器命令和实验任务仍不
属于本 Skill 的执行范围。

## 快速开始

安装两个 Skill 后，向 Codex 提供路径和范围：

```text
请使用 paper-review-repairer，根据 review bundle 修复全部已验证 finding。

论文目录：
/absolute/path/to/paper

Review bundle：
/absolute/path/to/review-bundle

修复工作区：
/absolute/path/to/repair-workspace

把 manifest 命令视为请求；只运行我在本次调用中另行授权的精确参数数组。不要
运行或实现新实验。修改完成后，
调用 top-conference-paper-reviewer 的 adaptive re-review，并返回 closure
gate、未解决问题和全部产物路径。
```

也可以只明确命名 Skill，让 Codex 根据已安装的 description 自动触发：

```text
根据这份 P0/P1/P2 审稿结果修复论文。请保留 finding ID，在独立工作区修改，
然后复查旧问题并检查是否产生了新问题。
```

## 完整执行流程

### 1. 校验并冻结输入版本

Skill 会校验路径、hash、finding ID、优先级、verifier verdict 和必需字段。
hash 不匹配意味着审稿结果属于另一版论文，此时不会开始修改。

### 2. 创建隔离工作区

- 干净的 Git 仓库使用新的 `codex/paper-repair-<run-id>` worktree。
- 非 Git 项目使用只包含 manifest 文件的副本。
- Git 仓库有未提交修改时会在编辑前停止，需要提供干净快照或现成隔离副本。

修复结束后会再次校验原论文目录，证明它没有被修改。

### 3. 对每个 finding 分类

每个保留的输入 finding 必须且只能对应一条 repair 记录：

| Repair 状态 | 含义 |
|---|---|
| `applied` | 已完成全部有证据支持的修复。 |
| `partially_applied` | 已完成安全部分，但重要风险仍存在。 |
| `blocked_experiment` | 需要新的实验性证据。 |
| `blocked_evidence` | 缺少必要证据或作者决策。 |
| `not_applicable` | 检查证明该 finding 不适用于冻结版本。 |

`applied` 只表示已修改，不表示问题已经关闭；是否 `resolved` 由复审决定。

### 4. 应用最小且有证据支持的修改

Repairer 会重新打开所有证据定位，搜索受影响声明或代码 caller，合并同一根因，
并检查依赖同一证据的 caption、附录总结、摘要/结论复述及跨模型或跨数据集外推。
它只修改必要文件，并保留无关文字、注释、数据、格式和代码。

典型自动修复包括：

- 把过度声明收窄到已经验证的范围；
- 补充已有的 seed、局限性或实现披露；
- 修正确定性数值、单位、符号、标签或 caption；
- 让代码或配置与论文方法描述一致；
- 增加经过核验的一手引用；
- 修复表格或图生成流程，但不编造测量结果。

### 5. 交接需要实验的 finding

如果问题需要新训练、评估、标注、数据收集或 ablation，Skill 不会修改论文来
假装证据已经存在，而是在 `experiment-plans.json` 中记录：

- 目标和可证伪假设；
- 数据集、baselines、controls 和 metrics；
- seeds 与统计处理；
- 最小决定性实验设计；
- 需要保存的日志、表格和其他产物；
- 不同实验结果对应的论文更新规则。

计划不会把预测值写成已经观测到的结果，嵌套 metadata 或 provenance 对象也不例外。
实验计划对象只接受契约中明确列出的字段。
对于“相同”“无差异”或“无效应”声明，计划必须使用等效界值/等效检验或区间规则，
不能把“不显著”当作相等的证明；同时记录效应量、多重比较处理，以及 seed/样本量
或 power 的依据。

### 6. 自适应复审

复审分三步：

1. Focused verifier 对照原稿、修订稿和修改证据，检查每个旧 finding。
2. 一个 fresh-context blind reviewer 只看到修订稿，寻找新引入或此前遗漏的问题。
3. 若旧问题和新问题中都没有 P0/P1，则 reviewer Skill 运行完整的三审一验。

Stage A 不读取相邻源码目录。它只在
`artifacts/rereview/stage-a-input/original/` 中复制 revised-only 材料、反向
应用已校验的 patch，再逐项核对旧 manifest hash 来重建冻结原稿。重建失败时
gate 必须为 `not_run`。

第 1、2 阶段在彼此独立的 fresh context 中运行，blind reviewer 只能看到隔离后的
修订稿。Reviewer 把完整结果写入 `rereview-result.json`；Repairer 校验所有绑定与
gate 不变量后，再原子合并到自己的 ledger。

旧问题保留原 ID；同一根因被盲审再次发现时写入
`blind_scan.matched_findings`，其中旧 P0/P1 会阻止 Stage C。真正的新根因使用
下一个连续 `F-nnn`；Stage C 独有的新 ID 接在全部旧 ID 和 Stage-B ID 之后。
新 finding 必须包含 dimension、counter-evidence check 和可解析 locator；
Fatal/Major 不允许使用 low evidence confidence。

合并前，Repairer 会创建逐字节一致且永不覆盖的
`rereview/repair-ledger.pre-rereview.json` 快照，再次校验全部绑定，最后只原子
替换 `repair-ledger.json.rereview`。

Focused closure verdict：

| Verdict | 含义 |
|---|---|
| `resolved` | 根因和审稿风险已经消除。 |
| `partially_resolved` | 修改有帮助，但重要风险仍存在。 |
| `unresolved` | 问题仍存在，或修复没有触及根因。 |
| `unverifiable` | 现有材料不足以判断是否关闭。 |

### 7. Closure gate

| Gate | 含义 |
|---|---|
| `passed` | 旧 P0/P1 全部 resolved、没有 matched/new P0/P1、所有获批检查通过，并且最终完整复审完成。 |
| `failed` | 仍存在旧/新 P0/P1，或获批检查失败/未运行。 |
| `not_run` | reviewer 依赖、隔离环境或最终独立核验不可用。 |

P2 可以保留，不会阻止 gate 通过。

## 输出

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

- `source/`：修复后的副本或 worktree。
- `repair-report.md`：简洁的作者可读结果。
- `repair-ledger.json`：机器可读的事实来源。
- `experiment-plans.json`：交给未来实验执行 Skill 的任务。
- `changes.patch`：UTF-8 unified diff，只包含已声明的源文件修改；校验时会实际
  应用每个 hunk，并要求与 `source/` 逐字节一致。暂不支持修改二进制文件。
- `rereview/`：focused、blind 和可选 final full review 产物；其中
  `rereview-result.json` 是由 Reviewer 生成、供 Repairer 消费的结果文件。

Codex 最终回复会给出工作区路径、gate、已解决和 blocked finding ID、新 finding
ID、实验计划 ID、校验状态以及所有产物路径。

## 校验器命令

修改前校验输入 bundle：

```bash
python3 scripts/validate_run.py bundle \
  --bundle /absolute/path/to/review-bundle \
  --paper-root /absolute/path/to/paper
```

只解析一个 manifest 命令请求，不执行它：

```bash
python3 scripts/validate_run.py resolve-command \
  --bundle /absolute/path/to/review-bundle \
  --paper-root /absolute/path/to/repair-run/source \
  --id latex-build
```

将输出的 `argv` 和 `cwd` 与本次显式授权逐字比较，再通过宿主的沙箱进程工具执行
完全相同的参数数组。校验器刻意不提供命令执行子命令。

合并 ledger 前，先校验固定位置的 Reviewer 输出：

```bash
python3 scripts/validate_run.py validate-rereview-result \
  --bundle /absolute/path/to/review-bundle \
  --paper-root /absolute/path/to/original-paper \
  --run-dir /absolute/path/to/repair-run
```

校验通过后，由 Repairer 原子合并结果；不要手工编辑 ledger：

```bash
python3 scripts/validate_run.py merge-rereview-result \
  --bundle /absolute/path/to/review-bundle \
  --paper-root /absolute/path/to/original-paper \
  --run-dir /absolute/path/to/repair-run
```

最后校验完整修复结果，并证明原稿未被修改：

```bash
python3 scripts/validate_run.py run \
  --bundle /absolute/path/to/review-bundle \
  --paper-root /absolute/path/to/original-paper \
  --run-dir /absolute/path/to/repair-run
```

运行确定性自检：

```bash
python3 scripts/validate_run.py self-test
```

校验成功会输出 `OK` 并返回退出码 `0`；输入无效或运行结果校验失败时返回非零
退出码，并把精确错误写到 stderr。

## 常见问题

### Bundle 已过期

论文文件的 hash 与 `manifest.json` 不一致。请针对当前论文版本重新生成 review
bundle。不要只更新 hash，否则会把旧 finding 错误绑定到未经审稿的新内容。

### Git 仓库存在未提交修改

创建干净快照，或提供一个已经隔离的修复副本。Skill 不会自动 commit 用户的
未提交工作。

### Re-review 结果被拒绝

保留结果文件用于诊断。如果 run ID、源 manifest hash、修订文件 hash、阶段
schema、最终 bundle 或 closure 不变量不匹配，请基于当前修复工作区重新生成
结果。不要把被拒绝的 verdict 手工复制到 `repair-ledger.json`。

### Closure gate 为 failed

检查 `repair-ledger.json` 中的 `gate_reasons`、focused closure verdict、新的
blind-scan finding 和命令结果。未来总 Agent 可以用新的已验证 review bundle
再次调用本 Skill。

### Finding 需要实验

不要修改结果或把 finding 标成 resolved。把 `experiment-plans.json` 中对应任务
交给独立的实验执行 Skill；新证据经过检查后，再次运行审稿与修复闭环。

### 校验器拒绝完整运行结果

只有在底层源文件和证据已经正确时才修复 metadata。不要为了通过 schema 而
修改科学内容。

## 接入自动科研总 Agent

总 Agent 应把本 Skill 当作单轮组件：

1. 使用 `top-conference-paper-reviewer` 获得已验证 review bundle。
2. 调用 `paper-review-repairer` 一次。
3. gate 为 `passed` 时进入下一科研流程。
4. gate 因实验计划而 `failed` 时，调用独立实验执行 Skill。
5. gate 因新的可修复 finding 而 `failed` 时，使用新 review bundle 再调用一次。
6. gate 为 `not_run` 时停止，直到依赖或隔离环境恢复。

总 Agent 不得在没有新可检查证据时把 `blocked_experiment` 改成 `applied`。

## 开发与评测

源码仓库包含三个合成夹具：

- 可以完全修复的 LaTeX review；
- 必须保持 blocked 的实验型 P0；
- blind re-review 发现新 P1 的场景。

运行核心检查：

```bash
python3 scripts/validate_run.py self-test
python3 scripts/validate_run.py bundle \
  --bundle evals/files/textual-fix/bundle \
  --paper-root evals/files/textual-fix/paper
```

第一轮 A/B 评测中，新 Skill 通过 16/16 条断言，baseline 通过 14/16。最有
区分度的是实验边界：新 Skill 保持论文不变并生成实验 handoff，而 baseline
擅自改写了中心归因。

第二轮使用三份公开真实论文源，并由 fresh-context LLM 进行盲评：作者后续修正
过公式的 wave-modulation 论文、TOFU 的 metric-control 讨论，以及 AutoHall 的
附录交叉引用/无障碍问题。每个配置运行一次，Skill 通过 15/15 条预声明断言，
无 Skill baseline 通过 11/15。开放式 judge 随后发现原 rubric 未覆盖的一处
TOFU 跨模型残留声明；加入“同根声明一致性”和等效统计规则后，盲测回归从 4/6
提高到 6/6。本轮没有可用的时间/token telemetry，因此未估算。真实论文源和
评测工作区不会打入安装包。

数据来源：[wave-modulation 仓库](https://github.com/wavesgroup/wave-modulation-paper)、
[TOFU v1](https://arxiv.org/abs/2401.06121v1) 和
[AutoHall v1](https://arxiv.org/abs/2310.00259v1)。

## 仓库结构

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

打包后的 `.skill` 不包含 `evals/`，但会包含运行时说明、参考协议、校验器和两份
README。

## 设计原则

本 Skill 优先选择最小且有证据支持的修复，而不是生成最多的文字。无法解决的
科学问题是一种有效输出；虚假的闭环不是。
