---
created: 2026-04-12
source: Discussion with AI on CIM.md
prompt: 把原始对话转储按主题整理成可参考的事实清单,保留关键数字/引用/决策链,不添加新结论
tags:
  - doe-genesis
  - cim
  - microelectronics
---

# DoE Genesis CIM 讨论整理 (AI draft)

> 本文档是 [[Sources/Discussion with AI on CIM]] 的主题整理版。
> **只读原料,不是工作区**。我的理解和判断要写在 root 的 [[DoE Genesis 申报笔记]](待建)里。
>
> 原文保留在 `Discussion with AI on CIM.md` 不动。本文档按主题压缩,便于快速查找。
> 待讨论问题见 [[DoE Genesis 待讨论问题]]。
> 事实清单(RFA 要求)见 [[Sources/DoE Genesis Mission RFA DE-FOA-0003612 事实清单 (AI draft)]]。

---

## 1. 最终定位与核心叙事

### 1.1 Focus Area
主攻 **Focus Area C**: AI-Driven Architecture Design(ASCR 主导)。
意外收获:最终定型的方案**同时符合 Focus Area D**(3D Non-Volatile Compute-in-Memory Technology)。

### 1.2 核心叙事(一句话版本)
用 AI co-design 方法找到**针对 RAG 向量检索**的最优 **FeFET-based CIM-enabled SSD** 架构,通过 NVMe 接口无缝集成进现有数据中心基础设施。

### 1.3 核心叙事(展开版本)
> 问题: RAG 系统的瓶颈在于把海量 corpus 从 SSD 搬到 GPU。
>
> 解法: 不要搬 corpus——让 SSD 自己做计算。用 AI(Bayesian Optimization + NeuroSim surrogate model)搜索最优的 FeFET CIM-SSD 架构参数;在 FPGA 上实现硬件软件集成原型;通过 NVMe 接口无缝接入数据中心。

### 1.4 为什么 NVMe 不是噱头
NVMe 原本就是 SSD 的协议。当目标设备本身就是**计算存储(Computational Storage)**——corpus 永久住在 NVM 里,query 从 Host 走 NVMe 进来——NVMe 是自然接口而不是强行选择。这和 ZKPU 里 NVMe 的定位一致(让加速器变成可插拔的存储计算设备)。

---

## 2. 团队能力图景

### 2.1 Company
- ✅ Digital design + firmware(主要是 NVMe SSD 方向)
- ✅ RTL / Verilog 级别
- △ ADC 专家但是 contractor,不在可控范围(见 2.4)

### 2.2 UNT(S. Fu 团队)
- ✅ **RTL + FPGA 原型能力**——ZKPU 论文证明(见 2.3)
- ✅ NVMe / 存储接口专长
- ✅ ML 经验(disk health monitoring、flash 环境因素、LLM privacy)
- ✅ NDP(Near-Data Processing)系统软件经验——LSM-tree compaction offload、ACTOR
- ❌ 模拟电路经验
- ❌ CIM 阵列设计经验

### 2.3 关键发现: ZKPU 论文(`../doe-genesis/zkpu.pdf`)
ZKPU 是 S. Fu 团队做的**区块链加速器**,但对本 proposal 的意义远超"做过 RTL":

| 能力 | ZKPU 里的体现 |
|---|---|
| RTL 设计 | 自定义 MSM Core,4 级流水线,hazard-aware scheduler,374-bit 乘法器映射到 FPGA DSP |
| FPGA 原型 | Xilinx VCU118,100MHz,真实 benchmark |
| Firmware | RISC-V SoC 上运行,控制 DMA、寄存器配置、计算调度 |
| 驱动/接口 | Python driver 封装 Linux nvme-cli,标准 NVMe 协议 |
| Co-design | 硬件(MSM Core)+ Firmware(RISC-V)+ 接口(NVMe)三层联动 |

论文 Discussion 里原文提到:

> "A promising direction is the integration of non-volatile flash memories directly onto the MSM accelerator chip..."

他们自己已经在想把 NVM 集成进加速器芯片——这正是 CIM 方向的自然延伸。

**ZKPU 架构和 CIM Level 3 的对应:**
```
ZKPU:         MSM Core + HDMA + RISC-V SoC + NVMe Interface
CIM Level 3:  Tile阵列  + DMA  + Controller + Host Interface
```

### 2.4 ADC contractor
- 做过 SRAM CIM
- 是 contractor 不是员工,**不在可控范围内**
- 价值重新定位:**不是**帮你造 ADC(FPGA 路线用不到真 ADC),而是:
  1. 提供真实 SRAM CIM 的器件测量参数,用来**校准 NeuroSim**
  2. Phase II 走向真实硅片的桥梁
- 绑定方式候选:key personnel / Letter of Collaboration / subcontract

### 2.5 能力缺口
- CIM 模拟行为 → **NeuroSim 填补**(软件)
- 真实器件参数 → ADC contractor 或 CQ-CiM 发表的 FeFET 参数填补
- 模拟电路设计 → Phase I 不需要(数字近似即可)
- **National Lab** → Phase I 不需要,Phase II 才需要

---

## 3. CIM 技术心智模型(五层结构)

### 3.1 为什么需要 CIM
传统冯·诺依曼计算: 搬数据的能量是做乘法的 **100 倍**以上。AI 工作负载 90% 以上能耗在数据搬运,不在计算——这叫 **Memory Wall**。

CIM 解法: 把计算搬到数据旁边,甚至在存储阵列里直接算。

### 3.2 五层总览

| 层级 | 内容 | 对应工具/团队 |
|---|---|---|
| Level 5 应用层 | 神经网络推理 / RAG 向量检索 | 业务场景 |
| Level 4 软件栈 | Compiler / Mapping / Scheduling / Firmware / Driver | 公司 Firmware + UNT NVMe |
| Level 3 架构层 | CIM Tile、Controller、Buffer、Interconnect | **FPGA 仿真** / 公司+UNT RTL |
| Level 2 电路层 | CIM 阵列(行列)、DAC、Sense Amp、ADC | **NeuroSim 覆盖** |
| Level 1 器件层 | SRAM/RRAM/PCM/FeFET 单元,噪声/变异/老化 | **NeuroSim 覆盖** |

