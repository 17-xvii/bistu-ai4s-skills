---
name: intro-related-work-studio
description: "Draft, structure, and deterministically audit academic Introduction and Related Work sections from fixed research materials (self manuscript + external literature pool). Use when: writing or revising an Introduction, grouping Related Work by problem/method route, deriving literature-grounded Research Gaps, checking Contributions against real method/experiment evidence, or verifying citation coverage and metadata. NOT for: standalone Methods/Experiments drafting, pure language polishing without literature comparison, end-to-end LaTeX compilation repair, or fabricating missing literature via unverified memory."
---

# 引言与相关工作写作工作流（Intro & Related Work Studio）

面向科研论文「研究背景 → 分组比较的相关工作 → 由文献缺口推出的研究空白 → 可逐条核对的本文贡献」四段承接写作，以**双层证据分离（本文自身底稿 vs 外部参考文献库）**和**确定性核验门禁**确保稿件立得住、分得清、说得实、对得上。

## 六条硬红线（违反任意一条均不得进入 `final` 通过）

1. **严禁空转套话**：研究背景必须落到真实领域脉络、具体未解问题与技术约束；禁止“近年来受到广泛关注”“随着……快速发展”“In recent years, ... has attracted widespread attention”等空洞铺垫。
2. **严禁逐篇时间拼接**：相关工作必须按**问题设定、方法路线或技术路线**分组比较，并在同一维度矩阵下交代结论、适用条件、取舍与共同局限；严禁按年份顺序逐篇摘要堆砌。
3. **严禁无源引用与元数据篡改**：正文与结构化矩阵中每条引用必须真实存在于 `/input` 文献库，作者、年份与元数据必须与原文一致；严禁凭模型记忆编造文献或补齐缺失文献。
4. **严禁脱离文献硬造空白**：每条研究空白必须由已引文献的共同局限、未覆盖场景或冲突结论逻辑推出，并说明本文如何填补；推论性判断必须显式标记 `claim_type: "author_judgment"`。
5. **严禁夸大或无锚贡献**：每条本文贡献必须回链至本文自身底稿（`SELF-*`）中的**逐字子串锚点**与真实图表/实验数值，严禁拿外部文献充当本文贡献证据或拔高适用范围。
6. **严禁掩盖材料缺失与异常**：遇文献库为空、本文底稿缺失、PDF 不可解析或目标格式未指定时，必须诚实降级为 `partial` 或 `refused`，并在 `uncertainty` 与 `human_confirmation_items` 写明缺口。

## 预算与 900s 四阶段节奏表（64 requests / 900s / 16384 tokens）

| 阶段 | 时间窗 | 请求预算 | 核心动作 | 阶段产出 |
| --- | --- | --- | --- | --- |
| 1. 双层入库 | 0–150s | 2–5 次 | 运行 `prep`，阅读 `/app/work/ingest_brief.md` 与契约字段；长材料按需分页读取 | `work_index.json`、`case_brief.json`、`draft.template.json` |
| 2. 分组起草 | 150–480s | 8–18 次 | 确立比较维度与路线分组，推导研究空白，逐字摘取 `SELF-*` 贡献锚点，编写 `/app/work/draft.json` | 完整结构化 `/app/work/draft.json` |
| 3. 初稿落盘 | 480–630s | 4–8 次 | 运行 `build --mode draft` 尽早保存诚实可核验产物，获取确定性 `actionable_fixes` 清单 | 早期 `/app/output/*` 与核验报告 |
| 4. 门禁收敛 | 630–900s | 4–12 次 | 逐条清零 `blocker` 与关键 `warning`，运行 `build --mode final` 确认 exit code 0 与契约字段齐全 | 终稿 `result.json`、`introduction_and_related_work.md`、`evidence_and_grouping_matrix.json` |

## 两条主命令（含 `$SKILL_DIR` 自动探测）

在任何 Shell 会话开始前，先探测本 Skill 目录：

```bash
SKILL_DIR="${SKILL_DIR:-$(for d in /skills/weekly-skill /app/submission "$(pwd)"; do [ -f "$d/scripts/studio.py" ] && echo "$d" && break; done)}"
```

### 命令 1：准备双层索引与草稿骨架（`prep`）

```bash
python3 "$SKILL_DIR/scripts/studio.py" prep \
  --input-dir /input \
  --work-dir /app/work
```

- 自动读取 `/input/case.json`、`task.md` 及实际材料文件，严格区分 `self_manuscript`（`SELF-*`）与 `external_literature`（`LIT-*`），动态提取 `case_id`、`output_contract` 必填字段与允许的 `status` 枚举。
- 输出 `/app/work/ingest_brief.md`、`case_brief.json`、`work_index.json` 与 `draft.template.json`。
- 长材料或大文献库可用只读辅助命令分段检索，避免超出单次上下文窗口：
  `python3 "$SKILL_DIR/scripts/studio.py" read --work-dir /app/work --layer self|lit --search "<kw>" --start 0 --limit 20`

