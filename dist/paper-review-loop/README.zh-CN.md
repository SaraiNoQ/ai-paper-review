<div align="center">

# Paper Review Loop

**面向科研论文的「审稿 → 修复 → 独立复审 → 证据门控」闭环**

[![版本](https://img.shields.io/badge/版本-0.1.0-6c5ce7)](#)
[![Codex](https://img.shields.io/badge/Codex-原生插件-111827)](#)
[![运行时](https://img.shields.io/badge/运行时-Python_3_标准库-3776ab)](#)
[![实验策略](https://img.shields.io/badge/实验-绝不自动运行-d63031)](#)

[English](README.md) · [简体中文](README.zh-CN.md)

</div>

`paper-review-loop` 是一个 Codex 原生插件，把两个 Skill 组合成可审计的论文
修订闭环：

- **`top-conference-paper-reviewer`** 执行基于证据的独立三审一验，并生成
  受材料哈希约束的审稿 bundle。
- **`paper-review-repairer`** 在隔离副本中修复问题、保留 finding ID、为缺失
  证据生成实验计划但不运行实验，随后发起自适应复审。

> [!IMPORTANT]
> Gate 通过只表示本轮提供且受哈希绑定的材料通过了闭环检查，不代表论文一定
> 被接收，也不代表整篇论文已经达到投稿状态。

## 为什么需要它

大多数审稿助手在“列出问题”之后就结束了。Paper Review Loop 会把经过验证的
finding 转化为受控修订，同时拒绝用措辞包装掩盖那些真正需要新科学证据的问题。

| 能力 | 具体行为 |
| --- | --- |
| 独立审稿 | 三个 fresh-context reviewer 加一个 verifier，不伪造共识 |
| 可修复交接 | 稳定 `F-nnn`、优先级、证据定位、minimal fix 和 SHA-256 绑定 |
| 安全修复 | 只修改隔离副本或干净 Git worktree，不原地修改用户原稿 |
| 实验交接 | 缺少证据时输出结构化计划，不写实验代码、不运行实验 |
| 自适应复审 | 旧问题定向核验，加只看修订稿的独立盲审 |
| 诚实门控 | 只要旧或新增 P0/P1 尚存，就不启动最终审稿 |

## 工作原理

```mermaid
flowchart LR
    A["论文源文件"] --> B["完整三审一验"]
    B --> C["paper-review-bundle/v1"]
    C --> D["隔离修复"]
    D --> E["Stage A：旧问题关闭核验"]
    D --> F["Stage B：只看修订稿的盲审"]
    E --> G{"仍有旧或新增 P0/P1？"}
    F --> G
    G -- 有 --> H["Gate 失败 · 交接实验或证据任务"]
    G -- 无 --> I["Stage C：全新三审一验"]
    I --> J{"最终仍有 P0/P1？"}
    J -- 有 --> H
    J -- 无 --> K["Gate 通过"]
```

一次调用只执行**一轮修复**。补充实验或证据后，由作者或上层科研 Agent 决定
是否开启下一轮，避免 Skill 内部无限循环。

## 五分钟上手

### 第一步：安装

仓库的 `dist/` 目录包含全部交付物：

```text
dist/
  paper-review-loop/                     原生插件目录
  paper-review-loop.zip                  原生插件压缩包
  top-conference-paper-reviewer.skill    独立审稿 Skill
  paper-review-repairer.skill            独立修复 Skill
```

可以通过已配置的本地 Codex marketplace 安装组合插件，也可以分别导入两个
`.skill` 文件。本地开发时可直接暴露 `dist/paper-review-loop/`。安装后请创建
一个**新的 Codex 任务**，让 Codex 重新加载 Skill catalog。

运行要求：

- 能访问本地文件的 Codex；
- 用于确定性校验的 Python 3；
- LaTeX、代码、配置、表格或文本数据等可编辑源文件；
- 只有 PDF 时可以审查，但无法直接应用源文件修复。

### 第二步：生成可修复的审稿 bundle

使用绝对路径，并指定 `full` 与 `emit_bundle=true`：

```text
使用 top-conference-paper-reviewer 审查以下论文。

论文目录：/absolute/path/to/paper
目标会议：NeurIPS 2027 main track
模式：full
emit_bundle：true
Bundle 输出：/absolute/path/to/review-run/initial-review

不要运行论文代码或实验。
allowed_commands：[]
```

Reviewer 会执行三个独立 reviewer 加一个独立 verifier，并生成：

```text
review-run/
  initial-review/
    manifest.json          材料相对路径与 SHA-256
    panel-ledger.json      retained finding 的唯一真源
    review.md              作者可读的审稿报告
  initial-review-audit/
    reviewers/             不可变的 R1/R2/R3 产物
    verifier/              独立 verifier 产物
```

这一步完成后不要修改论文。任何材料哈希变化都会让 bundle 过期，Repairer
会立即停止。`quick`、partial 或 degraded review 不能生成 repair-ready bundle。

### 第三步：修复并自动复审

把审稿时的精确论文版本与 bundle 交给 Repairer：

```text
使用 paper-review-repairer 修复以下论文。

原论文目录：/absolute/path/to/paper
Review bundle：/absolute/path/to/review-run/initial-review
修复运行目录：/absolute/path/to/repair-run

执行一轮修复并运行 adaptive re-review。
不要修改原论文目录。
不要实现或运行新实验。
不要编造结果、数字、引用或证明步骤。
不要 commit、merge 或 push。
```

输出是一个自包含的修复运行：

```text
repair-run/
  source/                              隔离后的修订稿
  artifacts/
    repair-report.md                   作者可读的修复总结
    repair-ledger.json                 每个 finding 的权威状态
    changes.patch                      可重放 unified patch
    experiment-plans.json              缺失证据的实验计划
    rereview/
      repair-ledger.pre-rereview.json  合并前不可变快照
      stage-a-result.md                旧 finding 关闭核验
      stage-b-result.md                revised-only 独立盲审
      rereview-result.json             Gate 与各阶段结果
      final/                           仅 Stage C 运行时存在
      final-audit/                     最终三审一验 provenance
```

### 第四步：查看结果

先阅读 `repair-report.md`，再检查
`rereview/rereview-result.json` 中的机器可读 gate：

| 结果 | 含义 | 下一步 |
| --- | --- | --- |
| `closure_gate.status = passed` | 旧 P0/P1 全部关闭、无新增 P0/P1、授权验证通过、最终三审一验完成 | 人工检查并自行应用 `changes.patch` |
| `closure_gate.status = failed` | 仍有科学问题或验证 blocker | 查看未关闭 finding 与 `experiment-plans.json` |
| `closure_gate.status = not_run` | 完整性、依赖、原稿重建或输入校验阻止了复审 | 修复报告中的输入问题后重试 |

Gate 失败通常是有价值的科研结论，不等于工具崩溃。P2 可以在 gate 通过时保留。

## 一句话运行完整闭环

当两个 Skill 都已安装，可以使用：

```text
使用 paper-review-loop 处理 /absolute/path/to/paper。
目标会议为 NeurIPS 2027 main track。
将全部输出写入 /absolute/path/to/paper-review-run。

先执行完整独立三审一验并生成 v1 repair bundle；再在隔离工作区中只修复
confirmed 或 revised finding，最后执行 adaptive re-review。不要运行实验、
编造证据、修改原稿或自动提交。请诚实报告 closure gate。
```

如果需要最强的过程控制，建议使用上面的两步提示词。这样初审快照与修复过程
之间的不可变边界更清楚。

## 审稿与修复模式

| 模式 | 审稿配置 | 可生成 repair-ready bundle |
| --- | --- | --- |
| `full` | 3 reviewer + 1 verifier | 可以，需要 `emit_bundle=true` |
| `formal-review-only` | 完整 3+1，精简作者输出 | 可以，需要 `emit_bundle=true` |
| `offline` | 不联网核验的完整 3+1 | 可以，需要 `emit_bundle=true` |
| `quick` | 压缩 reviewer + verifier | 不可以 |
| degraded | 无法保证独立性 | 不可以 |
| `re-review` + `adaptive` | focused + blind，再按条件运行完整 3+1 | 消费修复 handoff |

## Closure gate 规则

只有四个条件全部成立时才能通过：

1. 所有原 P0/P1 都是 `resolved`；
2. 盲审没有新增 P0/P1；
3. 当前用户明确授权的所有验证命令都通过；
4. 最终独立三审一验完成，且没有 P0/P1 或 independence degradation。

Stage A 从修订副本反向应用已校验 patch 重建原稿，再与旧 manifest 核对。
Stage B 只接收独立的修订材料目录，看不到旧 review、finding ID、patch 或 repair
ledger。任一阶段发现 P0/P1 风险，Stage C 都会记录为
`not_run_gate_failed`，并且不会真正启动。

## 安全边界

Paper Review Loop 明确**不会**：

- 实现、运行或虚构实验；
- 编造数值、引用、证明步骤或缺失证据；
- 原地修改用户提供的论文目录；
- 从 Makefile、项目脚本或论文正文推断可执行命令；
- 自动 commit、merge、push，或把 patch 应用回原稿；
- 撰写 rebuttal 或预测录用概率。

`allowed_commands` 默认为 `[]`。只有当前用户明确授权了完全相同的 argv 与 cwd，
构建、测试或静态检查命令才可能执行。即使列入白名单，实验型命令仍然禁止。

## 从源码构建

构建只依赖 Python 标准库：

```bash
python3 paper-review-loop/scripts/build.py
```

开发时可使用独立输出目录：

```bash
python3 paper-review-loop/scripts/build.py \
  --output /tmp/paper-review-loop-dist
```

运行校验：

```bash
python3 top-conference-paper-reviewer/scripts/validate_review.py --self-test
python3 paper-review-repairer/scripts/validate_run.py self-test
python3 paper-review-loop/evals/validate_integration.py self-test
python3 /path/to/plugin-creator/scripts/validate_plugin.py \
  dist/paper-review-loop
```

构建器使用显式运行时白名单，并拒绝缺失文件和符号链接。Eval、公开论文、PDF、
生成工作区与 Python 缓存都不会进入发布包。

## 真实集成结果

`evals/evals.json` 中的无 mock 测试同时覆盖成功与诚实失败：

| 测试 | 预期行为 | 结果 |
| --- | --- | --- |
| Controlled closure | 修复两个已有证据支持的问题并完成最终 3+1 | Gate 通过 |
| TOFU `2401.06121v1` | 保留数字、规划缺失的等价证据、提前停止 | Gate 正确失败 |
| Wave `55ed9e5…` | 在查看作者 oracle 前完成 source-only 闭环 | Gate 诚实失败；fresh judge 5/5 |

三条确定性集成验证全部通过，所有原始输入目录均保持不变。这些结果是一轮协议
验收，不是模型质量的统计性基准。

## 常见问题

<details>
<summary><strong>Repairer 提示 review bundle 已过期</strong></summary>

论文在审稿后发生了变化。请恢复审稿时的精确快照，或者重新执行带
`emit_bundle=true` 的完整审稿。不要手工修改 manifest hash。

</details>

<details>
<summary><strong>没有生成 repair-ready bundle</strong></summary>

确认使用了 `full`、`formal-review-only` 或 `offline`，设置了
`emit_bundle=true`，而且三个 reviewer 与 verifier 都完成了任务。`quick` 与
degraded run 按设计不能生成该 bundle。

</details>

<details>
<summary><strong>为什么 Stage C 没有运行</strong></summary>

检查 `rereview-result.json`。只要旧 P0/P1 未完全解决、盲审发现 P0/P1，或用户
授权的验证命令没有通过，Stage C 就会被有意跳过。

</details>

<details>
<summary><strong>论文确实需要新消融或统计检验</strong></summary>

Repairer 会记录 `blocked_experiment` 或 `partially_applied`，并把结构化计划写入
`experiment-plans.json`。请在独立且明确授权的实验流程中执行，更新论文后再开启
一轮审稿闭环。

</details>

## 更多文档

- Reviewer 协议：`skills/top-conference-paper-reviewer/references/panel-protocol.md`
- Repair 协议：`skills/paper-review-repairer/references/repair-protocol.md`
- Handoff schema：`skills/paper-review-repairer/references/handoff-contract.md`
- 英文指南：[README.md](README.md)