### 3.3 Level 1: 器件层
**RRAM 存的不是精确值,是一个分布。**
- "1" → 低阻态(LRS),例 10kΩ
- "0" → 高阻态(HRS),例 1MΩ

同样写入"1"的 100 个 RRAM 单元实际电阻各不相同(制造误差),服从某种分布(log-normal)。

**数字存储关心的问题**: 这个电阻是 0 还是 1(二选一,错了就是 bit error)。
**CIM 关心的问题**: 这个电阻参与了电流求和,偏差多少影响最终 MAC 结果精度?

例: 理想 G = 1/10kΩ,实际 G = 1/9.2kΩ,偏高 9% → 单元乘法结果偏 9% → 100 个单元求和有部分抵消、部分累积 → 最终推理精度例如从 75% 降到 72%。

**MLC(Multi-Level Cell)**: 1 个 RRAM 存 2 bit 需要 4 个可区分的电阻状态,分布要更窄 → 精度要求更高。

### 3.4 Level 2: 电路层
**数据流**:
```
数字输入 x[i]
  ↓ DAC(数字→模拟,引入量化误差)
模拟电压 V[i] 施加到 RRAM 行线
  ↓ RRAM 阵列(V×G = I,列电流求和)
模拟电流 I_col[j](含器件误差,来自 Level 1)
  ↓ Sense Amplifier(放大)
  ↓ ADC(模拟→数字,引入量化误差)
数字输出 y[j](含两层误差)
  ↓ 送往 Level 3
```

**ADC 是瓶颈(NeuroSim 论文数据)**:
- 128×128 CIM 阵列里 ADC 占面积和功耗的 **60–70%**
- ADC 精度和代价**非线性**: 4-bit → 6-bit → 8-bit 面积约 X → 4X → 16X(每加 1 bit 面积翻约 4 倍)
- **Pareto 最优点在 5–7 bit ADC**

**第一个 co-design 依赖**: 器件精度(Level 1)必须和 ADC 精度(Level 2)匹配——如果 ADC 只有 4-bit,Level 1 器件再精确也没用。

### 3.5 Level 3: 架构层
**单个 Tile**:
```
┌─────────────────────────────────┐
│           CIM Tile              │
│  ┌──────────────────────────┐   │
│  │   RRAM/SRAM 阵列          │   │  ← Level 2 模拟部分
│  │   DAC | ADC              │   │
│  └──────────────────────────┘   │
│  ┌──────────┐  ┌─────────────┐  │
│  │本地Buffer│  │Tile Controller│ │  ← Level 3 数字部分
│  └──────────┘  └─────────────┘  │
└─────────────────────────────────┘
```

**多 Tile 组成 Chip**:
```
Tile 0 | Tile 1 | Tile 2 | ... 
    ↕ Interconnect(总线/Mesh)
Global Buffer
Global Controller
Host Interface(NVMe/PCIe)
```

**一个 128×128 阵列**只能存 16,384 个权重。ResNet-50 有 2500 万个参数——必须拆分到多个 Tile(Mapping 问题)。

**关键设计决策**:
1. Mapping: 按列分割 / 按行分割 / 组合
2. Global Buffer 大小
3. Interconnect 拓扑(Bus vs Mesh)

### 3.6 Level 4: 软件栈
- Compiler: 把神经网络映射到硬件
- Mapping: 权重分配到哪个阵列
- Scheduling: 计算顺序
- Driver/Firmware: 控制硬件

公司 RTL + Firmware 背景直接对应 Level 3–4 的交界。

### 3.7 层间联合优化(为什么不能分开做)
- ADC 精度(L2) → 决定推理精度(L5)
- Mapping 策略(L4) → 决定哪些阵列被使用(L3) → 影响功耗
- 阵列大小(L3) → 决定局部求和的累积误差(L2)
- 器件噪声(L1) → 决定需要多少 ADC 精度补偿(L2)

设计空间 = 所有层参数的笛卡尔积 → 极大 → 暴力搜索不可行 → 需要 AI。

---

## 4. 工具栈定位

### 4.1 NeuroSim V1.5(Georgia Tech, C++)
**重要修正**: NeuroSim **同时覆盖 Level 1 和 Level 2**,不只是器件层。

用户输入:
- 器件参数(L1): RRAM 电导分布均值/方差、drift 速率
- 电路参数(L2): ADC 精度(1–8 bit)、DAC 精度、阵列大小

内部流程:
```
从器件分布采样实际电导 → 模拟 DAC 量化 → 模拟电流求和(MAC)
→ 模拟 ADC 量化 → 输出推理精度 + TOPS/W + 面积估算
```

支持 TensorRT 集成,可直接跑真实神经网络。学术界普遍接受作为评估平台。

### 4.2 FPGA(Level 3 数字行为模型)
FPGA **不是**复制真实 CIM,是**数字近似的行为模型**。每个 Level 2 模拟组件都有对应的数字近似:

| 真实硬件 | FPGA 上的等价实现 |
|---|---|
| RRAM 电导值 | BRAM 里存的定点数权重 |
| 电流求和(MAC) | DSP Block 做整数乘加(ZKPU 已用过) |
| 器件噪声(L1) | LFSR 随机数生成器注入高斯噪声 |
| ADC 量化 | 把累加结果截断到 K bit(一行 Verilog) |
| DAC | 直接用数字输入,不需要转换 |

ADC 近似示例:
```verilog
// 6-bit ADC: 把 16-bit 累加结果截断到 6-bit
assign adc_output = mac_result[15:10];
```

### 4.3 工具分工
- **NeuroSim**: 告诉你"这个 CIM 设计参数下精度和功耗是多少"
- **FPGA**: 告诉你"compiler/mapping 软件在 CIM 硬件行为上能不能跑通"、"控制逻辑和 NVMe 接口是否正确"
- **两者互补,缺一不可**
- FPGA **不需要**证明性能比 GPU 好——性能/能耗论证靠 NeuroSim