### 命令 2：确定性审计与契约构建（`build`）

先基于 `draft.template.json` 与 [references/schema.md](references/schema.md) 写出 `/app/work/draft.json`，再运行：

```bash
python3 "$SKILL_DIR/scripts/studio.py" build \
  --work-dir /app/work \
  --out-dir /app/output \
  --draft /app/work/draft.json \
  --mode draft
```

根据输出 JSON 中的 `actionable_fixes` 清零所有 `blocker` 后，执行终稿门禁构建（必要时可用 `--extra-fields /app/work/extra.json` 补充特定契约字段）：

```bash
python3 "$SKILL_DIR/scripts/studio.py" build \
  --work-dir /app/work \
  --out-dir /app/output \
  --draft /app/work/draft.json \
  --mode final
```

## 四段承接写作准则（立得住 / 分得清 / 说得实 / 对得上）

- **立得住（研究背景）**：交代具体领域脉络、待解瓶颈与工程/理论约束（如硬件显存、边界条件、样本复杂度），并绑定关键前期文献，说明为何该问题当前值得做。
- **分得清（相关工作）**：先定义至少 2 个横向比较维度（问题设定、方法路线、数据与评价、适用条件与局限），再将外部文献按技术路线分组（多文献场景 ≥2 组），用显式比较语词（相比之下 / 然而 / 局限在于 / in contrast / whereas）写清取舍与共同局限。
- **说得实（研究空白）**：逐条从已引文献的共同局限、未覆盖场景或冲突结论中推导空白，明确填写 `supporting_citations` 与 `how_our_work_addresses`；推论处一律标注 `author_judgment`。
- **对得上（本文贡献与引用）**：将本文方法、图表与实验结果压缩为可核对的贡献条目，每条挂接 `SELF-*` 逐字子串锚点与 `scope_boundary` 适用范围边界，保证全文引用格式统一、元数据零错配。

## 确定性审计覆盖项与输出产物

- **自动核验门禁**：① 四大必选模块齐全；② 每条内联引用（`[@key]`、`[1]`、`Author (Year)`、`(Author et al., Year)`）均存在于输入文献库且年份/作者零错配；③ 每条贡献通过 `SELF-*` 逐字子串与定量数值校验（禁止以 `LIT-*` 充当本文证据）；④ 相关工作满足 ≥2 个路线分组与 ≥2 个比较维度，拦截按年份逐篇堆砌与中英文空转套话；⑤ 研究空白具备文献支撑与本文填补映射。
- **落盘产物（原子写入 `/app/output/`）**：
  - `introduction_and_related_work.md`：可直接进入论文的正文（含技术路线比较矩阵、参考文献与来源边界附录）。
  - `evidence_and_grouping_matrix.json`：分组矩阵、空白推导链、贡献逐字回链与引用覆盖明细。
  - `result.json`：动态映射全部 `output_contract` 必填字段及 `case_id`、`status`、`sources`、`uncertainty`、`change_records`。

## 典型触发指令与核验闭环

- **适用触发场景**：当任务要求「写引言」「整理相关工作」「按技术路线分组比较」「推导研究空白」「补引用并核对作者年份」或「对照实验结果核查贡献表述」时立即启用本 Skill。
- **单轮快速收敛闭环**：`prep` 阅读 `ingest_brief.md` → `read` 定位关键 `SELF-*` 实验段落与 `LIT-*` 文献局限 → 填写 `/app/work/draft.json` → `build --mode draft` 落盘并读取 `actionable_fixes` → 按 `location` 与 `fix` 逐项定点修正 → `build --mode final` 确认 `verification_passed: true` 且退出码为 `0`。

## 异常处理与降级原则

- **文献库或本文底稿缺失**：不要捏造数据或引用；按 `ingest_brief.md` 的 `recommended_status` 在 `draft.json` 中显式声明 `status: "partial"` 或 `"refused"`，并在 `uncertainty` 列出缺失材料与人工确认项，门禁将作为诚实降级放行（exit code 0），但仍严禁任何虚假引用或套话。
- **PDF 或异常文件**：`prep` 会尝试以预装 `pdftotext` / `pypdf` / `fitz` 提取 PDF 文本；若文件损坏或无法提取，会在 `unreadable_files` 与 `warnings` 诚实记录，不得根据文件名猜测内容。
- **目标期刊引用格式未知或语言切换**：遵循 `case.json` / `task.md` 指定语言与引用风格；未指定时保持全文单一格式并在 `human_confirmation_items` 提示作者确认。
- **适用边界与示例**：本 Skill 适用于中英文科研论文引言与相关工作起草、重构及引用/贡献核验；字段结构见 [references/schema.md](references/schema.md)，端到端示意流程见 [examples/minimal_example/README.md](examples/minimal_example/README.md)（仅作接口演示，绝不替代真实案例输入）。
