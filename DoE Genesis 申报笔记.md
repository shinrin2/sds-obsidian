---
created: 2026-04-12
status: 起草中
tags:
  - doe-genesis
  - projects
---

# DoE Genesis 申报笔记

我们目前已经在近存计算领域有了进展(near storage processing in ZKPU)，将有大量MAC(Multiplication Accumulation)的MSM（Multi-Scalar Multiplication）用FPGA近似实现了在 SSD 内进行近存计算，并且我们本来就正在研究如何解决KVCache在存储方面的问题，在这个过程中我们已经意识到 AI Computing 中 大量的数据搬运造成的 Memory Wall的问题，因此我们想要做跟存储有关的计算架构（CIM-SSD）在AI领域的运用，经过研究发现，目前来说直接在把大模型放到CIM上去运行是最appealing的选择，而且已经有很多startup融资了数千万美元来进行这个方向的探索并取得了很大的进展，但是 并直接进行prototype还是有很大的现实障碍，比如：
**Endurance的挑战**
- 如果weight-stationary(只读不写)，那很省电（比A100省电100倍）
- 但是由于Attention中要对KVCache进行写，这导致：
    - 延迟更高
    - endurance问题更严重
这些问题需要在材料本身的方向做更深入的研究，而由于我们的公司并不是做材料本身的研究，所以虽然这个方向很appealing，但是并不是适合我们的方向。

经过研究和探索，我们发现目前还有一个问题没有被市场上的产品很好的解决：即将CIM技术应用在 RAG 场景下的向量检索上，目前来说传统的模式是运用GPU来加速向量检索，即将向量从普通SSD load到 CPU/GPU中 -> 算 query 向量和知识库向量矩阵相乘 -> 再用top-k进行筛选，传统RAG的向量检索有很多加速的方法（比如HNSW），但是这个技术方向的问题在于无法应用于功耗敏感的edge场景，比如我们想要在机器人里部署，这个时候反而是CIM更具优势。

向量检索 topk本身其实只有3步： i. 将RAG中的知识库向量化后以矩阵形式存入 CIM-SSD ii. query 向量进入 CIM-SSD iii. 选出topk，我举一个例子：

### 一个迷你 RAG 系统

Corpus 8 个文档,每个文档是 4 维 embedding(真实系统 384D 或 768D,这里缩小便于手算)。int8 量化 [-128, 127]:
```
  文档                    embedding (4D)
  D0: "云计算入门"         [ 80,  40, -20,  10]
  D1: "机器学习基础"       [ 30,  90,  20, -10]
  D2: "深度学习进阶"       [ 20, 100,  30,   5]
  D3: "烘焙教程"           [-60, -80,  70,  50]
  D4: "红酒品鉴"           [-40, -30,  60,  90]
  D5: "分布式系统"         [ 90,  20, -30,  -5]
  D6: "transformer 原理"   [ 25,  95,  35,  -5]
  D7: "健身饮食"           [-50, -20,  50, 100]
```

  Corpus 存成 CIM 权重矩阵 W(4 行 × 8 列,每列一个文档):
```
             D0   D1   D2   D3   D4   D5   D6   D7
  Row 0:   [ 80,  30,  20, -60, -40,  90,  25, -50]  ← 维度 0
  Row 1:   [ 40,  90, 100, -80, -30,  20,  95, -20]  ← 维度 1
  Row 2:   [-20,  20,  30,  70,  60, -30,  35,  50]  ← 维度 2
  Row 3:   [ 10, -10,   5,  50,  90,  -5,  -5, 100]  ← 维度 3
```
  关键: 这 8 列权重一旦写入,就不动了(直到下次 corpus 更新)。这就是 "weights stationary" 数据流,和GPU 每次重新加载权重的模式相反——是 CIM 消灭数据搬运的根本机制。

---
**Query 到来**

LLM 编码后的 query embedding: q = [25, 100, 30, 0]
```
  q 的 4 个分量同时作为电压施加到 4 行:
  Row 0 施加 V ∝ 25
  Row 1 施加 V ∝ 100
  Row 2 施加 V ∝ 30
  Row 3 施加 V ∝ 0
```
  ---
  **MAC: 8 个点积在一个时钟周期内同时发生**

