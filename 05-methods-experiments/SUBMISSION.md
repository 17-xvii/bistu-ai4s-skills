# 赛题提交说明：写作09｜方法与实验章节写作

- **Challenge ID**: `product-arena-05-64faa4a2`
- **Skill Name**: `methods-experiments-writing`
- **Repository Subdirectory**: `https://github.com/17-xvii/bistu-ai4s-skills/tree/main/05-methods-experiments`
- **Entry Point**: `SKILL.md`

---

## 一、好任务（问题定义与科研痛点）

方法与实验章节是科研论文能否被同行复现与审稿人采信的核心证据区。在实际科研场景中，实验事实往往散落在多类异构文件中：源码默认值（`.py`）、声明式配置（`.yaml`/`.json`/`.toml`）、启动脚本（`.sh`）、运行日志（`.log`/`.txt`）以及湿实验记录或说明文档（`.md`/`.pdf`）。直接调用通用基础 Agent 补写方法与实验章节，常暴露四类高频失效模式：

1. **写不全**：只总结主干流程，遗漏训练/验证/测试分离条件、数据集版本与划分随机方式、对照基线同预算说明或复现清单。
2. **写不准（静默抹平冲突 & 脑补数值）**：当 `batch_size` 或 `learning_rate` 在源码默认值、YAML 配置、CLI 脚本和日志中取值不一致时，模型容易随手选一个值甚至为了段落流畅脑补材料中不存在的数字，正文数值与参数表也容易打架。
3. **日志幻觉**：面对仅包含 `Starting training...` 的启动日志或中途截断/OOM 日志，模型仍惯性写出“模型已完成全部轮次训练并收敛”。
4. **说不住与状态误伤**：把限制条件写成“未来将进一步优化”等空泛套话；或者在材料客观缺失 `random_seed` 时要么隐瞒脑补，要么将整份合格交付错误标死为 `partial`。

本 Skill 紧扣赛题「写得全、写得准、做得着、说得住」四问，将方法步骤、实验设置、参数与来源、数据集与划分、对照实验、可复现性与具体限制六大要素整合为一套确定性可核验的写作与审计流水线。

---

## 二、好作品（Skill 架构与核心创新机制）

### 1. 精炼双命令工作流（适配 Harbor 900s / 64 Requests / 16384 Tokens）

- `SKILL.md`：包含合法 YAML frontmatter（明确 `Use when:` 与 `NOT for:` 边界）、6 条硬红线、900s 四阶段节奏表、`$SKILL_DIR` 自动探测与 2 条主命令（`prep` 与 `build --mode draft|final`，辅以按需分页检索命令 `read`）。
- `scripts/studio.py`：纯 Python 3.9+ 标准库实现（PDF 仅通过可选 `pdftotext`/`pypdf`/`fitz` 探测，缺失时诚实降级并记录缺口），零外部硬依赖，所有输出文件采用临时文件 + `os.replace` 原子写入。
- `references/schema.md`：明确 `draft.json` 结构、四层来源受控词表、日志状态受控词表与完成态解耦规则。
- `examples/minimal_example/`：清晰标注 `[ILLUSTRATIVE EXAMPLE ONLY]` 的合成最小示例（覆盖 ML + 湿实验混合材料），仅用于接口与流程说明，绝不冒充正式测试案例。

### 2. 本题专属确定性机制

1. **四层来源层级自动抽取与双轨单位解析（`prep`）**：
   - 自动按优先级分类 `code_default < declared_config < invocation < observed_log`（另支持 `experiment_note` 与 `not_reported`）。
   - 同时抽取计算/机器学习超参（`argparse` 默认值、YAML/TOML/JSON 配置、CLI 参数、日志键值）与湿实验/理化测量单位（`mL`, `μL`, `°C`, `min`, `h`, `g`, `mg`, `M`, `mM`, `pH`, `rpm`, `MPa` 等），并保留精确 `file:L{n}` 锚点。
2. **跨源冲突自动侦测与硬拦截**：
   - 对归一化参数（含科学计数法等价规整，如 `3e-4 == 0.0003`）执行跨层冲突检测；在 `build --mode final` 阶段硬阻断静默抹平冲突的行为（错误码 `UNREPORTED_PARAMETER_CONFLICT`）。
3. **日志完成态审计与防幻觉护栏**：
   - 自动判定日志文件为 `completed` / `incomplete_startup_only` / `incomplete_truncated` / `failed_or_aborted` / `unknown`。
   - 当存在未完成/失败日志且无对应已完成日志时，扫描稿件全文句子，精准拦截肯定性的“已完成训练/finished all epochs/converged”断言（错误码 `LOG_COMPLETION_FABRICATION`），同时放行否定/澄清表述（如“仅包含启动日志，未完成训练”）。