### 4.4 CQ-CiM 论文(`../doe-genesis/CQ-CiM: Hardware-Aware Embedding Shaping for Robust.pdf`)
**他们做了什么**:
- 真实流片 FeTET crossbar(28nm CMOS)——但只用来**测量器件噪声参数**
- RAG 实验**全部在 NVIDIA A10 GPU 上跑软件仿真**,不在真实 CIM 上
- 软件框架联合训练 LoRA adapter + Dense 压缩头(384D→128D)+ 噪声注入 + N2UQ 量化
- 解决"怎么把高精度高维 embedding 适配到已知固定的 CIM 硬件"

**他们没做**:
- CIM 硬件本身怎么设计(阵列大小、ADC bit 数、NVM 类型、Tile 组织)——这些是**固定的约束**,不是优化对象
- FPGA 原型
- 完整系统的 hardware-software 集成

**对本 proposal 的意义**:
- 证明"CIM 做 RAG 向量检索"方向真实、有价值——不需要自己论证,引用即可
- 定位互补:
  - CQ-CiM: 硬件固定 → 优化软件(embedding 适配硬件)
  - 我们: AI 同时优化硬件+软件(co-design)
  - CQ-CiM 的方法可以直接跑在我们 AI 找到的最优硬件上
- CQ-CiM 已经公开了 FeFET 的器件参数(Table 1),可以直接用来校准 NeuroSim——合规的学术做法

---

## 5. 技术路线的演进(决策链条)

### 5.1 初始三个方向
| | 方向 A: ADC+CIM 联合优化 | 方向 B: NVM 可靠性建模 | 方向 C: 存储 workload CIM 软件栈 |
|---|---|---|---|
| UNT 资源 | ✗ | ✅ 强 | ✅ 强 |
| 公司 digital design | 部分 | 部分 | ✅ |
| 公司 firmware | ✗ | 部分 | ✅ 强 |
| contractor ADC | ✅ 但不可控 | ✗ | ✗ |
| 9 个月可交付 | 风险高 | 中 | 中 |

**结论**: A 因 contractor 不可控降权。storage reliability 和 CIM 的连接比较间接(只对 retention drift、endurance 有用),B 不是最强的连接点。UNT 的 **NDP 工作**才是更直接的连接。

### 5.2 候选工作负载评估(重大节点)
经过 3 个方向之后,问题变成"具体的存储计算里哪个配 CIM?":

| 候选 | 计算本质 | CIM 匹配度 | 结论 |
|---|---|---|---|
| **Erasure Coding** | GF(2^8) 矩阵乘法(XOR) | CIM 做实数电流求和,两者不匹配 | ❌ 技术不通 |
| **LSM-tree Compaction** | 排序、合并、比较 | CIM 擅长密集矩阵运算,这是 NDP 场景 | ❌ 错误工具 |
| **Vector Similarity Search(MIPS)** | 向量点积 = 矩阵乘法 | 完美匹配 | ✅ 技术最匹配,市场最热(RAG) |
| **存储管理 ML 模型(disk health)** | 神经网络推理 | 完美匹配 | ✅ 叙事自洽但市场规模小 |

**最终选择: RAG 向量检索**。理由:
- 技术匹配完美(MIPS = 大量向量点积)
- 向量存在 NVM 里,NVMe 读取,CIM 计算——叙事闭环
- DoE 明确提到"rapid growth of domestic data centers",RAG 是核心需求
- 把所有背景串起来: CIM 做计算 + NVM 存向量 + NVMe 做接口 + UNT 存储+ML + 公司 RTL+Firmware

### 5.3 Vision A vs Vision B(架构定义)
用户的关键追问: "NVMe 主要是为了 SSD 设计的,如果只是模拟一张加速卡那 NVMe 价值在哪?"

**Vision A: CIM 加速卡(碰巧用 NVMe)**
- Host → NVMe → FPGA 加速卡(DRAM 存 corpus)→ 返回结果
- NVMe 的价值: 只是方便的标准接口(和 ZKPU 一样)
- 问题: 为什么不用 PCIe/CXL?

**Vision B: CIM-in-SSD(计算存储设备)**
- Host → NVMe → SSD 设备(NVM 阵列既存储又计算)→ 返回结果
- NVMe 的价值: 这本来就是 SSD 的接口,天然合理
- 同一块物理 NVM 阵列: 读写文件时是普通 SSD,发 query 时是 CIM 计算阵列
- corpus 根本就没有离开过存储设备——这才是"无数据搬运"的真正来源

**最终选 Vision B**。

### 5.4 同时符合 Focus Area C 和 D
Focus Area D 原文:
> "enable back-end-of-line integration of 3D non-volatile memory for electronic, optoelectronic, or photonic computing applications"

**BEOL(Back-End-Of-Line)集成** = 把 NVM 层叠在逻辑芯片上方 = CIM-in-SSD 的制造方式。

FeFET 合适的原因:
- 下一代 Flash 的候选技术
- 可 BEOL 集成(不影响底层逻辑层)
- 同一个 FeFET 单元可存数据 AND 做 CIM 计算
- CQ-CiM 论文用的就是 FeFET

注意: Phase I 只能申报单一 focus area,因此主申 C,但叙事里点出与 D 的对应。

---

## 6. 核心论点:CIM vs GPU

### 6.1 GPU 的根本瓶颈
RAG 向量检索,1M 个 128 维 embedding(FP32):
```
corpus 大小 = 1,000,000 × 128 × 4 bytes = 512 MB

每次 query: 把 512 MB 从存储搬到 GPU HBM → 计算点积
内存访问能量 >> 计算能量(差 100 倍)
即使是 HBM,每次 query 都要搬这 512 MB
```

### 6.2 真实 CIM 的解法
```
corpus 永久存在 NVM(非易失性存储)里
  → 作为 CIM 阵列的"权重",不移动

每次 query:
  → 只传输 1 个 query 向量(128 × 8 bit = 128 字节)
  → 点积计算在存储阵列内部发生(无搬运)
  → 只返回 Top-K 的索引(几十字节)

数据移动减少量: 512 MB → 128 字节 + 返回结果
              ≈ 减少 400 万倍的数据搬运
```

