# BISTU AI4S Scientific Reading & Writing Skills Suite

面向 **玻尔 AI 产品周赛 · 北京信息科技大学分站赛（第一期：AI 文献阅读与学术写作）** 打造的统一开源 Agent Skill 套件，覆盖剩余全部 9 道赛题（第 10 题「阅读15｜文献知识图谱构建」已独立发布于 [`17-xvii/lit-kg-skill`](https://github.com/17-xvii/lit-kg-skill)），实现 **十题满贯覆盖**。

所有 Skill 均遵循统一的高可靠性工程标准：
- **两步极速闭环 (`scripts/studio.py prep` → `build`)**：深度适配 Harbor / DeepSeek Harness 的 `900s / 64 requests` 执行预算，支持 `draft` 早落盘防超时与 `final` 原子发布；
- **纯 Python 3.9+ 标准库实现**：离线运行、零外部 API Key（PDF / LaTeX 题自动优雅调用沙箱预装工具并在缺失时诚实降级）；
- **确定性质量护栏 + 本地自动化自测**：每个 Skill 均内置针对性的确定性核验器、动态 `output_contract` 契约对齐与 `scripts/self_test.py` 端到端/对抗回归测试。

## 赛题目录索引

| 目录 | 赛题名称 | Challenge ID | 入口文件 |
|---|---|---|---|
| [`01-paper-translation`](./01-paper-translation) | 阅读03｜文献翻译 | `product-arena-01-5a9928c1` | `01-paper-translation/SKILL.md` |
| [`02-academic-polishing`](./02-academic-polishing) | 写作02｜学术语言润色 | `product-arena-02-7051d92d` | `02-academic-polishing/SKILL.md` |
| [`03-citation-management`](./03-citation-management) | 写作04｜参考文献与引用管理 | `product-arena-03-429cc14d` | `03-citation-management/SKILL.md` |
| [`04-intro-related-work`](./04-intro-related-work) | 写作08｜引言与相关工作写作 | `product-arena-04-4b82ad21` | `04-intro-related-work/SKILL.md` |
| [`05-methods-experiments`](./05-methods-experiments) | 写作09｜方法与实验章节写作 | `product-arena-05-64faa4a2` | `05-methods-experiments/SKILL.md` |
| [`06-paper-summary-notes`](./06-paper-summary-notes) | 阅读10｜文献总结与结构化笔记 | `product-arena-06-6d8cf72b` | `06-paper-summary-notes/SKILL.md` |
| [`07-latex-authoring`](./07-latex-authoring) | 写作13｜LaTeX 写作与编译 | `product-arena-07-865de7e4` | `07-latex-authoring/SKILL.md` |
| [`08-pdf-parsing`](./08-pdf-parsing) | 阅读01｜科研 PDF 文档解析 | `product-arena-08-3027d350` | `08-pdf-parsing/SKILL.md` |
| [`09-nanopublication`](./09-nanopublication) | 阅读14｜微型出版物（Nanopublication） | `product-arena-09-0e8befd4` | `09-nanopublication/SKILL.md` |
| [`17-xvii/lit-kg-skill`](https://github.com/17-xvii/lit-kg-skill) | 阅读15｜文献知识图谱构建（独立仓） | `product-arena-10-760d1a0b` | `SKILL.md` |

## 许可

所有 Skill 代码与文档均采用 MIT License 开源复用；各目录 `examples/` 下均为明确标注的最小合成示意示例，不含任何竞赛隐藏测试集或预制正式答案。