物理上: 每列的电流 = 该列权重和 query 的加权求和(Ohm + Kirchhoff 自动完成)。逐列算:
```
  Col 0 (D0):  25·80  + 100·40  + 30·(-20) + 0·10   =  2000 + 4000 -  600 +   0 =  5400
  Col 1 (D1):  25·30  + 100·90  + 30·20    + 0·(-10)=   750 + 9000 +  600 +   0 = 10350
  Col 2 (D2):  25·20  + 100·100 + 30·30    + 0·5    =   500 +10000 +  900 +   0 = 11400
  Col 3 (D3):  25·(-60)+100·(-80)+30·70    + 0·50   = -1500 -8000 + 2100 +   0 = -7400
  Col 4 (D4):  25·(-40)+100·(-30)+30·60    + 0·90   = -1000 -3000 + 1800 +   0 = -2200
  Col 5 (D5):  25·90  + 100·20  + 30·(-30) + 0·(-5) =  2250 +2000 -  900 +   0 =  3350
  Col 6 (D6):  25·25  + 100·95  + 30·35    + 0·(-5) =   625 +9500 + 1050 +   0 = 11175
  Col 7 (D7):  25·(-50)+100·(-20)+30·50    + 0·100  = -1250 -2000 + 1500 +   0 = -1750
```
  注意这里的物理: 这 8 个点积在同一个时钟周期内并行完成——GPU 做同样的事需要把 8 个 corpus 向量搬到寄存器再做 8 次乘加,CIM 省掉了搬运和串行化。

  经过 ADC(比如 12-bit,截断低位),输出数字 score 向量:
  `y = [5400, 10350, 11400, -7400, -2200, 3350, 11175, -1750]`
  
  如果此时我们选top-1，那么我们就会拿到 `D6: "transformer 原理" `有关的知识库向量，但是注意，如果我们的向量很大，那么我们就需要在硬件上实现一些sorting算法。（此时需要firmware和一些算法的实现）。

---

## 为什么值得做，有什么新意

- 如果成功了，那么我们就能够在边缘场景给 AI 构建知识库，而且我们并不用一个新的加速卡！因为本来边缘 AI 就需要 SSD 来存储数据。除此之外，我们将有一个完善的，可供后续真实CIM芯片几乎即插即用的prototype: 我们的prototype将含有能够 work 的 控制任务分发和加速模块的完整SoC系统。

## 技术叙事

- AI 叙事：通过BO选一个硬件参数组合，如：
```
  hw_candidate_1 = {
      'cols':      128,      # 阵列列数
      'rows':      128,      # 阵列行数
      'cell_bits': 2,        # 每个 FeFET 存几 bit
      'adc_bits':  6,        # ADC 精度
      'nvm_type':  'FeFET',  # 用哪种 NVM
  }
```
，然后根据这个参数组合训练一个shaper（shaper用来压缩数据到符合硬件参数组合），然后评估这个组合的精度 -> 再把这个精度放回BO -> 再选下一个硬件参数组合，直到收敛
- 做这个事情的原因: CIM对硬件参数高度敏感，我们需要拿到最佳的硬件参数并且能够在这个硬件参数下做到最优的shaper来拿到最好的RAG精度

```mermaid
flowchart LR
    A[BO 提出一个候选硬件参数组合 h] --> B[按 h 设定维度/位宽/器件噪声约束]
    B --> C[训练该 h 对应的 CQ-CiM / shaper]
    C --> D[用训练好的模型评估 retrieval / RAG 精度]
    B --> E[计算该 h 的硬件代价]
    D --> F[把精度返回给 BO]
    E --> F
    F --> G[BO 选择下一个硬件候选]
```

- 通过NVMe 接口无缝集成进入Storage System。

---

## 我们实际在做的三件事

1. **做一个 AI 联合优化层，自动搜索最优的 CIM 硬件参数和 matching shaper。**  
    由 UNT 主导，建立 BO + NeuroSim + hardware-aware shaper 的闭环：外层 BO 提出候选硬件参数，内层根据该硬件训练对应的 shaper，并在检索任务上评估 Recall@K / nDCG，同时结合硬件代价模型得到 energy、latency、area 等指标，最后输出 Pareto front。