**核心**: CIM 的优势是**消灭数据搬运**,不是加快计算本身。

### 6.3 FPGA 不比 GPU 好——也不需要
- GPU(A100)HBM 带宽 3.9 TB/s,FPGA 比不过,**也不需要比**
- FPGA 在本 proposal 里的角色是**验证工具**,不是最终产品
- FPGA 证明: 硬件控制逻辑正确 / Firmware 调度正确 / NVMe 接口工作 / 软件栈对
- 性能和能耗的论证**靠 NeuroSim**

### 6.4 Phase II 愿景
基于 Phase I 找到的最优配置流片真实 FeFET CIM-SSD,实测验证 NeuroSim 的预测。

---

## 7. RAG 向量检索的具体计算

### 7.1 和 MSM/ZKPU 的对比
| MSM(ZKPU) | RAG MIPS(本项目) |
|---|---|
| 374-bit 大整数乘法 | 8-bit 定点数乘法 |
| 有限域取模(昂贵) | 普通整数加法(便宜) |
| bucket 之间有依赖 | 各列完全独立,无依赖 |
| 深度 pipeline(必须) | 浅 pipeline(可选) |
| 计算是瓶颈 | 规模(M 的大小)是瓶颈 |

**结论**: RTL 层面比 ZKPU **简单得多**——这对 9 个月 Phase I 可行性是好消息。

### 7.2 具体计算例子(4 个 corpus × 4 维,简化)
**第一步**: corpus 存成权重矩阵
```
         E1    E2    E3    E4    ← 4 个 corpus 向量(列)
Row 0:  [0.9] [-0.5] [0.7] [0.1]
Row 1: [-0.2] [0.7] [-0.4] [0.9]
Row 2:  [0.4] [-0.3] [0.6] [-0.2]
Row 3:  [0.1] [0.8] [0.3] [0.5]
```
corpus 不变时权重不需要重写——这正是 "weights stationary" 的模式。

**第二步**: query 作为输入施加到所有行
```
query q = [0.8, -0.3, 0.5, 0.2]
Row 0 施加 V = 0.8
Row 1 施加 V = -0.3  (负值用差分对处理)
Row 2 施加 V = 0.5
Row 3 施加 V = 0.2
```

**第三步**: 列电流自动求和(物理并行,一个时钟周期完成 4 个点积)
```
Col 0 = 0.8×0.9 + (-0.3)×(-0.2) + 0.5×0.4 + 0.2×0.1 = 1.00 → dot(q, E1)
Col 1 = 0.8×(-0.5) + ...                             = -0.60 → dot(q, E2)
Col 2 = ...                                          = 1.04  → dot(q, E3)
Col 3 = ...                                          = -0.19 → dot(q, E4)
```

**第四步**: ADC 量化,找 Top-K
```
数字结果: [1.00, -0.60, 1.04, -0.19]
Top-1: E3(相似度 1.04)→ 返回给 LLM 作为上下文
```

### 7.3 Mapping 和并行结构(规模化)
100 万个向量装不进一个 Tile:
- Corpus: 1M × 128D 矩阵
- 一个 128×128 Tile: 只能存 128 × 128 个值
- 需要: 1M / 128 = **7812 个 Tile 的容量**

**Firmware 要做的**:
1. 把 corpus 分块存入多个 Tile(数据加载)
2. 对同一 query,依次或并行激活各 Tile
3. 收集各 Tile 的部分点积结果
4. 聚合后排序,返回 Top-K
5. 通过 NVMe 把结果发回 Host

这和 ZKPU 里 RISC-V 固件协调 bucket accumulation 的角色**一样**——确定性的固件调度逻辑,不是 RL。

---

## 8. AI 方法:BO + 扩展层(Hardware-Aware Embedding Shaping)

### 8.1 为什么不是 RL
RL 擅长的场景:
- ✅ 序列决策(每步动作影响下一步状态)
- ✅ AlphaChip: 芯片布局(放置每个模块的顺序有依赖)
- ✅ 编译器优化(每个变换影响后续可用变换)

用在 CIM 设计空间搜索的缺陷:
- ❌ 参数之间无"时序依赖"——先选 ADC 精度还是先选阵列大小,结果一样
- ❌ **样本极度低效**: RL 需要数千到数万次评估,NeuroSim 每次几分钟 → 不可行
- ❌ 多目标优化(精度 vs 功耗)处理复杂

### 8.2 为什么是 BO
这个问题和 **Neural Architecture Search(NAS)** 本质相同——在离散参数空间找最优硬件配置。

BO 的优势:
1. **样本高效**: 只需 50–200 次 NeuroSim 评估(RL 需数万次)
2. **专为黑盒、评估代价高的问题设计**——NeuroSim 正是这类问题
3. **天然支持多目标(Pareto front)**——直接找 TOPS/W vs 精度权衡曲线
4. **成熟库**: BoTorch(Meta)、Ax、Optuna——UNT 不需要从零实现

### 8.3 BO 实际流程
```
Step 1: 随机采样 20 个配置,跑 NeuroSim,得初始数据
Step 2: 用 Gaussian Process 拟合 surrogate model
Step 3: 用 acquisition function 选下一个最有价值的配置
Step 4: 跑 NeuroSim,更新 surrogate model
Step 5: 重复 Step 3–4,约 50–100 次后收敛
Step 6: 输出 Pareto 最优配置集合
```

### 8.4 RL 仍然有位置
如果问题扩展到**编译器层面**——"如何把 RAG 的 embedding 计算序列映射到 CIM Tile"——mapping/scheduling 问题是序列决策,RL 更合适。

```
参数空间搜索(CIM 架构选择)→ Bayesian Optimization
Mapping/Scheduling(软件栈)  → RL 或启发式算法
```

本 proposal 先用 BO 做参数搜索,RL 不进入 Phase I。

