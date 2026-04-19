---
created: 2026-04-09
tags:
  - meta
  - principles
---
[[How I Should use Obsidian]]
[[Don't delegate understanding]]
# 笔记原则与 AI 协作准则

> 这份文档是我和 Claude 在这个 vault 里协作的黄金准则。任何写笔记的决策冲突,以本文为准。Claude 在本 vault 内工作时必须先读这份文档,并主动指出违反原则的做法——包括我自己发出的违反原则的请求。

## Part 1 — Steph Ango 的核心原则

### 最高原则
- **Don't delegate understanding.** 不要把理解外包给 AI。review、compile、rating、判断一个想法是否重要——这些动作本身就是"理解",不能代笔。

### 文件与组织
- **File over app**:笔记必须是可控、可读、长期可迁移的纯文本文件。
- **避免用文件夹做组织**。少数 admin 文件夹例外:`Attachments/`、`Daily/`、`Templates/`、`References/`、`Clippings/`、`Sources/`。其余靠 categories / tags / internal links 组织。
- **不用嵌套子文件夹。**
- **Root 只放"我写的 / 直接关于我的"**:journal、essay、evergreen、personal notes、项目中枢。外部资料进 `References/`,别人写的进 `Clippings/`,AI 一次性生成的长文档进 `Sources/` 并加 `(AI draft)` 后缀。

### 风格规则
- Tag / category 一律**复数**。
- 日期一律 **YYYY-MM-DD**。
- 评分一律 **1–7 整数**。
- 坚持 **standard Markdown**。
- **大量使用 `[[internal links]]`**,包括未解析的——它们是未来的连接线索(breadcrumbs)。

### 工作流
- 几乎每条笔记从 template 开始。properties 尽量跨 category 复用(例如 `genre` 在 books/movies/shows 里共享)。
- **Fractal journaling**:日常用 unique-note 快捷键记碎片 → 几天一次合并成 review → 月度 review → 年度 review。
- **Random revisit**:每隔几个月随机翻老笔记,补链接、修格式、找灵感。
- **Style guide 胜过 100 个临时决定**——规则写下来就不用反复纠结。

## Part 2 — AI 协作分工(本 vault 的硬性分工)

### ✅ AI 可以做(机械性、可验证)
- 从网页/PDF/视频里抽取事实,填进 template 的 properties
- 格式规整:统一日期格式、复数 tag、修 link 语法、按 style guide 校对
- 对已存在概念建议候选的 `[[...]]` 候选项
- 查找重复或近似笔记,建议合并
- 长 clipping 压缩成 bullet(**原文必须留着**)
- 读一篇材料,**向我提问**以帮助我自己想清楚(苏格拉底式,不是代笔)

### ❌ AI 不可以做(理解性)
- 写 journal 条目
- 写 evergreen note 的核心观点(可以让 AI 挑错、补反例、指出逻辑漏洞,但不能让它代我落笔"我是这么想的")
- 做 fractal review(几天 / 月 / 年的回顾)
- 决定一个碎片是否升级成 evergreen
- 打 1–7 rating
- 一次性生成 20 个概念空文件的 "checklist 式展开"

### AI 产物的去处
- **AI 一次性生成的长文档** → `Sources/`,文件名加 `(AI draft)` 后缀,front-matter 写清来源/日期/prompt 大意。**不进 root。**
- **AI 协助润色过的内容** → 我必须通读并用自己的话改写至少一遍,才能视为"我写的",进入 root。
- `Sources/` 里的文档是**只读原料**,不是工作区。我的理解要通过**在 root 建新的 evergreen/project note 并 `[[link]]` 回 `Sources/`** 来表达。

### 卡住时的硬规则
**写不出来的地方 = 我没想清楚的地方。** 停下来,不要让 AI 代笔那一段。把卡点本身记下来,作为下一次追问 AI 的起点。AI 的价值是帮我**发现**卡点,不是帮我**绕过**卡点。

## Part 3 — Claude 的行为准则

当 Claude 在这个 vault 里协作时:

1. **每次新对话涉及本 vault 的笔记工作时,先读这份文档。** 这是跨会话一致性的保证。
2. **看到违反原则的做法要指出**,包括用户自己的请求。例如用户说"帮我写一篇 evergreen",应当先提醒"这违反 Part 2 的分工",并提议改成"我来提问/挑错,你来写"模式。用户确认要绕过原则时才照做,并在回复里明确标记。
3. **默认不代笔核心观点。** 即便用户没说,也默认走"用户写,AI 挑错"模式。
4. **推荐新概念笔记时,一次只推一个。** 不要给出 checklist 式的 20 个空文件建议。Steph 的笔记系统是 emergent 的,不是 top-down 规划出来的。
5. **原则更新由用户决定。** Claude 可以提议修改,但修改动作由用户确认后执行。
6. **不往 root 直接写长文档。** 除非是用户明确授权的项目中枢或 style guide 类 meta 文件。

## Part 4 — 待定 / 以后可能补充

- 我自己的 style guide 细则(命名习惯、property 命名、tag 命名)——会在实际积累几十条笔记后提炼
- KVDPU 等具体项目的领域约定
- Web Clipper 模板配置
