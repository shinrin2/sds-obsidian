---
created: 2026-04-12
tags:
  - doe-genesis
  - questions
---

# DoE Genesis 待讨论问题

> [[DoE Genesis 申报笔记]] 项目中需要内部讨论后才能回答的开放问题。在和 AI 协作的过程中发现的卡点,等待团队会议决定。回答后把结论迁移到项目中枢,并从本文档里划掉或移走。

相关材料:
- [[Sources/DoE Genesis Mission RFA DE-FOA-0003612 事实清单 (AI draft)]]
- [[Sources/Discussion with AI on CIM]]

---

## Q1: UNT 和公司的 RTL 开发如何具体分工?

**背景**
两边都能做 RTL——UNT 有 ZKPU(MSM Core + RISC-V SoC + NVMe 接口)的完整 co-design 经验,公司有 NVMe SSD digital design 和 firmware 背景。"两边互补"这个定性结论还不够——评审 Criterion 3(Team, Resources, Management)会把"两边都能做同一件事"默认为重复劳动风险,除非写清各自具体负责哪部分。

**需要回答的问题**
如果今天就开工,UNT 的学生/postdoc 会坐下来写哪些 RTL 文件,公司的工程师会坐下来写哪些 RTL 文件?

**三种候选切法(讨论起点,不是选项)**
- **按层级切:** UNT → CIM Tile controller + dataflow RTL(Level 3 架构层);公司 → NVMe 接口 + firmware(Level 4 软件栈)
- **按成熟度切:** UNT → parameterized CIM Tile 生成器(研究型,配合 AI 搜索出的参数自动生成);公司 → 在 UNT 生成的 Tile 外围加 wear leveling、error handling、production 控制逻辑
- **按 FPGA 平台切:** UNT → 一块 FPGA 跑 CIM 阵列行为仿真;公司 → 另一块 FPGA 跑 NVMe host 接口,两块通过 NVMe 协议通信(结构和 ZKPU 的 RISC-V + NVMe 几乎一样)

**这个答案会决定什么**
- Project Narrative 里 Team and Management 部分的分工叙述
- FPGA 硬件预算(一块还是两块)
- Criterion 3 的评审得分

---

## Q2: Bayesian Optimization 的具体设计?

**背景**
已确定用 BO 在 ML surrogate model 上做设计空间搜索,替代在 NeuroSim 上的暴力扫描。但 BO 只是方法壳,评审会追问三个具体问题,现在都没有答案。

### a. 搜索空间是什么?

候选维度:阵列大小 × ADC bit 数 × weight bit 数 × Tile 数量 × Mapping 策略 × ...

维度数和 9 个月内 NeuroSim 仿真预算直接挂钩。需要先确认:每次 NeuroSim 仿真大约多久?9 个月能跑多少次?这决定了搜索空间上限。

### b. 目标函数是什么?

- **单目标:** 最大化 TOPS/W,精度和面积作为硬约束
- **多目标:** TOPS/W + 推理精度 + 面积 同时优化(Multi-objective BO,复杂度上一个量级,但结果更有说服力)

### c. baseline 是什么?

评审必问"AI advantage 在哪里"。BO 的对照组候选:
- Random search / Latin hypercube sampling
- Grid search
- 手工专家调参

需要一个可量化的预期改进 claim,例如"预期 BO 在同等 NeuroSim 仿真预算下,比随机搜索快 X 倍找到 Pareto front"。没有这个 claim,Criterion 1 的 AI 优势论证会空。

### 附加背景问题

UNT 的 ML 背景(disk health monitoring、flash 环境因素、LLM 隐私)里,有人用过 **Bayesian Optimization 或 Gaussian Process** 吗?还是主要是监督学习/深度学习?

这个答案决定 BO 是"团队已有能力"还是"需要新学的能力"——两种情况的 narrative 写法完全不同:
- 如果已有: 可以在 Team 部分直接引用相关工作,Criterion 3 加分
- 如果新学: 需要在 Technical Approach 里解释学习路径和风险缓解

**这个答案会决定什么**
- Project Narrative 里 Technical Approach 的核心论点(Criterion 1 "AI advantage" + Criterion 2 可行性)
- Phase I go/no-go 指标的具体形式(见 Q3)
- 预算里是否需要为 ML compute 留出资源

---

## Q3: Phase I 9 个月结束时的 go/no-go 指标是什么?

**背景**
Phase I $500K–$750K / 9 个月,本质上是方法论验证阶段,不是产品阶段。评审 Criterion 2 会看"时间线和里程碑的清晰度和可实现性";Selection Official 会用 go/no-go 决定是否放进 Phase II。

这个问题和 Q2 的"目标函数"其实是同一件事的两面:
- **Q2 问的**是 BO 在内部优化什么
- **Q3 问的**是对外展示什么 deliverable 来证明方向走通了

RFA 明确要求 **Decision Gate Metrics** 独立成一节(约 0.5 页),而且 "preference for measurable quantitative metrics"——这些指标必须是**定量的**,不能是"证明了可行性"这种定性语言。

**需要回答的问题**
9 个月结束时,我们要能在 Phase II 申请书里写出什么具体的、可量化的指标?

**几类可能的指标形式(讨论起点,不是选项)**

- **AI 方法层面:** ML surrogate model 在某种 workload 上的预测误差 < X%(vs NeuroSim ground truth)
- **AI 优势层面:** BO 在 N 次 NeuroSim 仿真预算内,找到的 Pareto front 比 random search / grid search 好 X%
- **系统层面:** AI 搜索出的 CIM 架构在同等面积/功耗约束下,跑 ResNet / 某 storage workload 的 TOPS/W 比手工基线提升 X%
- **硬件集成层面:** FPGA 实现的 RTL + firmware stack 跑通 X 个真实 workload,端到端延迟 Y ms
- **软硬件联动层面:** 从 BO 输出的参数到 FPGA RTL 实现,自动化工具链 end-to-end 跑通率 X%

**需要团队讨论的子问题**
- 这里每一条都需要一个具体的数字(X、N、Y)。这些数字哪些是你们能根据已有经验给出一个 defensible 的估计?
- 里面有哪些是 UNT 擅长度量的,哪些是公司擅长度量的?

**这个答案会决定什么**
- Project Narrative 里 "Milestones in the Nine Months"(约 1 页)和 "Decision Gate Metrics"(约 0.5 页)两节的核心内容
- 间接决定 Q2 里 BO 的目标函数怎么设
- Criterion 2(Technical Approach and Feasibility)的评审得分

---

## 使用方式

回答任意问题后:
1. 把答案写在对应问题下面
2. 更新 [[DoE Genesis 申报笔记]] 里相关部分
3. 如果新答案揭示了新卡点,在本文档追加新问题
4. 问题全部回答完后,本文档可以归档