### 8.5 搜索空间(候选)
```
阵列大小 ∈ {32×32, 64×64, 128×128, 256×256}
ADC 精度 ∈ {1, 2, 4, 6, 8} bit
NVM 类型 ∈ {SRAM, RRAM, FeFET}
Embedding 维度 ∈ {64, 128, 256}
量化精度 ∈ {1, 2, 4} bit
Tile 数量、Buffer 大小、Interconnect 拓扑 ...
```

具体搜索空间、目标函数(单目标 vs 多目标)、baseline(随机 / grid / 手工调参)未定 → 见 [[DoE Genesis 待讨论问题]] Q2。

### 8.6 BO 够"AI"吗?"Frontier AI" 的评审期待

RFA 原文用的不是普通 "AI",是 **"Frontier AI"**:
> "Frontier AI coupled with heterogenous and multiscale data..."

在 2026 年的 Genesis Mission 评审默认里,"Frontier AI" 指向 LLM / foundation models、multi-agent systems、generative models(diffusion / flow matching)、RL for sequential decision、LLM-based scientific agents。

**Bayesian Optimization + Gaussian Process 本质上是 2018 年前的经典 ML for hyperparameter optimization**——技术上没错,但在 "Frontier AI" 这个词下 ceiling 偏低,评审会觉得没拿出配得上 Challenge 9 的野心。

**结论**: 单层 BO 作为全部 AI 内容,Criterion 1(Scientific Merit)分不高。需要额外的 AI-as-method 层。

### 8.7 AI-as-tool vs AI-as-method(关键区分)

| 类型 | 例子 | 对 proposal 的价值 |
|---|---|---|
| **AI 作为工具**(外部生产力) | Copilot / Cursor / Claude Code 协助写 RTL 和 firmware | **零** — 是执行效率,不是研究贡献,不能写进 Narrative |
| **AI 作为方法**(系统内部) | 是系统的一部分,是研究对象本身 | **Criterion 1 AI 得分全部在这里** |

团队用 Copilot 加速开发属于第一类。Criterion 1 的"AI 优势"评分只看第二类。

### 8.8 扩展 AI 层的候选评估(四选)

以下四个候选都是 2024–2025 真实研究方向,每个标契合度和风险:

#### Candidate A: LLM-based Architecture Generator
- **做什么**: LLM 根据 BO 历史结果提议新的架构变体(结构创新,不只是参数值)
- **先前工作**: DeepMind AlphaEvolve(2025)、LLM-for-RTL 方向
- **契合度**: ★★★★ — 和 BO 互补(BO 在固定空间搜,LLM 扩展空间本身)
- **风险**: 中

#### Candidate B: Compiler/Mapping Agent 【**已撤回,不推荐**】
- **做什么**: LLM agent 把 RAG 计算图映射到 CIM Tile(分块、调度、Top-K 合并)
- **为什么撤回**: RAG brute-force 场景下 mapping 问题是**平凡的**——static corpus + 一次 query 扫全部 + firmware 做 Top-K,不存在需要 agent 解决的决策
- Mapping 只在以下约束下才是真问题: 物理阵列 < Corpus(时分复用)、ADC 数量 < 列数、多种 NVM 混用、功耗密度限制、Corpus 动态更新、多 query 并发、可变精度。**RAG + CIM-in-SSD 大部分踩不中**
- 最初排到 ★★★★★ 是被 RFA 原文 "hardware/software interactions" 字面 match 骗了,具体场景一问就穿

#### Candidate C: Multi-Agent Co-design Loop
- **做什么**: 多个 LLM agent 扮演硬件设计师 / compiler / 可靠性分析师,辩论迭代 CIM 设计
- **先前工作**: Sakana AI Scientist、AutoGen
- **契合度**: ★★★★★(字面 match "AI-driven co-design")
- **风险**: 高(9 个月内做 multi-agent 系统是真实工程挑战)

#### Candidate D: Foundation Model for CIM Benchmark Data
- **做什么**: 训练 transformer 作为通用 CIM surrogate,输入(器件+架构+workload),输出(TOPS/W, accuracy)
- **契合度**: ★★★
- **风险**: 中-高(公开数据可能不够)

#### Candidate F: Learned Embedding Shaping (Hardware-Aware) 【**Phase I 主推**】
详见 §8.9。契合度 ★★★★★,风险中。

### 8.9 Candidate F 详细方案:Hardware-Aware Embedding Shaping

#### 8.9.1 核心区别(vs CQ-CiM)

|        | CQ-CiM                                | Candidate F                           |
| ------ | ------------------------------------- | ------------------------------------- |
| 硬件     | 固定(人工选定 256×256, 2bit/cell, 6bit ADC) | 变量(BO 搜索)                             |
| Shaper | 固定维度 128D,均匀 2bit 量化                  | 可变维度(=hw cols),**学习式 bit allocation** |
| 优化     | 只训练 shaper                            | 硬件参数和 shaper 参数**同时**优化               |
| 解决的问题  | 给定硬件,如何压 embedding                    | 硬件和 embedding 的耦合最优解                  |

**核心观察**: shaper 的最优参数依赖于硬件配置,硬件的最优配置也依赖于 shaper 能做多好——**这是一个耦合问题**,必须联合优化。

#### 8.9.2 Hardware-Aware Shaper 网络结构

```python
class HWAwareShaper(nn.Module):
    def __init__(self, target_dim, bit_budget, max_bits=4):
        super().__init__()
        self.compressor = nn.Linear(768, target_dim)  # 768 = BERT-base dim

        # ★ 关键创新 1: 学习式 bit allocation(每维可用不同 bit 数)
        self.bit_logits = nn.Parameter(torch.zeros(target_dim, max_bits))

        # ★ 关键创新 2: 学习式量化阈值(非均匀)
        self.thresholds = nn.Parameter(torch.randn(target_dim, 2**max_bits - 1))

        self.bit_budget = bit_budget  # 总比特预算(由硬件决定)

    def forward(self, x):
        z = self.compressor(x)
        bits_per_dim = gumbel_softmax(self.bit_logits)   # 可导的 bit 分配
        z_q = differentiable_quantize(z, bits_per_dim, self.thresholds)
        return z_q
```