2. **做一个 FPGA 上可运行的 CIM 行为模型，验证最优配置不是纸上谈兵。**  
    由公司和 UNT 共同完成。FPGA 不去复现真实模拟电路，而是作为 Level 3 架构层和系统控制层的验证载体：用 BRAM/DRAM 存 corpus，用 DSP 做 MAC，用数字截断近似 ADC，用固件完成 query 调度、分块、聚合和 Top-K 排序，证明 end-to-end query pipeline 能跑通。
3. **做一个 NVMe 接口打通的软件/固件层，把原型包装成真正的计算存储设备。**  
    由公司主导、UNT 配合。目标是让 host 侧通过标准 NVMe 路径把 query 发到设备，设备端完成 corpus 分块加载、Tile 激活、部分结果聚合和 Top-K 返回。这个动作直接把你们现有 SSD / NVMe 能力和 ZKPU 里已经证明过的 firmware + interface 能力接到 proposal 上。
---

## 团队与分工

**事实:**
- **Lead institution**: UNT(Prof. S. Fu)
- **Subrecipient**: 公司
- **Phase I 要求**: Industry + IHE 两类 → 我们达标
- **Phase II 要求**: National Lab + Industry 两类 → 我们目前**缺 National Lab**,Phase II 前必须找到
- **DOE 对所有工业伙伴资助合计**: ≤总预算 20%
- **Cost share**: For-profit（公司） 需要强制出分配给公司资金 ≥20%,不论 lead 还是 subrecipient
	- 举例：比如总共拿到 600k\$，那么首先只有 600k × 20% = 120k 会分配给公司,公司还需要出 120k × 20% = 24k\$ 参与项目(**注：cost share 的算法见下方 review**)
- **PI 资质**: 必须 permanent 或 indefinitely extensible 职位(tenure/tenure-track/staff),不允许 adjunct/visiting/fellow

---

## 为什么是我们(差异化)

- **懂存储系统和 NVMe 生态。**  
    - 很多 CIM 团队把设备当成一块独立加速器来看，但你们的路线从一开始就是 **CIM-in-SSD**，不是挂一个新卡，而是把计算和存储统一到同一设备里。这使得 NVMe 在这里不是噱头，而是原生接口。
- **能真正把硬件原型做出来，而不只是停留在软件仿真。**  
	- 我们已经有NVMe的整套东西，可以专注在算法层面
    - 纯软件或纯算法团队可以做 NeuroSim、做 benchmark、做 shaping，但通常没有 RTL / firmware / FPGA / device interface 能力。UNT 的 ZKPU 证明了这条链路是能打通的。
- **能把 AI co-design 和 storage-aware hardware integration 绑在一起。**  
    CQ-CiM 证明了“CIM 做 RAG 向量检索”这个方向成立，但它的硬件是固定的，系统验证也停留在 GPU 上的软件仿真；你们的差异化不是简单重复，而是把问题往前推进一步：从“已知硬件下怎样做 shaping”，推进到“硬件参数和 shaping 一起联合优化，并在 NVMe-connected prototype 上验证”。
    

---

## Phase I 9 个月的形状

**三层 prototype 结构** → [[Sources/DoE Genesis CIM 讨论整理 (AI draft)]] §9

- ① AI 搜索层(UNT ML + Bayesian Optimization + NeuroSim)
- ② 硬件层(公司 + UNT RTL,FPGA 上的 CIM 行为模型)
- ③ 软件层(公司 Firmware + UNT NVMe 接口)

**RFA 要求的文档结构(事实):**
- Milestones in the Nine Months(约 1 页)
- Decision Gate Metrics(约 0.5 页,RFA 明确要求 "preference for measurable quantitative metrics")

> [!todo] TODO: 9 个月里程碑 + go/no-go 量化指标
> 见 [[DoE Genesis 待讨论问题]] Q3。[[Sources/DoE Genesis CIM 讨论整理 (AI draft)]] §8.9.7 / §8.9.8 已给出可参考的草案数字(Recall@10 +2pp / energy −20% / BO ≤100 次 / FPGA 预测误差 <3%),团队确认后填入。