4. **七重确定性审计门禁（`build`）**：
   - 六要素结构与去占位检查；
   - 锚点文件存在性、行号/段号范围与 `±2` 行上下文数值核验（`INVALID_ANCHOR_FILE` / `INVALID_ANCHOR_LINE` / `VALUE_MISMATCH_AT_ANCHOR`）；
   - 跨源冲突显式保留核验；
   - 未完成日志防幻觉核验；
   - 正文叙述与参数表数值一致性核验（`PROSE_TABLE_MISMATCH`）；
   - 限制条件具体失效场景校验，拦截空泛套话（`BOILERPLATE_LIMITATION`）；
   - **完成态解耦**：客观缺失项（如未报告 `random_seed`、硬件）诚实标 `not reported` 并强制进入 `author_confirmation_checklist`，不误把合格交付卡死在 `partial`；空/坏输入则诚实降级为 `refused`。
5. **可编辑结构化产物与动态 `output_contract` 对齐**：
   - 输出 `/app/output/methods_and_experiments.md` + 4 张独立 CSV/Markdown 表格（参数来源表、数据集划分表、对照基线表、复现与局限表）+ 动态映射全部 `case.json` `output_contract` 必填字段与状态枚举的 `/app/output/result.json`。

---

## 三、好效果（本地实测验证与机制对照）

> **诚实声明**：正式测试案例与平台基准分由评测平台统一运行并生成，本文档不编造任何平台分数，仅汇报本地 `scripts/self_test.py` 在隔离临时目录中的实际运行证据。

### 1. 本地端到端自测结果（运行 `py scripts/self_test.py`）

| 测试项 | 验证场景 | 预期行为 | 本地实测结果 |
|---|---|---|---|
| Test 1 | 正向全链路（`prep` -> `read` -> `draft` -> `final`，含 ML + 湿实验混合输入） | 抽取 4 层来源与 6 种湿实验单位（`mL`/`°C`/`min`/`g`/`M`/`pH`），检出 `batch_size` 与 `lr` 跨源冲突，判定 `train.log` 为 `incomplete_startup_only`；`final` 输出 4 张 CSV/MD 表 + 手稿 + `status=completed`（缺失 `seed` 完成态解耦） | **待更新实测值** |
| Test 2 | 对抗负例 1：将启动日志写成已完成 50 轮训练 | `build --mode final` 退出码 `2`，阻断并报告 `LOG_COMPLETION_FABRICATION` | **待更新实测值** |
| Test 3 | 对抗负例 2：悄悄抹平 `batch_size` 跨源冲突 | `build --mode final` 退出码 `2`，阻断并报告 `UNREPORTED_PARAMETER_CONFLICT` | **待更新实测值** |
| Test 4 | 对抗负例 3：篡改锚点数值 + 伪造文件锚点 + 空泛套话限制 | `build --mode final` 退出码 `2`，同时检出 `VALUE_MISMATCH_AT_ANCHOR`、`INVALID_ANCHOR_FILE`、`BOILERPLATE_LIMITATION` | **待更新实测值** |
| Test 5 | 对抗负例 4：正文写 `lr=1e-2` 与参数表 `3e-4` 矛盾 | `build --mode final` 退出码 `2`，阻断并报告 `PROSE_TABLE_MISMATCH` | **待更新实测值** |
| Test 6 | 异常降级（空/坏输入）+ 自定义 JSON Schema `output_contract` | 空/坏输入输出 `status=refused`；自定义枚举 `["ok","degraded","blocked"]` 映射为 `delivery_status="ok"` 且全部必填字段完整 | **待更新实测值** |
| Test 7 | Harbor 提交包合规静态扫描 | 纯 UTF-8、无二进制/symlink/缓存垃圾、`<=50` 文件、`<=2MB`、YAML frontmatter 与 `GITHUB_URL.txt` 合规 | **待更新实测值** |

### 2. 机制对照：无确定性护栏 vs 本 Skill 闭环

| 风险维度 | 无确定性护栏的自由生成写作 | 本 Skill 确定性闭环（`prep` + `build`） |
|---|---|---|
| 跨源参数不一致 | 容易静默取单一值覆盖，审稿人核对代码/配置时发现矛盾 | `prep` 自动按 4 层归类并检出冲突，`build` 硬拦截抹平行为 |
| 未完成/截断日志 | 容易按“标准实验叙事”写出“已完成训练并收敛” | `prep` 自动审计日志状态，`build` 逐句阻断未证实完成断言 |
| 数值与锚点回溯 | 易为行文流畅补出数字或正文与表格数值不一致 | 逐条校验锚点真实行号 `±2` 行内数值匹配 + 正文-表格一致性校验 |
| 缺失项与交付状态 | 容易脑补 `seed=42` 或因客观缺项误标 `partial` | 客观缺项标 `not reported` + 汇总作者确认清单，完成态与客观缺口解耦 |
| 复用与可编辑性 | 单段纯文本，难以二次核对与导入论文表格 | 同时交付可编辑 Markdown 成稿 + 4 张独立 CSV/MD 表格 + 原子 `result.json` |