和 CQ-CiM 的 shaper 对比:
- CQ-CiM: `target_dim=128` 固定,`bits=2` 均匀 → 每维 2 bit
- Candidate F: `target_dim` 由硬件决定,**bits 每维不同**(重要维度 3 bit,次要 2 bit,边缘 1 bit 甚至扔掉)

#### 8.9.3 联合训练循环

```python
bo = BayesianOptimizer(hw_space, objectives=['recall', 'energy'])

for trial in range(100):   # Phase I 的 100 次 NeuroSim 预算
    # 外层: BO 采样硬件
    hw = bo.suggest()   # {cols=96, rows=160, cell_bits=2, adc_bits=5, nvm=FeFET}

    shaper = HWAwareShaper(
        target_dim=hw['cols'],
        bit_budget=hw['cols'] * hw['cell_bits']
    )

    # 内层: 训练 shaper(短训 20 epoch)
    for epoch in range(20):
        for q, d_pos, d_neg in train_loader:
            q_cim, pos_cim, neg_cim = shaper(q), shaper(d_pos), shaper(d_neg)

            # 噪声注入: 来自 NeuroSim 针对"这个硬件"的噪声模型
            noise_sigma = neurosim.noise_model(hw)
            q_cim   += torch.randn_like(q_cim)   * noise_sigma
            pos_cim += torch.randn_like(pos_cim) * noise_sigma

            L_retrieval = InfoNCE(q_cim, pos_cim, neg_cim)
            L_budget    = F.relu(shaper.effective_bits() - hw_budget)   # 软约束
            L_hw_cost   = neurosim.energy_proxy(hw)                      # 能量惩罚

            loss = L_retrieval + λ1 * L_budget + λ2 * L_hw_cost
            loss.backward()
            optimizer.step()

    # 评估并回给 BO
    recall = eval_recall_at_10(shaper, hw, val_set)
    energy = neurosim.predict_energy(hw, shaper.effective_bits())
    bo.observe(hw, (recall, energy))

pareto_front = bo.get_pareto_front()
```

#### 8.9.4 期望的具体结果(示意数字)

|                  | CQ-CiM(固定硬件) | Candidate F(联合优化)                    |
| ---------------- | ------------ | ------------------------------------ |
| 阵列形状             | 256×256(正方)  | **96×160**(非正方)                      |
| Cell bits        | 2(均匀)        | 2(均匀)                                |
| ADC bits         | 6            | **5**(降配)                            |
| Bit allocation   | 每维 2 bit 均匀  | **可变**: 重要维度 3 bit,次要 2 bit,边缘 1 bit |
| 实际 embedding dim | 128          | 96                                   |
| **Recall@10**    | **93%**      | **96%**                              |
| **Energy/query** | **100 pJ**   | **70 pJ**                            |

#### 8.9.5 AI 实际"发现"了什么(Narrative 卖点)

每个发现评审追问都能答出具体机制:

1. **非正方阵列(96×160)比正方(128×128)更优**
   - CQ-CiM 发现不了: 他们人工选正方阵列来自常规 memory 设计直觉
   - Candidate F 发现: BO 没有这种偏见,发现 96 列的 ADC 数量刚好够、160 行的 MAC 累积误差还在 shaper 能补偿的范围内——一个非直观的甜蜜点

2. **可变 bit allocation(某些维度 3 bit 某些 1 bit)**
   - CQ-CiM 发现不了: 他们 bit 数是 fixed hyperparameter
   - Candidate F 发现: `bit_logits` + gumbel softmax 端到端可导,网络训练时自己发现某些 embedding 维度(语义主题)需要细粒度,某些(风格特征)几乎无关——**数据驱动**不是人工设定

3. **ADC 可以从 6 bit 降到 5 bit**
   - 为什么能降: shaper 和 BO 互相反馈——BO 试 5 bit ADC → shaper 训练时看到 5 bit 量化噪声 → shaper 学会"把重要信息放在对量化不敏感的维度" → 精度不掉 → BO 敢继续用 5 bit
   - **这才是 "co-design" 的真正含义**: 硬件敢激进是因为软件学会 compensate
   - **这件事在 CQ-CiM 的静态硬件假设下原理上就做不到**

#### 8.9.6 和 Focus Area C 原文的对应

Focus Area C 最核心一句: **"enabling optimization of complex hardware/software interactions"**

Candidate F 里的 "complex interaction" 就是 **shaper 和 ADC 精度之间的互相补偿**。AI 的作用不是选参数,是**发现并利用这种补偿关系**。这是评审读完觉得"这个团队真的做到 co-design 了"的那种技术内容。

#### 8.9.7 Phase I go/no-go 指标草案

基于 **MS MARCO passage retrieval benchmark**,联合优化 (hardware + shaper) vs CQ-CiM 固定硬件 baseline:

- **相对精度**: Recall@10 相对提升 ≥ 2 个百分点 **或** 同等 Recall@10 下 energy/query 降低 ≥ 20%
- **搜索效率**: BO 在 ≤ 100 次 NeuroSim 仿真预算内收敛到 Pareto front
- **硬件验证**: FPGA 上 end-to-end query pipeline 跑通,MS MARCO 前 1K 样本实测精度与 NeuroSim 预测误差 < 3%

每一条都是定量的。第一条是"AI 产生了更好的解",第二条是"BO 的 AI advantage"(RFA 要求),第三条是"FPGA 证明可复现"。

**这是 [[DoE Genesis 待讨论问题]] Q3 的一个候选答案**,仍需团队确认数字。

#### 8.9.8 9 个月里程碑草案

| 月 | 工作 | 负责 |
|---|---|---|
| 1–2 | baseline shaper(CQ-CiM 风格,固定 HW),跑通 MS MARCO 训练 | UNT ML |
| 2–3 | 集成 NeuroSim 作噪声源 + 硬件代价估计器 | UNT + 公司 |
| 3–5 | BO 外层循环,小搜索空间(3 个 HW 参数)先跑通 | UNT ML |
| 5–7 | 扩到完整搜索空间,加入 learned bit allocation | UNT ML |
| 7–8 | 最优配置下 FPGA 实现,验证硬件软件 pipeline | 公司 RTL + Firmware |
| 8–9 | MS MARCO + BEIR 完整评测,写 Phase II proposal | 全员 |

