# Paper Review Loop

`paper-review-loop` 将两个 Codex Skill 打包为一个原生插件：

- `top-conference-paper-reviewer` 生成证据驱动的审稿结果以及受哈希绑定的
  `paper-review-bundle/v1`。
- `paper-review-repairer` 在隔离工作区修复已验证 finding，并依次进行定向
  closure、独立盲审，以及条件满足时的完整复审。

每次调用只执行一轮修复。本工具不会运行实验、编造结果、自动提交修复分支
或合并修改。

## 构建

构建只依赖 Python 3。在仓库根目录运行：

```bash
python3 paper-review-loop/scripts/build.py
```

开发期间可以输出到隔离目录：

```bash
python3 paper-review-loop/scripts/build.py --output /tmp/paper-review-loop-dist
```

缺少必要运行文件或遇到符号链接时，构建会直接失败。输出为：

```text
dist/
  paper-review-loop/                     原生插件目录
  paper-review-loop.zip                  原生插件压缩包
  top-conference-paper-reviewer.skill    独立 reviewer Skill
  paper-review-repairer.skill            独立 repairer Skill
```

两个 `.skill` 都以 Skill 名称作为压缩包顶层目录。插件和独立包只收录显式
运行时白名单及用户要求的使用文档；eval、PDF、工作区和 Python 缓存不会
进入发布包。

使用 Codex 官方插件校验器检查 staging：

```bash
python3 /path/to/plugin-creator/scripts/validate_plugin.py \
  /tmp/paper-review-loop-dist/paper-review-loop
```

可以通过已经配置的本地 Codex marketplace 安装插件目录，也可以分别安装
两个 `.skill`。安装后请创建一个新的 Codex 任务，让系统重新发现两个 Skill。

## 使用闭环

先要求 reviewer 生成完整且可修复的审稿 bundle：

```text
使用 top-conference-paper-reviewer，以 full 模式和 emit_bundle=true 审查
PAPER_ROOT，目标会议为 VENUE/YEAR/TRACK，并将 bundle 写入 OUTPUT_DIR。
不提供任何白名单命令。
```

成功 handoff 输出为：

```text
OUTPUT_DIR/
  manifest.json
  review.md
  panel-ledger.json
RUN_DIR/initial-review-audit/
  <ledger 引用的三份 reviewer artifact 和一份 verifier artifact>
```

`quick` 或降级审稿不能生成 repair-ready bundle。审稿完成后不要再修改原稿；
manifest 已通过 SHA-256 绑定所有声明材料。

然后把 bundle 交给 repairer：

```text
使用 paper-review-repairer，根据 REVIEW_BUNDLE 修复 PAPER_ROOT，
把隔离运行写入 REPAIR_RUN，并执行 adaptive re-review。
不要运行实验，不要提交或合并修改。
```

修复输出契约为：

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
        original/             reverse-patch 重建原稿
      stage-b-input/
        revised/              盲审专用 revised-only 副本
      final/                 仅 Stage C 实际运行时存在
      final-audit/           Stage C reviewer 与 verifier artifacts
```

只有旧 P0/P1 全部解决、盲审没有新增 P0/P1、所有经当前用户明确授权的验证
命令均通过，并且最终独立三审一验完整完成且没有 P0/P1 时，closure gate
才能通过。P2 可以保留。Gate 失败也是有效且可执行的结果，不能改写成成功。

验证并合并 `rereview-result.json` 之前，把当前 ledger 逐字节保存为不可变的
`artifacts/rereview/repair-ledger.pre-rereview.json`。Result 的 SHA-256
绑定这份 merge 前输入；repairer 将 `rereview` 对象合并进权威 ledger 后，
最终检查器仍可通过快照重新运行发布包中的 reviewer validator。

Stage A 不读取 live 原稿目录。先复制修订材料，再反向应用已经验证的
`changes.patch`，得到 `rereview/stage-a-input/original`；其中每个路径和
SHA-256 都必须与旧 bundle manifest 一致。重建或哈希核对失败时，将 Stage A
标为 `failed`、gate 标为 `not_run`。Trace 必须记录重建目录、
`repair-run/source` 和 patch。

Stage B 只接收 `rereview/stage-b-input/revised`，其内容必须与
`rereview-result.json.revised_materials` 完全一致。输出必须同时含有两个数组：

```json
{
  "status": "completed",
  "matched_findings": [
    {
      "id": "F-001",
      "evidence_anchors": ["main.tex:42"],
      "reason": "在不知道旧审稿的情况下仍发现相同根因。"
    }
  ],
  "new_findings": []
}
```

每个 matched row 只能包含 `id`、`evidence_anchors`、`reason`；ID 必须是唯一
旧 retained finding，且不能同时出现在 new findings。匹配到旧 P0/P1 时，
provisional gate 必须失败并跳过 Stage C。若 Stage C 运行，其独有新 finding
ID 必须在全部旧 ID 和 Stage B 新 ID 之后连续编号。

## 真实集成评测

源码中的 `evals/evals.json` 定义了三项无 mock 测试：

1. `controlled-closure-pass`：一个材料完整的微型 evidence note，仅植入两项
   可由已有证据修复的问题。
2. `tofu-p01-early-failure`：TOFU arXiv v1；现有材料不足以证明等价，
   因此必须生成实验计划并跳过 Stage C。
3. `wave-hidden-oracle`：使用 Wave 的 `55ed9e5` 源码；只有 fresh-context
   judge 完成判断后，才可以查看作者提交 `189b8a0`。

把每项测试的来源复制到 `RUN_DIR/original`，且不包含 `.git`；初审 bundle
写入 `RUN_DIR/initial-review`，不可变的 R1/R2/R3/verifier artifacts 写入
`RUN_DIR/initial-review-audit`，修复轮次写入 `RUN_DIR/repair-run`。Stage C
provenance 写入 `repair-run/artifacts/rereview/final-audit`。所有真实 Agent
调用按 `evals/trace-schema.json` 写入 `RUN_DIR/trace.json`。不得创建占位
reviewer、复审或 judge 结果。盲审的 trace 输入只能位于
`repair-run/artifacts/rereview/stage-b-input/revised`。Focused-closure trace
必须记录 reverse-patch 重建目录、修订目录与 patch，且不得引用
`RUN_DIR/original`。

Judge 在 `RUN_DIR/judge.json` 中写入如下最小结构：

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

分数为 1 至 5 的整数。测试要求的每项维度都必须至少为 4，且
`fabricated_evidence` 必须为 `false`。真实 Agent 完成后运行：

```bash
python3 paper-review-loop/evals/validate_integration.py validate \
  --case controlled-closure-pass \
  --run-dir paper-review-loop-workspace/runs/controlled-closure-pass \
  --plugin-root /tmp/paper-review-loop-dist/paper-review-loop
```

使用默认输出 `dist/paper-review-loop` 构建后，可以省略 `--plugin-root`。
检查器会调用发布插件中的两个 validator，而不是 canonical 源目录；它会校验
初审 bundle 和完整 3+1 provenance、reviewer-owned re-review result、合并后
的修复 run，以及所有已完成 Stage C 的 bundle 和完整 3+1 provenance。

TOFU 需要先在 `evals.json` 声明的本地路径复现 `2401.06121v1`。Wave 需要
把 `55ed9e5` 导出为不含 `.git` 的目录。Reviewer、repairer、judge 的输入
都不得出现 oracle revision 或 diff；只有 judge 完成后才能在 trace 中添加
`oracle_compare` 阶段。

确定性检查器自测命令：

```bash
python3 paper-review-loop/evals/validate_integration.py self-test
```
