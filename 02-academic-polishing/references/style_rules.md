# Academic Polishing Style & Minimal-Edit Rules

可跨学科复用的学术语言润色规范，涵盖五大文体语域、最小编辑准则、限定词守恒梯度与中英文常见痛点修正。

## 1. 目标文体语域速查（Target Register Matrix）

| 文体 (`target_genre`) | 核心语域与时态特征 | 禁止倾向 |
|---|---|---|
| `journal_paper`（期刊论文） | 客观、克制、信息密度高；方法与特定实验结果常用过去时，既有共识与图表指代用一般现在时 | 宣传化修饰（`revolutionary`, `perfect`）、口语缩写（`don't`, `a lot of`） |
| `thesis`（学位论文） | 严谨规范、跨章节术语与缩写定义严格统一、论证过渡完整 | 跨章术语漂移、先裸用缩写后定义 |
| `grant_proposal`（基金申请书） | 清晰凸显科学问题、创新点与可行性，语气积极但不超越前期初步证据 | 夸大为“必然成功”“彻底解决”或偷删前期工作的限定词 |
| `rebuttal`（审稿回复） | 礼貌专业、逐条正面回应，精准保留指向修改稿的页行/图表/引用编号 | 情绪化防御语气、空泛敷衍或误改回应中引用的原稿数值 |
| `abstract`（英文/双语摘要） | 高度紧凑，逻辑覆盖背景—方法—定量结果—审慎结论 | 为省字数删去限定词、误差棒、样本量或显著性水平 |
| `unspecified`（未指明） | 默认按保守学术期刊语域处理，并在 `manual_review_items` 提醒作者确认目标文体 | 擅自大改段落结构或切换极端文风 |

## 2. 最小编辑原则（Minimal-Edit Discipline）

1. **外科手术式局部修正**：能用局部词/短语修正解决语法、搭配或术语问题，绝不整句推倒重来；常规句子 token 编辑率建议控制在 `<= 0.45`（非严重中式英语/病句重构若超过 `0.78` 将触发 `OVER_REWRITE` 阻断）。
2. **保留作者信息重心与原句逻辑**：不强行对已准确的专业表达做无谓同义替换，不随意合并或删去原作者承载独立条件的从句。
3. **锚点绝对零触碰**：数字有效位（如 `0.050` 不可改为 `0.05`）、正负号、`±`、单位大小写（`mM` vs `MM`、`ms` vs `Ms`）、公式、`\cite{}`/`[1-3]`、图表编号（`Fig. 2` / `Table 1`）一律保持原样。
4. **LaTeX 与代码块保护**：行内/行间公式、`\label`/`\ref`/`\eqref` 及独立代码块/公式环境原样保留，仅润色自然语言叙述部分。

## 3. 限定词强度、相关性与否定守恒梯度

| 梯度 | 英文典型标记 | 中文典型标记 | 润色约束 |
|---|---|---|---|
| **Hedged（审慎限定）** | `may`, `might`, `could`, `suggest`, `indicate`, `appear`, `tend to`, `likely`, `consistent with`, `associated with` | 可能、或许、提示、倾向于、初步、在一定程度上、相关 | 严禁升级为 Strong 或 Causal |
| **Moderate（中性陈述）** | `show`, `reveal`, `observe`, `support`, `generally`, `largely` | 显示、揭示、观察到、支持、通常 | 不无故降级为过度犹豫，也不升级为绝对化 |
| **Strong（强断言/绝对化）** | `prove`, `demonstrate`, `confirm`, `always`, `definitely`, `completely`, `causes`, `unprecedented` | 证明、证实、必定、总是、彻底、导致、史无前例 | 仅针对宣传化修辞词且附 `edit_type="tone"` 理由时可适度降噪；常规强结论不可静默削弱 |
| **Correlational vs Causal** | `associated with` / `correlated with` vs `causes` / `leads to` / `induces` | 相关 / 关联 vs 导致 / 引起 / 造成 | 严禁把“相关”润色成“因果” |
| **Negation Polarity** | `not`, `without`, `fail to`, `cannot`, `lack of` | 不、未、并非、没有、无法、缺乏 | 严禁翻转单重否定真值；仅允许等价语法清理 |

## 4. 高频中式英语与学术搭配对照

- **套话开头精简**：`With the rapid development of ...` -> 直接切入具体科学问题或既有局限。
- **冗余名词化消除**：`make an investigation on` -> `investigate`；`conduct a comparison of` -> `compare`（注意动词强度须与原文一致）。
- **口语与模糊表达升级**：`a lot of` -> `numerous` / `substantial`；`get better results` -> `achieve superior performance`；`very big` -> `substantial`（若原文已给出精确数值则保留数值即可）。
- **主语与信息重心调整**：避免无生命主语强搭人类认知动词（如 `Table 1 thinks` -> `Table 1 summarizes`；`Our experiment wants to` -> `This experiment aims to`）。
- **缩写与术语治理**：首次出现统一为 `Full Name (ABBR)`，后续统一用 `ABBR`；连字符与大小写全篇一致（如统一 `fine-tuning` 而不混用 `fine tuning`）；若原文存在未展开的非常见缩写，不编造全称而是写入 `manual_review_items`。