#### 8.9.9 风险与缓解

| 风险 | 缓解 |
|---|---|
| 外层循环训 shaper 太贵 | Early stopping + shaper warm start(上次 hw 的权重作为起点) |
| NeuroSim 噪声模型不准 | 用 CQ-CiM 发表的 FeFET 实测参数校准,或绑定 ADC contractor |
| MS MARCO 不是最好 benchmark | 同时在 BEIR、TREC-DL 上评估 |
| 团队没做过 BO | 用 BoTorch/Ax 成熟库,不自实现 |

#### 8.9.10 已知天花板

Candidate F 的天花板被 CQ-CiM 限定——他们已证明 RAG+FeFET CIM 可行,Candidate F 的贡献是**把静态硬件假设升级成可学习**。这是清晰的 delta 但不是革命。评审会觉得"合理、可行、有贡献",不会觉得"moonshot"。

若要冲 moonshot → 见 §8.10 关于 Candidate A 叠加的讨论。

### 8.10 AI 方法的最终推荐

**Phase I**: 单做 **Candidate F**(Learned Embedding Shaping + BO 联合优化)
- 理由: 风险可控、delta 清晰、pipeline 完整、CQ-CiM 作为 related work 直接对标、评审易懂

**Phase II**: 叠加 **Candidate A**(LLM Architecture Generator)
- 理由: 让 LLM 提出 CQ-CiM 和现有 CIM 论文都没想过的 Tile 结构,由 BO+shaper 验证。更高天花板,更高风险,适合 Phase II 的 3 年窗口

**Phase II 目标: 完整三层 AI 架构**

```
┌─────────────────────────────────────────────┐
│  外层: LLM Architecture Generator (A)       │
│  提议新的 CIM Tile 结构 / 阵列组织          │
└─────────────────────────────────────────────┘
                  ↕
┌─────────────────────────────────────────────┐
│  中层: BO + NeuroSim Surrogate              │
│  对每个结构做硬件参数搜索                    │
└─────────────────────────────────────────────┘
                  ↕
┌─────────────────────────────────────────────┐
│  内层: Learned Embedding Shaper (F)         │
│  联合优化 embedding 压缩 + bit allocation    │
└─────────────────────────────────────────────┘
```

**关键原则**: 绝不同时上 4 层 AI。深做一层比浅尝四层强十倍——Criterion 1 + Criterion 2 都偏好深度而非数量。

---

## 9. Phase I Prototype 的三层结构

```
┌─────────────────────────────────────────────┐
│  Phase I Prototype                          │
│                                             │
│  ① AI 联合优化层(UNT ML)                    │
│     BO(硬件参数)+ HWAwareShaper(软件)     │
│     内层梯度训练,外层 BO 采样               │
│     详见 §8.9                                │
│     输出: 最优(硬件配置, shaper 权重)对    │
│                    ↓                        │
│  ② 硬件层(公司 + UNT RTL)                   │
│     FPGA 上的 CIM 行为模型                  │
│     - DSP 做 MAC                            │
│     - DRAM 存 corpus embeddings             │
│     - 截断模拟 ADC 量化                     │
│                    ↓                        │
│  ③ 软件层(公司 Firmware + UNT)              │
│     - Corpus 分块加载固件                   │
│     - Query 调度与 Tile 激活                │
│     - 部分结果聚合与 Top-K 排序             │
│     - NVMe 接口(ZKPU 直接复用)              │
└─────────────────────────────────────────────┘
```

### 9.1 目标系统(FPGA 在模拟什么)
**目标: 一块 FeFET-based CIM-enabled SSD**
- NVM 阵列存储 RAG corpus(NVMe 可读写)
- 同一阵列做向量相似度计算(CIM)
- 通过 NVMe 接收 query,返回 Top-K

**FPGA 如何模拟**:
- FPGA DRAM 替代 FeFET NVM 阵列(存 corpus)
- DSP Block 替代 FeFET 的模拟 MAC 计算
- ADC 截断模拟 FeFET 量化效果
- **NVMe 接口保持真实**(不是模拟)
- NeuroSim 提供真实 FeFET 的性能/功耗预测

### 9.2 RTL 分工(待定)
UNT(ZKPU)和公司(NVMe SSD)两边都有 RTL 能力——用户确认是"互补"。具体怎么切见 [[DoE Genesis 待讨论问题]] Q1。

---

## 10. 对 Focus Area C 要求的逐项对照

Focus Area C 原文:
> "Develop and apply AI-based methodologies to **model**, **prototype**, **integrate** hardware and software development in the design of **next-generation computing architectures**, enabling **optimization of complex hardware/software interactions**, **multi-scale systems modeling**, and **identification of highly efficient, application-specific computing architectures**."

| 要求关键词                                       | 覆盖程度        | 载体                                         | 最大风险                 |
| ------------------------------------------- | ----------- | ------------------------------------------ | -------------------- |
| AI-based methodologies                      | △ 方向对,细节待定  | Surrogate model + Bayesian Optimization    | 需要说清具体 AI 方法(见 Q2)   |
| model                                       | ✅           | NeuroSim + CQ-CiM 发表参数 + ADC contractor 实测 | 贡献是使用不是创建 NeuroSim   |
| prototype                                   | ✅           | FPGA 行为模型(ZKPU 证明可行)                       | 数字近似,非真实模拟           |
| integrate hardware and software             | ✅           | 公司 RTL + Firmware + UNT NVMe(ZKPU 已验证)     | 无——最强项               |
| next-generation computing architectures     | ✅           | CIM 本身(beyond-Moore 公认路线)                  | 无                    |
| optimization of complex H/W-S/W interaction | ✅ **核心差异化** | CIM 阵列参数(硬件)+ embedding 压缩/量化(软件)联合优化      | 需要量化 AI advantage    |
| multi-scale systems modeling                | ✅           | 器件→电路→架构→系统四个尺度(NeuroSim + FPGA 天然覆盖)      | 需要在 narrative 里明确点出来 |
| application-specific                        | ✅           | RAG 向量检索(CQ-CiM 作 related work 支撑)         | 无                    |

**最需要补的一点**: Criterion 1(Scientific Merit)会第一个追问"AI advantage 是什么",需要可量化的 baseline comparison claim。

---

## 11. 关键外部材料速查

| 材料 | 路径 | 用途 |
|---|---|---|
| RFA PDF | `../doe-genesis/DE-FOA-0003612.pdf` | 148 页,Challenge 9 在 PDF 第 30–32 页 |
| NeuroSim 论文 | `../doe-genesis/cim-sim.pdf` | 14 页,ADC 占 60–70% 面积/功耗,5–7 bit 最优 |
| ZKPU 论文 | `../doe-genesis/zkpu.pdf` | UNT 的 RTL+FPGA+Firmware+NVMe 能力证明 |
| CQ-CiM 论文 | `../doe-genesis/CQ-CiM: Hardware-Aware Embedding Shaping for Robust.pdf` | RAG+FeFET CIM 的 related work,器件参数可引用 |

---

## 12. 决策与结论速查

| 问题 | 决策 | 理由 |
|---|---|---|
| 主攻哪个 Focus Area? | **C**(附带对应 D) | CIM 是 next-gen architecture;最终方案 BEOL+FeFET 也符合 D |
| 谁是 lead? | UNT(学术机构) | 避免 for-profit 的 lead 行政复杂度 |
| 公司 lead 还是 subrecipient? | subrecipient | 但即便如此 for-profit **仍需 ≥20% cost share**(RFA 明文) |
| 用什么 CIM 器件? | **FeFET**(叙事主线)+ SRAM/RRAM 作 baseline | BEOL 兼容、CQ-CiM 已发表参数 |
| 用什么 AI 方法(Phase I)? | **BO + Hardware-Aware Embedding Shaping(Candidate F)** | Phase I 主推,见 §8.9;CQ-CiM 作为直接对标 |
| AI 扩展层(Phase II)? | **LLM Architecture Generator(Candidate A)** | 见 §8.10;更高天花板,适合 3 年窗口 |
| Compiler/Mapping Agent 作为 AI 层? | **撤回** | RAG brute-force 场景下 mapping 问题平凡,见 §8.8 |
| 单 BO 够"AI"吗? | **不够** | "Frontier AI" 评审期待更多,见 §8.6 |
| 工作负载是什么? | **RAG 向量检索(MIPS),基于 MS MARCO benchmark** | 技术匹配 + 数据中心 + 自洽叙事 |
| 基座在哪? | **NeuroSim(虚拟基座)+ FPGA(数字行为模型)** | 9 个月可交付,学术界接受 |
| National Lab? | **Phase I 不要,Phase II 必须** | Phase I 只需 2/3 类别,Industry+IHE 够 |
| Phase I 产品级指标? | **不需要**(Criterion 4 只适用于 applied tech development) | Phase I 是方法论验证 |
| NVMe 的定位? | **计算存储设备的原生接口**(Vision B) | 不是加速卡,是 CIM-in-SSD |
| FPGA 是否要打过 GPU? | **不需要** | FPGA 是验证工具,性能论证靠 NeuroSim |

---

## 13. 已解决 vs 待解决

### 已解决(不用再讨论)
- 工作负载: RAG 向量检索(MIPS),benchmark 用 MS MARCO(主)+ BEIR / TREC-DL(辅)
- AI 方法 Phase I 主线: **BO + Hardware-Aware Embedding Shaping(Candidate F)**,联合优化硬件参数和 shaper
- AI 方法 Phase II 延伸: **LLM Architecture Generator(Candidate A)**
- 撤回: Compiler/Mapping Agent 作为 AI 扩展层(RAG brute-force 场景下 mapping 问题平凡)
- 否定: 单层 BO 作为全部 AI 内容(不够 "Frontier AI")
- 基座: NeuroSim + FPGA
- 架构定位: CIM-in-SSD(Vision B),不是加速卡
- 器件: FeFET(主)+ SRAM/RRAM(baseline)
- 团队角色: UNT lead,公司 subrecipient
- Focus Area: C 主、D 附带
- Phase I 和 Phase II 策略: 先进 Phase I,Phase II 再找 National Lab
- CIM vs GPU 的核心论点: 消灭数据搬运
- FPGA 的角色: 验证工具,不是性能对手
- IP 归属: 公司可保留,DOE 拿政府用许可(OTA 类 Bayh-Dole)
- 美国制造要求: 商业化产品须美国制造(Section 39)
- Narrative 差异化: CQ-CiM 固定硬件训 shaper;我们联合优化硬件 + shaper(见 §8.9.1)

### 待讨论(见 [[DoE Genesis 待讨论问题]])
- **Q1**: UNT 和公司的 RTL 具体分工(按层级 / 按成熟度 / 按 FPGA 平台切)
- **Q2**: Bayesian Optimization 的具体设计(搜索空间、目标函数、baseline) — **注意**: §8.9 已给出候选答案(hw_space 见 §8.9.3),仍需团队确认
- **Q3**: Phase I 9 个月 go/no-go 的具体量化指标 — **注意**: §8.9.7 已给出候选答案(Recall@10 相对 +2pp 或 energy −20%;BO ≤ 100 次;FPGA 预测误差 < 3%),仍需团队确认数字

### 未讨论但已知需要处理
- SAM.gov 注册状态(RFA 需要 UEI + EIN,未注册需 4 周以上;Phase I 截止 2026-04-28)
- UNT PI 职位是否 permanent / indefinitely extensible(lead PI 硬性要求)
- teaming agreement(公司 vs UNT 的 IP 分配,需在提交前签)
- ADC contractor 的正式绑定方式(key personnel / Letter of Collaboration / subcontract)
- Letter of Commitment(每个合作机构一封,放 Appendix 7)
- Appendix 6(Transparency of Foreign Connections,每个机构单独提交)
