
	3. 用 Bayesian Optimization 在 surrogate model 上快速找最优点
  4. 把最优架构参数给公司，用 RTL 实现在 FPGA 上
  5. 用 Firmware 驱动 FPGA，跑真实工作负载验证

  这就是"AI-driven co-design"的完整含义。

  ---
  现在这个图清楚了吗？你看完之后，觉得 UNT 那边做过的 NDP 工作——他们在这个栈里是处于哪个层级？

✻ Churned for 1m 37s

❯ 好，我们现在一层一层的来看，对于第一层：器件层，我们以RRAM作为例子，比如我们有2个电阻，一个存了1,一个存了0,那时不是就是说neurosim可以帮助 
  我们计算他们出现误差的概率？                                                                                                              

● 对，方向是对的，但有一个重要的细节需要修正。

  ---
  RRAM 存的不是精确值，是一个分布

  RRAM 存"1"和"0"实际上是两种电阻状态：

  "1" → 低阻态（LRS）：比如 10kΩ
  "0" → 高阻态（HRS）：比如 1MΩ

  问题：同样都写入"1"的 100 个 RRAM 单元，实际电阻不完全相同：

  理想值：      10kΩ
  实际值分布：  9.2kΩ, 10.8kΩ, 9.7kΩ, 11.3kΩ ...（有制造误差）

  图示：
          "0"的分布          "1"的分布
              ██                 ██
             ████               ████
            ██████             ██████
      ───────────────────────────────→ 电阻值
      1MΩ                    10kΩ

  只要两个分布不重叠，数字读取没问题（还是能区分 0 和 1）。

  ---
  但在 CIM 里，问题不是"读错位"

  这是关键区别：

  数字存储关心的问题：这个电阻是 0 还是 1？（二选一，错了就是 bit error）

  CIM关心的问题：这个电阻参与了电流求和，偏差多少影响最终的 MAC 结果精度？

  理想情况：G = 1/10kΩ = 0.0001 S
  实际情况：G = 1/9.2kΩ = 0.000109 S（偏高 9%）

  → 这个单元的乘法结果偏了 9%
  → 100 个单元的电流求和：误差会部分抵消，也会部分累积
  → 最终影响：推理精度从 75% 降到 72%（举例）

  所以 NeuroSim 在 Level 1 做的不是"计算 bit error 概率"，而是：

  ▎ 给定电导值的统计分布，计算整个神经网络的推理精度损失是多少。

  ---
  NeuroSim 具体怎么建模这件事

  Step 1: 输入器件参数
          - LRS 的均值和标准差（log-normal 分布）
          - HRS 的均值和标准差
          - 是否有 temporal drift（值随时间漂移）

  Step 2: 仿真时，每个 RRAM 单元从这个分布里随机采样一个实际电导值

  Step 3: 用这些"有噪声"的电导值做电流求和（MAC）

  Step 4: 跑完整个神经网络，得到最终分类精度

  Step 5: 重复多次（Monte Carlo），得到精度的分布

  ---
  还有一个更复杂的情况：多级存储（MLC）

  你说的存"0"和"1"是最简单的 1-bit/cell 情况。

  CIM 里为了存更多信息，常常用 Multi-Level Cell（MLC）：

  1 个 RRAM 单元存 2 bit：
  "00" → 1MΩ
  "01" → 333kΩ
  "10" → 100kΩ
  "11" → 33kΩ

  4 个电阻状态，分布必须更窄才能区分 → 误差问题更严重

  这就是为什么 Level 1 的器件特性会直接影响 Level 5 的推理精度——MLC 存的位数越多，对器件的精度要求越高，误差越难控制。

  ---
  理解了吗？下一层（Level 2 电路层）是：这些有误差的电流，ADC 如何把它们转成数字——这才是误差真正被"固定下来"的地方。要继续往下走吗？

✻ Sautéed for 44s

❯ 继续                                                                                                                                      

● Level 2：电路层——电流如何变成数字

  接着上面的例子。你的 RRAM 阵列做完 MAC，每列输出的是模拟电流，比如：

  列0的电流：0.000342 A（理想值应该是 0.000350 A，因为器件误差）
  列1的电流：0.000891 A
  列2的电流：0.000127 A
  ...

  这些是连续的模拟值，计算机没法直接用。Level 2 要解决三个问题：

  ---
  问题 1：输入端——怎么把数字 x[i] 变成模拟电压？

  神经网络的输入是数字（比如图片像素值 128、255、63...），但 RRAM 行线需要模拟电压。

  DAC（数字→模拟转换器） 做这件事：

  数字输入 x[i] = 200（8-bit）
          ↓ DAC
  模拟电压 V[i] = 1.56V（施加到行 i）

  DAC 精度同样有误差——8-bit DAC 把 0-255 映射到 0-3.3V，每一步是 0.013V，这个步进本身就是一种量化误差。

  ---
  问题 2：输出端——ADC 怎么把电流变成数字？

  列电流 → Sense Amplifier 先放大 → ADC 量化成数字

  ADC 的工作原理：把连续电流范围分成 2^N 个格子，看输入落在哪个格子里：

  4-bit ADC（16个格子）：
  电流范围 0 ~ 1mA，分成 16 格，每格 0.0625mA

  实际电流：0.342mA
  落在第 5 格 → 输出数字：0101
  真实值：   0.312mA（5×0.0625）

  误差：0.342 - 0.312 = 0.030mA  ← 量化误差，无法消除

  bit 数越少，格子越粗，误差越大：

  8-bit ADC：256个格子，每格 0.0039mA，误差小
  4-bit ADC：16个格子， 每格 0.0625mA，误差大
  2-bit ADC：4个格子，  每格 0.25mA，  误差非常大

  ---
  为什么 ADC 是瓶颈

  从面积和功耗来看（NeuroSim 论文数据）：

  一个 128×128 的 CIM 阵列：

  RRAM 单元本身的面积：  ~15%
  ADC（128列，每列一个）：~60-70%  ← 主导
  其他外围电路：          ~15-25%

  ADC 占了芯片面积的 60-70%，功耗同样。

  而且 ADC 精度和代价不是线性关系：

  4-bit ADC 的面积：  X
  6-bit ADC 的面积：  4X
  8-bit ADC 的面积：  16X
  （每增加 1 bit，面积大约翻 4 倍）

  这就是为什么 NeuroSim 论文说最优点在 5-7 bit——再高精度，ADC 代价超过收益。

  ---
  Level 2 的完整数据流

  数字输入 x[i]
      ↓ DAC（数字→模拟）
  模拟电压 V[i] 施加到 RRAM 行线
      ↓ RRAM 阵列（V×G = I，列电流求和）
  模拟电流 I_col[j]（含器件误差，来自 Level 1）
      ↓ Sense Amplifier（放大）
      ↓ ADC（模拟→数字，引入量化误差）
  数字输出 y[j]（含两层误差：器件误差 + 量化误差）
      ↓ 送往 Level 3

  ---
  误差在 Level 2 被"固定"的含义

  Level 1 的器件误差是连续的、随机的（服从分布）。

  Level 2 的 ADC 把所有误差固定成离散的数字——不管电流是 0.342mA 还是 0.344mA，ADC 精度不够时两者输出同一个数字。

  所以 ADC 精度决定了：
  - 你能"看见"多细的误差
  - Level 1 的器件精度要求是否有意义

  ▎ 如果 ADC 只有 4-bit，那 Level 1 的 RRAM 电导精度再高也没用——ADC 的量化粒度比器件误差还粗。

  这就是第一个 co-design 依赖：器件精度（Level 1）必须和 ADC 精度（Level 2）匹配。

  ---
  Level 2 清楚了吗？Level 3 是：多个这样的阵列拼在一起，怎么组织成一个可用的系统——这里才是你们 RTL 背景真正发挥作用的地方。继续？

✻ Crunched for 37s

❯ 所以你的意思是neurosim只建模了器件的精度,而ADC的精度需要我们自己来做?                                                                     

● 不，这是我之前说得不够准确造成的误解。让我更正：

  ---
  NeuroSim 同时建模了 Level 1 和 Level 2

  从论文里可以看到，NeuroSim V1.5 的仿真流程是：

  用户输入参数：
  ├── 器件参数（Level 1）：RRAM 电导分布均值/方差、drift 速率...
  └── 电路参数（Level 2）：ADC 精度（1-8 bit）、DAC 精度、阵列大小...

  NeuroSim 内部：
  ├── 从器件分布采样实际电导值
  ├── 模拟 DAC 量化误差
  ├── 模拟电流求和（MAC）
  ├── 模拟 ADC 量化误差
  └── 输出：推理精度 + TOPS/W + 面积估算

  所以 NeuroSim 是一个从器件到系统的完整仿真工具，Level 1 和 Level 2 它都覆盖了。

  ---
  那 ADC contractor 的价值在哪里

  NeuroSim 的 ADC 建模是行为级近似——它知道"6-bit ADC 会有多少量化误差"，但它不知道：

  NeuroSim 知道：          ADC contractor 知道：
  "6-bit ADC 误差是 X"    "真实 6-bit ADC 在这个工艺节点
                            下，实际测量误差是 Y，
                            而且在高温下会变成 Z"

  他的价值是提供真实测量数据来校准 NeuroSim 的参数，让仿真结果更可信，而不是替代 NeuroSim 做 ADC 建模。

  ---
  修正后的层级对应关系

  NeuroSim    → 同时覆盖 Level 1（器件）和 Level 2（电路）的行为仿真
  ADC contractor → 提供真实硅片数据，校准 NeuroSim 的参数
  公司 RTL    → Level 3（架构层），FPGA 实现
  公司 Firmware → Level 4（软件栈）

  ---
  现在继续 Level 3？

❯ 所以这个精度问题和UNT的storage reliability关系不大?                                                                                       

● 这是一个很好的质疑。诚实的回答是：关系有，但比较间接。

  ---
  精度问题 vs. Storage Reliability：逐条对照

  ┌────────────────────────────────────────────────┬─────────────────────────────────────┐
  │             CIM 的精度/可靠性问题              │          UNT 背景的相关性           │
  ├────────────────────────────────────────────────┼─────────────────────────────────────┤
  │ 制造时的器件变异（device-to-device variation） │ ❌ 无关，这是芯片制造问题           │
  ├────────────────────────────────────────────────┼─────────────────────────────────────┤
  │ ADC 量化误差                                   │ ❌ 无关，纯电路设计                 │
  ├────────────────────────────────────────────────┼─────────────────────────────────────┤
  │ RRAM/PCM 写入耐久性（endurance）               │ ✅ 有关：Flash 耐久性机制相同       │
  ├────────────────────────────────────────────────┼─────────────────────────────────────┤
  │ NVM 数据保持（retention drift）                │ ✅ 有关：UNT 研究过 Flash retention │
  ├────────────────────────────────────────────────┼─────────────────────────────────────┤
  │ 温度对电阻值的影响                             │ △ 间接：UNT 有 Flash 环境因素研究   │
  ├────────────────────────────────────────────────┼─────────────────────────────────────┤
  │ 推理精度随时间的下降                           │ △ 间接：方法论可以迁移              │
  └────────────────────────────────────────────────┴─────────────────────────────────────┘

  ---
  真正有直接连接的地方

  UNT 发表过：
  - "Impact of Environmental Factors on Flash Storage Performance"
  - "A Machine Learning based Disk Health Monitoring"

  CIM 里对应的问题：
  - RRAM/Flash-based CIM 的权重值会随温度、写入次数发生漂移 → 推理精度下降
  - 这个物理机制和 Flash 存储的退化是同一套物理，只是后果不同

  Flash 存储退化 → bit 翻转    → 数据错误
  Flash CIM 退化 → 电导漂移   → MAC 结果偏差 → 推理精度下降

  UNT 用 ML 预测磁盘故障的方法论，可以迁移到预测 CIM 精度退化。

  ---
  但你的怀疑是对的

  UNT 背景里更直接的价值其实不在 reliability，而在：

  NDP 工作（Near-Data Processing）
      → 这才是和 CIM 软件栈最直接相关的背景
      → 数据放置、调度、host-device 接口
      → 和 Level 3/4 直接对应

  Storage reliability 是可以讲的故事，但不是最强的连接点。

  ---
  这对 Proposal 意味着什么

  你们现在有两条可以走的叙事路线：

  路线 A（reliability 为主）：AI-driven reliability-aware CIM co-design
  - UNT 的 NVM 退化知识 + ML 预测方法 → 预测 CIM 精度退化
  - 相对小众，竞争少，但 DoE 认可度需要验证

  路线 B（软件栈/NDP 为主）：AI-driven hardware-software co-design for CIM
  - UNT 的 NDP + 系统背景 → CIM 的 compiler/mapping
  - 公司 RTL + Firmware → 硬件实现和集成
  - 更直接对应 Focus Area C 的原文

  这两条路线，哪个更接近你们实际打算做的事？

✻ Sautéed for 39s

❯ UNT的NDP是什么论文体现出来的?                                                                                                             

● 从你之前提供的论文列表里，有两篇：

  ---
  主要的 NDP 论文：

  ▎ "A storage computing architecture with multiple NDP devices for accelerating compaction performance in LSM-tree based KV stores"
  ▎ — H Sun, Q Wang, YL Yue, Y Zhao, S Fu — Journal of Systems Architecture, 2022

  相关的 Active Storage 论文：

  ▎ "ACTOR: active cloud storage with energy-efficient on-drive data processing"
  ▎ — Z Qiao, S Liang, N Damera, S Fu, H Chen, M Lang — 2018 Big Data

  ---
  这两篇论文实际做的是什么

  需要说清楚，这两篇研究的 NDP 是系统软件层面，不是硬件设计：

  他们研究的问题：
  "LSM-tree 的 compaction 操作很耗 CPU，
   能不能把这个计算卸载到存储设备旁边的处理器上，
   减少数据从 SSD 搬到 CPU 的开销？"

  他们做的事：
  - 如何把 compaction 任务分配给 NDP 设备
  - host 和 NDP 设备之间的接口和通信
  - 系统性能和能耗评估

  他们没做的事：NDP 设备内部的硬件设计。

  ---
  和 CIM 的连接：真实程度评估

  NDP（UNT 做的）         CIM（你们要做的）
  ─────────────────────   ─────────────────────
  把计算移近存储           把计算放进存储
  系统软件层面              硬件+软件层面
  host-device 接口设计      compiler-hardware 接口
  workload 分配策略         weight mapping 策略
  性能/能耗建模             TOPS/W 优化

  真实的连接：系统思维和问题框架是相通的——都在解决"减少数据搬运"这个根本问题。

  不能夸大的地方：UNT 没有做过 CIM 阵列、没有做过 compiler for CIM、没有做过 RTL 级别的 hardware-software 集成。

  ---
  这对你们的意义

  你们现在掌握的全部信息已经足够做一个判断了。我来问你：

  UNT 的教授（S. Fu）本人，他知道你们在考虑申报这个方向吗？他自己觉得他的团队在这个项目里能贡献什么？

  这个问题的答案比我们在这里分析重要——他是实际要写 narrative 和执行项目的人。

✻ Worked for 45s

❯ 他知道, 其实他做过一个rtl级别的NDP,只是是关于区块链的 @../doe-genesis/zkpu.pdf                                                            
  ⎿  Read ../doe-genesis/zkpu.pdf (1.6MB)

  Read 1 file (ctrl+o to expand)

● 读完了。这篇论文比我预期的更有价值。让我直接说清楚它揭示了什么。

  ---
  ZKPU 实际证明了什么

  这不只是"做过区块链相关的 RTL"——它是一个完整的硬件软件协同设计的实证：

  ┌───────────┬────────────────────────────────────────────────────────────────────────────────────┐
  │   能力    │                                   ZKPU 里的体现                                    │
  ├───────────┼────────────────────────────────────────────────────────────────────────────────────┤
  │ RTL 设计  │ 自定义 MSM Core，4 级流水线，hazard-aware scheduler，374-bit 乘法器映射到 FPGA DSP │
  ├───────────┼────────────────────────────────────────────────────────────────────────────────────┤
  │ FPGA 原型 │ Xilinx VCU118，100MHz 运行，真实 benchmark                                         │
  ├───────────┼────────────────────────────────────────────────────────────────────────────────────┤
  │ Firmware  │ RISC-V SoC 上运行，控制 DMA、寄存器配置、计算调度                                  │
  ├───────────┼────────────────────────────────────────────────────────────────────────────────────┤
  │ 驱动/接口 │ Python driver 封装 Linux nvme-cli，标准 NVMe 协议通信                              │
  ├───────────┼────────────────────────────────────────────────────────────────────────────────────┤
  │ Co-design │ 硬件（MSM Core）+ Firmware（RISC-V）+ 接口（NVMe）三层联动                         │
  └───────────┴────────────────────────────────────────────────────────────────────────────────────┘

  这和 Focus Area C 要的能力直接对应——他们做过真实的 hardware-software integration，不是纸上谈兵。

  ---
  和 CIM 的连接：更直接的一点

  论文 Discussion 里有一句话：

  ▎ "A promising direction is the integration of non-volatile flash memories directly onto the MSM accelerator chip. This would enable
  ▎ persistent, high-capacity storage of precomputed elliptic curve points..."

  他们自己已经在想：把 NVM 集成进加速器芯片。这和 CIM 的核心思路——把计算放进存储里——是同一个方向的延伸。

  ---
  但需要诚实面对的缺口

  ZKPU 做的计算是整数模运算（椭圆曲线上的点乘），CIM 做的是模拟电流求和（MAC）。两者的硬件性质完全不同：

  ZKPU：纯数字，374-bit 整数，确定性计算
  CIM： 模拟+数字混合，有噪声，概率性精度

  UNT 有 RTL 能力，但没有模拟电路经验。这意味着：
  - FPGA 上实现 CIM 的数字近似部分 → UNT 能做
  - 真实 CIM 阵列的模拟行为建模 → 需要 NeuroSim（软件）或 ADC contractor（硬件）

  ---
  现在团队图景清晰了

  UNT（S. Fu 团队）：
    - RTL + FPGA 原型能力（ZKPU 证明）✅
    - NVMe / 存储接口专长 ✅
    - ML for 系统优化（disk health）✅
    - 没有模拟电路经验 ❌
    - 没有 CIM 阵列设计经验 ❌

  公司：
    - Digital design + firmware ✅
    - ADC contractor（外围，不可控）△

  缺口：
    - CIM 模拟行为 → NeuroSim 填补（软件）
    - 真实器件参数 → ADC contractor 填补（如果能拉进来）
    - National Lab → Phase II 才需要

  ---
  现在你对自己团队的真实能力有了清晰的图景。

  一个问题：你们公司的 digital design 和 UNT 的 RTL 能力，在 Phase I 里打算怎么分工？两边都能做 RTL，这是资源重叠还是互补？

✻ Cogitated for 1m 5s
────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
           Claude Code v2.1.104
 ▐▛███▜▌   Sonnet 4.6
▝▜█████▛▘  Claude API
  ▘▘ ▝▝    ~/…/sds-obsidian

❯ 现在我准备开始创作笔记,你知道我们协同合作的准则吗                                                                                         
  ⎿  Please run /login · API Error: 403 {"error":{"type":"forbidden","message":"Request not allowed"}}

❯ /login                                                                                                                                    
  ⎿  Login successful

❯ 现在我准备开始创作笔记,你知道我们协同合作的准则吗                                                                                         

● 让我先阅读这些准则文件。

  Searched for 7 patterns, read 3 files (ctrl+o to expand)

● 已读完全部三份文档。以下是我们协作的核心准则：

  ---
  我对准则的理解

  最高原则：不要把理解外包给 AI

  写不出来的地方 = 你还没想清楚的地方。AI 的价值是帮你发现卡点,不是帮你绕过卡点。

  分工边界

  我可以做：
  - 从材料里抽取事实、填 template properties
  - 格式规整（日期、tag 复数、link 语法）
  - 建议候选 [[internal links]]
  - 查重、建议合并
  - 向你提问帮你想清楚（苏格拉底式）

  我不可以做：
  - 写 journal、写 evergreen 核心观点
  - 做 fractal review
  - 决定碎片是否升级成 evergreen
  - 打 1–7 rating
  - 一口气给出 20 个空文件 checklist

  AI 产物的去处

  - 长文档 → Sources/，加 (AI draft) 后缀，不进 root
  - root 里的内容必须是你通读并用自己的话改写过的

  文件组织

  - 避免文件夹，靠 categories/tags/internal links 组织
  - root 只放你写的 / 直接关于你的内容
  - 大量使用 [[internal links]]，包括未解析的

  ---
  准则清楚了。你准备创作什么类型的笔记？我会根据分工来协助你。

❯ 好,现在我在准备DoE Genesis项目的申报材料,DoE的项目申报说明材料在 @../doe-genesis/DE-FOA-0003612.pdf                                       
  ,是一个很长的材料,我们现在准备申报的项目是这一章节:9 - Recentering Microelectronics in America                                            
  Participating Offices: Office of Science-Basic Energy Sciences (SC-BES); SC-                                                              
  Advanced Scientific Computing Research (SC-ASCR); Office of Critical Minerals and Energy                                                  
  Innovation-Advanced Materials and Manufacturing Technologies (CMEI-AMMTO); SC-High                                                        
  Energy Physics (SC-HEP); SC-Fusion Energy Sciences (SC-FES)                                                                               
  Challenge: Microelectronics powers all aspects of our lives, including AI, but America                                                    
  faces intense global competition in critical microelectronics applications, including ultra-energy-                                       
  efficient semiconductors for AI computing, power electronics, and communication networks.                                                 
  Microelectronics faces a tremendous scientific and technological challenge: designing and                                                 
  engineering the next generation of Beyond Moore microelectronic devices and platforms that                                                
  push the boundaries of miniaturization, processing speed, power consumption, thermal                                                      
  management, and operations environment.                                                                                                   
  AI Solution: An AI-driven full-stack co-design ecosystem will enable faster innovation                                                    
  cycles, de-risk new ultra-efficient manufacturing processes and component designs, andaccelerate materials and manufacturing R&D, thereby 
   leapfrogging foreign semiconductor                                                                                                       
  technology. Frontier AI coupled with heterogenous and multiscale data that is accessible via                                              
  federated learning techniques will accelerate microelectronics research by revealing the critical                                         
  relationships and tradeoffs between materials, devices, and workflows.                                                                    
  Justification: For decades, DOE has been at the leading edge of microelectronics                                                          
  research, both as a consumer and as an engine of scientific innovation with expertise in advanced                                         
  materials, nanofabrication, and quantum-related technologies such as cryogenics, enabling many                                            
  of the technological breakthroughs adopted by industry.                                                                                   
  National Impact: Microelectronics continues to be at the heart of technological                                                           
  innovation, and every American will benefit from recentering leadership of the industry in the                                            
  U.S. This effort will ensure sustained U.S. leadership in the global semiconductor landscape,                                             
  enabling the rapid growth of domestic data centers, advancing beyond Moore's law for AI                                                   
  computing and national security applications, and securing other technological advantages—such                                            
  as global leadership in 6G communication networks essential for economic prosperity and                                                   
  national security.中的这2个章节: C. AI-Driven Architecture Design (ASCR)                                                                  
  Develop and apply AI-based methodologies to model, prototype, integrate                                                                   
  hardware and software development in the design of next-generation computing                                                              
  architectures, enabling optimization of complex hardware/software interactions, multi-                                                    
  scale systems modeling, and identification of highly efficient, application-specific                                                      
  computing architectures.                                                                                                                  
  D. 3D non-volatile compute-in-memory technology (ASCR)                                                                                    
  Utilize AI-driven codesign to revolutionize research, development, and                                                                    
  prototyping on emerging technologies and materials and enable back-end-of-line                                                            
  integration of 3D non-volatile memory for electronic, optoelectronic, or photonic                                                         
  computing applications., 即我们准备用AI来AI-based methodologies to model, prototype, integrate hardware and software                      
  development,然后我们的目标产品是Non-Volatile CIM, 在进行深入创作CIM相关的笔记之前我想要先对DoE的申报材料进行一个深入的探索,以了解我需要准 
  备的材料中需要的各个方面,我们需要做什么,我们的资质要求等等. 因此我想要先创建一篇关于DoE申报本身的笔记. 你觉得我们可以如何协作?            
  ⎿  Referenced PDF ../doe-genesis/DE-FOA-0003612.pdf (148 pages)

● 根据准则，我们的分工应该是：

  我来做： 读 PDF，抽取事实性信息（截止日期、资质要求、需要提交哪些材料、预算限制、评审标准等），填 template properties，提问帮你想清楚

  你来做： 写笔记的核心观点和判断——"我们有哪些资质符合"、"我们的策略是什么"、"哪些要求是风险点"

  ---
  建议先让我读 PDF 的关键章节，然后我整理出一份事实清单（申报要求、资质、材料清单、时间线），你在此基础上创作笔记。这份事实清单会进
  Sources/，你的笔记进 root。

  这样可以吗？我现在开始读 PDF。

  Read 1 file (ctrl+o to expand)

● 好，基本框架已清楚。让我继续读关键章节。

  Read 1 file (ctrl+o to expand)

● 我需要找到 Challenge 9 的具体章节。让我跳到相关页面。

  Read 1 file (ctrl+o to expand)

● Challenge 9 应该在更早的页面。让我查找。

  Read 1 file (ctrl+o to expand)

● 找到了 Challenge 9 的完整内容（PDF 第 30-32 页）。现在读申报材料格式要求。

  Read 1 file (ctrl+o to expand)

● 最后读评审标准。

  Read 1 file (ctrl+o to expand)

● 我已经读完了所有关键章节。现在把事实清单整理成 Sources/ 文档供你参考。

● Write(Sources/DoE Genesis Mission RFA DE-FOA-0003612 事实清单 (AI draft).md)
  ⎿  Wrote 236 lines to Sources/DoE Genesis Mission RFA DE-FOA-0003612 事实清单 (AI draft).md
      1 ---
      2 created: 2026-04-12
      3 source: DE-FOA-0003612.pdf
      4 prompt: 读取 PDF 全文，抽取 Challenge 9 (C、D focus areas)、资质要求、申报材料清单、评审标准的事实性信息
      5 tags:
      6   - doe-genesis
      7   - microelectronics
      8   - grant
      9 ---
     … +226 lines (ctrl+o to expand)

● 事实清单已存入 Sources/DoE Genesis Mission RFA DE-FOA-0003612 事实清单 (AI draft).md。

  ---
  几个关键事实先说清楚，有几处值得你在写笔记时重点思考：

  ⚠️  最紧迫的风险点

  1. 截止日期：2026-04-28，距今只有 16 天。SAM.gov 注册需要至少 4 周——你们注册了吗？
  2. Phase I 只能申报单一 focus area。C（AI-Driven Architecture Design）和 D（3D NVM CIM）如果都想申报，需要两个独立申请，各自要有不同的
  lead institution（或同一机构以不同 PI lead）。

  团队组成硬性要求

  Phase I 必须有来自以下至少 2 类的合作机构：
  - DOE/NNSA National Lab 或 SC User Facility
  - 工业界
  - 高校/非营利

  你们目前的团队覆盖了哪几类？

  ---
  现在到你了。有几个问题帮你想清楚笔记的核心：

  1. 你们机构的身份属于哪一类（Lab / Industry / IHE）？你们是准备作为 lead 还是参与方？
  2. C 和 D 两个 focus area，你们打算主攻哪个？还是两个都申请？
  3. 你们目前有没有现成的合作伙伴（特别是 DOE National Lab 那一侧）？

  这几个问题的答案会直接决定笔记里"我们的策略"和"风险点"怎么写。

✻ Brewed for 3m 11s

❯ 1. 我们是一个公司,但是我们同时和University of North Texas 有合作,我们应该是2个lead的其中1个 2. 如果只能有1个focus                         
  area,那么我们准备做C吧,但是我觉得我们可以主做CIM的hardware and software development in the design of next-generation computing            
  architectures, 因为确实CIM是 "next-generation computing architectures",我们做的又主要是软硬结合的部分 3. 我们没有national                 
  lab,但是有UNT和我们公司                                                                                                                   

● 好，根据你们的情况，我对照资质要求做了分析，有几个关键点需要你判断：

  ---
  事实对照

  Phase I 团队组成：

  ┌───────────────────────────────────────────────┬────────────────────┬─────────┐
  │                     类别                      │        要求        │  你们   │
  ├───────────────────────────────────────────────┼────────────────────┼─────────┤
  │ (1) DOE/NNSA National Lab 或 SC User Facility │ 至少 2 类中的 1 类 │ ❌ 没有 │
  ├───────────────────────────────────────────────┼────────────────────┼─────────┤
  │ (2) Industry                                  │ ✅ 你们公司        │         │
  ├───────────────────────────────────────────────┼────────────────────┼─────────┤
  │ (3) IHE / Non-profit                          │ ✅ UNT             │         │
  └───────────────────────────────────────────────┴────────────────────┴─────────┘

  Phase I 要求来自至少 2 类 → 你们有 (2)+(3)，勉强达标。

  但 Phase II 有更严格要求：必须各有至少 1 个来自类别 (1) 和 (2)。 也就是说，Phase II 必须有 National Lab。你们现在没有，这是一个战略缺口。

  ---
  需要你判断的关键问题

  1. National Lab 的问题

  Phase I 可以没有，但如果 Phase I 获奖后要申 Phase II，就必须找到 National Lab 合作。你们是：
  - 打算 Phase I 先进去，再去找 Lab 合作？
  - 还是现在就找 Lab 加入，虽然更复杂但 Phase II 路更顺？

  这两个策略风险不同，只有你能判断哪个更现实。

  2. "2个lead"的结构问题

  DOE 的 collaborative application 机制是：每个机构单独提交一份申请，但大家用完全相同的 narrative。"Lead institution"
  只有一个，负责协调，只有 lead 提交 LOI。你们和 UNT 谁是 lead？这会影响 PI 挂靠在哪个机构，以及谁承担主要行政责任。

  3. 成本分担

  你们是营利性公司，R&D 活动强制 ≥20% cost share。比如申请 $600K，公司自己要出 $120K。UNT 作为学术机构不要求 cost share。这笔钱预算了吗？

  4. CIM 放在 C 里的定位

  你们的角度是：CIM 是 next-generation computing architecture，你们做的是软硬结合的 co-design。这个框架是合理的——Focus Area C 明确说
  "enabling optimization of complex hardware/software interactions"，CIM 的 in-memory computing 本质上就是打破冯·诺依曼瓶颈的硬件架构创新 +
  配套软件栈。

  不过评审 Criterion 1 会问："AI 的优势体现在哪里？" 你们的 AI 不只是研究对象（CIM 加速 AI），更要说清楚 AI 如何驱动 CIM 的 design/codesign
  过程本身。这个逻辑链你们想清楚了吗？

✻ Brewed for 42s

❯ 1. phase1先进去吧 2. UNT是lead 3. 如果UNT是lead我们依然要分担吗? 4.                                                                       
  这个逻辑链我们清楚,事实上我们就是要去做CIM的"软硬结合"这个部分而不是底层                                                                  

● 关于第 3 个问题，有一个重要的事实需要澄清：

  ---
  成本分担：即使不是 lead，公司依然要分担

  RFA 原文明确写道：

  ▎ *"For-profit entities, whether prime recipients (lead organizations) or subrecipients (team members), are required to provide not less
  ▎ than 20% cost share..."*

  也就是说，不论你们是 lead 还是 subrecipient，公司那部分预算必须自己出 20%。

  另外还有第二个约束：DOE 对所有工业合作伙伴的资助合计不超过总预算的 20%。

  举个例子，如果总申请额是 $600K：
  - DOE 给公司的钱上限是 $120K（总预算的 20%）
  - 公司在此之上还需要自己配 20% cost share（约 $24K）
  - UNT 拿剩余的 $480K，不需要 cost share

  这两个约束叠加，意味着公司在整个项目里实际承担的工作量/预算比例不能太大，否则资金结构会很难看。

  ---
  关于第 4 点，追问一个细节

  你们做的是 CIM 的"软硬结合"——我理解是 CIM 架构上的 hardware/software co-design，不做底层器件物理。

  评审会问的关键问题是：AI 在你们的 co-design 流程里扮演什么具体角色？

  比如：
  - AI 用来做 design space exploration（搜索最优架构参数）？
  - AI 用来建 CIM 阵列的 behavioral model / surrogate model？
  - AI 用来优化 compiler 或 mapping 把算法部署到 CIM 硬件？
  - 还是以上几个的组合？

  你们的 AI 切入点是哪个？这个答案会直接决定 Project Narrative 的核心论点。

❯ 我先问个问题,公司既然需要出钱,那么最终产品的归属权是如何判定的?我需要去说服公司,公司必须要有好处才会愿意参与                              

● 这是一个非常关键的问题，我需要诚实说明我的知识边界：

  我有把握的部分（联邦资助的通用规则）：

  美国联邦资助适用 Bayh-Dole Act。核心原则：

  - 受资助方可以保留发明的所有权（包括 subrecipient 公司）——不需要把 IP 交给 DOE
  - DOE 获得一个免版税、非排他性的政府使用许可（即 DOE 可以自用，但不能商业授权给第三方）
  - DOE 拥有 march-in rights：如果公司没有在合理时间内商业化该发明，DOE 有权要求公司强制授权给他人
  - 商业化时有美国境内制造优先要求

  对公司的实际含义：IP 归公司，DOE 只拿政府用途的免费许可。 商业产品可以卖。

  ---
  我不确定的部分，需要你去查：

  1. 这份 RFA 的 Section VIII/IX 里有具体的 IP 条款，我还没读过，可能有针对 Genesis Mission 的特殊规定
  2. UNT（lead）和公司之间的 IP 如何分割——这不是 DOE 决定的，而是你们在提交前签的 teaming agreement
  里自己谈判的。谁做的发明归谁，或者协议里约定共有，都可以
  3. 这份 RFA 提到了两种资助机制（标准 grant 和 OTA），IP 规则可能略有不同

  ---
  我的建议：

  在说服公司之前，有两件事要做：

  4. 让我读一下 RFA 第 VIII/IX 节的 IP 相关条款，确认没有特殊限制
  5. 这个问题最终需要一个熟悉联邦资助 IP 的律师来给公司出具意见——这不是我能代替的

  要我现在读 Section VIII 的内容吗？

✻ Cooked for 36s

❯ 可以                                                                                                                                      

  Read 1 file (ctrl+o to expand)

● 找到了 IP 条款的位置，在 Section IX.C 的第 38 条 "Title to Subject Inventions"。让我读那个部分。

  Read 1 file (ctrl+o to expand)

● 还没找到第 38 条，让我继续读。

  Read 1 file (ctrl+o to expand)

● 找到了。关键条款在第 37、34、39 条。让我把 IP 相关内容补充到 Sources 文档，然后给你清晰的摘要。

  Read 1 file (ctrl+o to expand)

● Update(Sources/DoE Genesis Mission RFA DE-FOA-0003612 事实清单 (AI draft).md)
  ⎿  Added 42 lines
      234  - 如未注册，需至少提前 **4 周**开始
      235  - 通过 **Grants.gov** 提交（81.049）
      236  - **不接受** FedConnect.net 或 PAMS 提交
      237 +                                                                                                                          
      238 +---                                                                                                                       
      239 +                                                                                                                          
      240 +## IP（知识产权）条款（Section 34、37、39）                                                                               
      241 +                                                                                                                          
      242 +### 奖励机制类型（重要前提）                                                                                              
      243 +本 RFA 使用 **OTA（Other Transaction Agreement）**，不是标准 grant。                                                      
      244 +OTA 的 IP 条款是**谈判确定的**，不是 Bayh-Dole 自动适用，但 DOE 明确说会使用"similar to Bayh-Dole"的条款。                
      245 +                                                                                                                          
      246 +### Section 37：发明所有权（Title to Subject Inventions）                                                                 
      247 +> "DOE intends to release fast-track OT agreements using provisions similar to 37 C.F.R. § 401.14 and 35 U.S.C. § 200 et s
          +eq. **allowing recipients to elect to retain title** to their subject inventions. This RFA uses DOE's OTA to negotiate int
          +ellectual property rights."                                                                                               
      248 +                                                                                                                          
      249 +要点：                                                                                                                    
      250 +- **受资助方（包括 subrecipient 公司）可以选择保留发明所有权**                                                            
      251 +- DOE 获得政府使用的免版税、非排他性许可                                                                                  
      252 +- 具体条款在 award negotiation 阶段谈判确定                                                                               
      253 +                                                                                                                          
      254 +### Section 39：美国竞争力条款（U.S. Competitiveness）                                                                    
      255 +- 受资助方必须同意：任何体现该发明的产品，**必须在美国境内制造**                                                          
      256 +- 例外：可向 DOE 证明在美制造"商业上不可行"时可申请豁免                                                                   
      257 +                                                                                                                          
      258 +### Section 34：数据权利（Rights in Data）                                                                                
      259 +| 数据类型 | 定义 | DOE 权利 |                                                                                            
      260 +|---------|------|---------|                                                                                              
      261 +| **Limited Rights Data** | 用私人资金开发的专有数据（商业秘密、保密信息） | 只能审查，不能强制交付或公开 |               
      262 +| **Unlimited Rights Data** | 用 award 资金首次产生的数据 | 可使用、公开、复制、分发，任何目的 |                          
      263 +| **Protected Data** | award 资金产生、但若来自私方则属保密的技术/商业数据 | 可申请保护，公开豁免最多 5 年 |              
      264 +| **Patentable Information** | 可申请专利的信息 | 可在申请专利前暂缓公开 |                                                
      265 +| **软件/版权** | 受资助方产生的软件 | 受资助方可主张版权；DOE 获免版税、不可撤销的全球非排他性许可 |                     
      266 +                                                                                                                          
      267 +### 机构间 IP 分配（公司 vs. UNT）                                                                                        
      268 +- DOE **不决定**公司与 UNT 之间的 IP 分配                                                                                 
      269 +- 由双方在提交前签署的 **teaming agreement（团队协议）** 自行约定                                                         
      270 +- RFA 明确指出非正式联合体（unincorporated consortia）的协议应包含：                                                      
      271 +  > "Provisions for ownership and rights in intellectual property developed previously or under the agreement"            
      272 +                                                                                                                          
      273 +### 对公司的实际含义（事实层面）                                                                                          
      274 +1. 公司带入项目的**已有 IP（pre-existing IP）**：属于 Limited Rights Data，受保护，DOE 无权强制获取                       
      275 +2. 项目中**新产生的发明**：公司可选择保留所有权，DOE 拿政府使用许可                                                       
      276 +3. 新产生的**软件**：公司可主张版权，DOE 拿非排他性许可                                                                   
      277 +4. **美国制造要求**：商业化产品须在美制造（重要约束）                                                                     
      278 +5. **公司与 UNT 的 IP 分割**：teaming agreement 中谈判，与 DOE 无关                                                       

● Sources 文档已更新。以下是给你说服公司用的关键事实摘要：

  ---
  IP 归属：事实层面的答案

  好消息：公司可以保留发明所有权。

  具体机制：
  - 这是 OTA（Other Transaction Agreement），IP 条款是谈判确定的，但 DOE 明确会按类 Bayh-Dole 规则执行
  - 公司作为 subrecipient，可以选择保留项目中新产生发明的所有权
  - DOE 只拿一个政府使用的免版税许可，不参与商业收益
  - 公司带入的已有 IP 完全受保护（Limited Rights Data）

  一个重要约束：
  - 基于该发明商业化的产品，必须在美国境内制造（有例外申请路径）

  公司与 UNT 之间的 IP 怎么分：
  - 这完全由你们双方在 teaming agreement 里自己谈，DOE 不介入
  - 这是说服公司的关键谈判空间——你们可以在 teaming agreement 里约定公司保留核心 IP，UNT 只有学术发表权

  ---
  有一点我需要明确说：这是 OTA 而非标准 grant，最终 IP 条款在 award negotiation 阶段才最终确定。如果公司需要在参与前获得 IP
  保障的法律确定性，在提交申请前需要咨询熟悉 DOE OTA 的律师。

  现在你对全局的了解已经足够了。你准备开始写申报笔记了吗？

✻ Worked for 1m 49s

❯ 你刚刚追问了我一个问题我还没有回答,这是你的问题: 关于第 4 点，追问一个细节                                                                
                                                                                                                                            
    你们做的是 CIM 的"软硬结合"——我理解是 CIM 架构上的 hardware/software co-design，不做底层器件物理。                                      
                                                                                                                                            
    评审会问的关键问题是：AI 在你们的 co-design 流程里扮演什么具体角色？                                                                    
                                                                                                                                            
    比如：                                                                                                                                  
    - AI 用来做 design space exploration（搜索最优架构参数）？                                                                              
    - AI 用来建 CIM 阵列的 behavioral model / surrogate model？                                                                             
    - AI 用来优化 compiler 或 mapping 把算法部署到 CIM 硬件？                                                                               
    - 还是以上几个的组合？                                                                                                                  
                                                                                                                                            
    你们的 AI 切入点是哪个？这个答案会直接决定 Project Narrative 的核心论点。                                                               
                                                                                                                                            
  这是我的回答: 我现在对CIM的整体流程认识还是不足,我感觉我很难回答你说的这些问题,但是我觉得我可以给你提供一个我们的背景介绍:我们这个公司之  
  前做过电池,但是也有会ADC(analog to digital)的人和做存储方向digital digital design和firmware的人(主要是NVMe SSD),学校的背景则是对storage   
  reliability有关方向,论文发表有: Characterizing disk health degradation and proactively protecting against disk failures for reliable      
  storage systems                                                                                                                           
  S Huang, S Liang, S Fu, W Shi, D Tiwari, H Chen                                                                                           
  2019 IEEE International Conference on Autonomic Computing (ICAC), 157-166; Parallel erasure coding: exploring task parallelism in erasure 
   coding for enhanced bandwidth and energy efficiency                                                                                      
  H Chen, S Fu                                                                                                                              
  2016 IEEE International Conference on Networking, Architecture and Storage …A storage computing architecture with multiple NDP devices    
  for accelerating compaction performance in LSM-tree based KV stores                                                                       
  H Sun, Q Wang, YL Yue, Y Zhao, S Fu                                                                                                       
  Journal of Systems Architecture 130, 102681                                                                                               
  8    2022                                                                                                                                 
  Characterizing and modeling reliability of declustered raid for HPC storage systems                                                       
  Z Qiao, S Liang, S Fu, HB Chen, B Settlemyer                                                                                              
  2019 49th Annual IEEE/IFIP International Conference on Dependable Systems …                                                               
  8    2019                                                                                                                                 
  Incorporate proactive data protection in ZFS towards reliable storage systems                                                             
  Z Qiao, J Hochstetler, S Liang, S Fu, H Chen, B Settlemyer                                                                                
  2018 IEEE 16th Intl Conf on Dependable, Autonomic and Secure Computing, 16th …                                                            
  8    2018                                                                                                                                 
  Event block identification and analysis for effective anomaly detection to build reliable HPC systems                                     
  Z Li, M Davidson, S Fu, S Blanchard, M Lang                                                                                               
  2018 IEEE 20th International Conference on High Performance Computing and …                                                               
  8    2018                                                                                                                                 
  PASSI: A Parallel, Reliable and Scalable Storage Software Infrastructure for active storage system and I/O environments.                  
  H Chen, S Fu                                                                                                                              
  IPCCC, 1-8ACTOR: active cloud storage with energy-efficient on-drive data processing                                                      
  Z Qiao, S Liang, N Damera, S Fu, H Chen, M Lang                                                                                           
  2018 IEEE International Conference on Big Data (Big Data), 3350-3358                                                                      
  5    2018                                                                                                                                 
  Improving coding performance and energy efficiency of erasure coding process for storage systems-a parallel and scalable approach         
  HB Chen, S Fu                                                                                                                             
  2016 IEEE 9th International Conference on Cloud Computing (CLOUD), 933-936                                                                
  5    2016                                                                                                                                 
  Impact of Environmental Factors on Flash Storage Performance in Autonomous Vehicles: An Empirical and Analytical Study                    
  Y He, S Liang, S Fu                                                                                                                       
  2024 IEEE International Conference on Mobility, Operations, Services and …Building Reliable High-Performance Storage Systems: An          
  Empirical and Analytical Study                                                                                                            
  Z Qiao, S Fu, HB Chen, B Settlemyer                                                                                                       
  2019 IEEE International Conference on Cluster Computing (CLUSTER), 1-10                                                                   
  4    2019                                                                                                                                 
  A middle-ware approach to leverage the distributed data de-duplication capability on HPC and Cloud storage systems                        
  H Chen, S Fu                                                                                                                              
  2020 IEEE International Conference on Big Data (Big Data), 2649-2653                                                                      
  3    2020                                                                                                                                 
  Enabling Proactive Data Protection in ZFS To Build Reliable Big Data Storage Systems                                                      
  Z Qiao, J Hochstetler, S Liang, S Fu, H Chen, B Settlemyer                                                                                
  Proceedings of International Conference on Big Data, 1-13Exploring Declustered Software RAID for Enhanced Reliability and Recovery        
  Performance in HPC Storage Systems                                                                                                        
  Z Qiao, S Liang, HB Chen, S Fu, B Settlemyer                                                                                              
  2019 38th Symposium on Reliable Distributed Systems (SRDS), 285-28509Incorporating proactive data rescue into ZFS disk recovery for       
  enhanced storage reliability, 11                                                                                                          
  Z Qiao, S Fu, HB Chen, M Lang Assessing Environmental Influences on Flash Storage for Vehicle Computing: A Quantitative and Analytical    
  Investigation                                                                                                                             
  Y He, D Chen, I Xu, W Feng, Q Yang, T Tsao, S Fu                                                                                          
  Algorithms 18 (5), 269Characterizing Declustered Software RAID for Enhancing Storage Reliability and Performance                          
  Z Qiao, S Fu, H Chen, B Settlemyer                                                                                                        
  Proactive Disk Failure Management and Data Protection for Highly Available Storage Systems                                                
  S Huang, S Fu, W Shi, DD Tiwari                                                                                                           
  A Machine Learning based Disk Health Monitoring for Supporting Always-On Extreme Scale Storage Systems                                    
  S Fu, HHB Chen, ZG Qiao和大模型相关的: Safeguarding user data privacy in online Large Language Model services                             
  T Bai, Y Feng, S Fu                                                                                                                       
  Journal of Systems Architecture, 103555                                                                                                   
  3    2025                                                                                                                                 
                                                                                                                                            

● 好，现在我来分析一下你们背景和 Focus Area C 要求之间的连接点与缺口。这是事实分析，判断和定位由你来做。

  ---
  我看到的连接点

  最强的连接：NDP → CIM 的自然延伸

  UNT 发表过："A storage computing architecture with multiple NDP devices for accelerating compaction performance in LSM-tree based KV
  stores" 和 "ACTOR: active cloud storage with energy-efficient on-drive data processing"

  NDP（Near-Data Processing）= 把计算搬到存储旁边。CIM（Compute-in-Memory）=
  把计算搬进存储里面。这是同一条技术路线的递进，你们有这个演进路径的研究基础。

  ADC 专业知识

  CIM 阵列做完模拟计算后，需要 ADC 把模拟结果转换成数字信号。这是 CIM 系统里的一个真实瓶颈（精度、功耗、带宽）。你们公司有 ADC
  人才，这是具体的、可辩护的技术优势。

  AI 应用经验

  - "A Machine Learning based Disk Health Monitoring" — 用 ML 做系统优化
  - "Safeguarding user data privacy in online LLM services" — LLM 应用层经验

  NVMe SSD firmware / digital design

  Non-volatile CIM 的 back-end 控制逻辑和 SSD 的 firmware 架构有相通之处（地址映射、磨损均衡、接口协议）。

  ---
  我看到的缺口

  你们没有直接发表过 CIM 阵列设计或 AI-for-hardware-design 相关的论文。评审 Criterion 1 会问："AI 优势体现在哪里？" 这个问题目前你们的
  publication list 还没有直接支撑。

  ---
  我想问你的问题（帮你想清楚定位）

  你们的背景最自然的切入角度是"系统层的软硬结合"，而不是底层器件。那么：

  你们打算用 AI 解决 CIM 的哪个系统级问题？

  比如：
  - 用 AI 建立 CIM 阵列在不同工作负载下的 behavioral model（类似你们用 ML 建 disk health model）？
  - 用 AI 优化 software stack 到 CIM 硬件的 mapping（类似 NDP 里的数据放置优化）？
  - 用 AI 做 ADC 参数和 CIM 阵列参数的联合优化（这是你们独有的角度）？

  你们内部讨论过这个问题的具体技术方向吗？

✻ Baked for 43s

❯ 我们还没有讨论过,不过你或许可以给出一些建议?                                                                                              

● 根据准则，核心技术方向应该由你们内部讨论决定，我不应该代你们做这个判断。但我可以做一件合规的事：把你们背景和 CIM
  领域现有技术问题做一个事实对照，让你们有足够的信息来讨论。

  ---
  CIM 软硬结合的几个真实技术问题

  以下是领域里公认的开放问题，我标注了它和你们背景的契合度：

  方向 A：ADC 与 CIM 阵列的联合优化

  问题：CIM 阵列的模拟计算结果需要 ADC 转换为数字信号，ADC 的精度、功耗、速度直接决定整个系统的效率。目前 ADC 往往占整个 CIM 芯片功耗的
  60-70%。
  契合度：★★★★★ 你们公司有 ADC 人才，这是你们独有的，纯软件或纯存储团队没有这个。AI 在这里的角色可以是联合搜索 ADC 参数空间和 CIM
  阵列参数空间，而不是分开优化。

  方向 B：NVM 器件可靠性对计算精度的影响建模

  问题：Non-volatile CIM（RRAM、PCM、Flash-based）存在器件写入变异（variability）和老化（endurance
  degradation），导致存储的权重数值漂移，计算结果不准确。
  契合度：★★★★☆ UNT 做过 disk/flash reliability，"Characterizing disk health degradation" 和 "Impact of Environmental Factors on Flash
  Storage" 直接相关。AI 在这里的角色是建立器件退化 → 计算误差的 surrogate model，在设计阶段预测可靠性。

  方向 C：面向存储型工作负载的 CIM 软件栈优化

  问题：CIM 目前主要面向矩阵乘法（神经网络推理），但对 LSM-tree compaction、erasure coding 这类存储计算任务的 CIM
  映射几乎没有研究。这类任务有独特的数据访问模式。
  契合度：★★★☆☆ UNT 的 NDP + KV store 工作是最直接的前置工作。但这个方向更偏软件，硬件创新度较低，对 Focus Area C 的"AI 优势"论证会更难。

  ---
  我的问题（给你们内部讨论）

  这三个方向，你们公司的 ADC 人才和 digital design 的人，他们觉得哪个是他们实际能做出东西的？

  这不是在问哪个听起来最好，而是：9 个月 Phase I 结束时，你们能拿出什么具体的 go/no-go 指标？
  方向 A：ADC 与 CIM 阵列的联合优化

  问题：CIM 阵列的模拟计算结果需要 ADC 转换为数字信号，ADC 的精度、功耗、速度直接决定整个系统的效率。目前 ADC 往往占整个 CIM 芯片功耗的
  60-70%。
  契合度：★★★★★ 你们公司有 ADC 人才，这是你们独有的，纯软件或纯存储团队没有这个。AI 在这里的角色可以是联合搜索 ADC 参数空间和 CIM
  阵列参数空间，而不是分开优化。

  方向 B：NVM 器件可靠性对计算精度的影响建模

  问题：Non-volatile CIM（RRAM、PCM、Flash-based）存在器件写入变异（variability）和老化（endurance
  degradation），导致存储的权重数值漂移，计算结果不准确。
  契合度：★★★★☆ UNT 做过 disk/flash reliability，"Characterizing disk health degradation" 和 "Impact of Environmental Factors on Flash
  Storage" 直接相关。AI 在这里的角色是建立器件退化 → 计算误差的 surrogate model，在设计阶段预测可靠性。

  方向 C：面向存储型工作负载的 CIM 软件栈优化

  问题：CIM 目前主要面向矩阵乘法（神经网络推理），但对 LSM-tree compaction、erasure coding 这类存储计算任务的 CIM
  映射几乎没有研究。这类任务有独特的数据访问模式。
  契合度：★★★☆☆ UNT 的 NDP + KV store 工作是最直接的前置工作。但这个方向更偏软件，硬件创新度较低，对 Focus Area C 的"AI 优势"论证会更难。

  ---
  我的问题（给你们内部讨论）

  这三个方向，你们公司的 ADC 人才和 digital design 的人，他们觉得哪个是他们实际能做出东西的？

  这不是在问哪个听起来最好，而是：9 个月 Phase I 结束时，你们能拿出什么具体的 go/no-go 指标？

✻ Brewed for 47s

❯ 是这样的,我感觉如果真的纯做ADC的话会很困难,我们确实有这个做ADC的人,但是他是一个contractor,并不受我们的控制,真正在我们控制内的主要是UNT的  
  资源和我们的digital design+firmware的背景; 但是纯做可靠性的话产品潜力是否不足(不过我觉得DoE本身给的钱也不多)?                             

● 这里有几个事实需要先厘清，然后我问你一个关键问题。

  ---
  两个需要区分的事情

  1. DoE Phase I 不评"产品潜力"

  评审 Criterion 4（Commercialization Potential）在 RFA 里明确写道：

  ▎ "Criteria 4 will only be considered by applied technology development applications."

  Focus Area C 挂在 ASCR（Advanced Scientific Computing Research） 下——这是基础/应用研究，不是商业示范项目。Criterion 4
  对你们很可能不适用或权重极低。

  Phase I 真正要证明的只有一件事：AI 在你们的 co-design 方法里有可演示的优势，并且有清晰的 go/no-go 指标。9
  个月，$500-750K，这是方法论验证阶段，不是产品阶段。

  2. 你说的"产品潜力"其实是两个不同的问题

  - 对 DoE：Phase I 几乎不看，Phase II 才开始看
  - 对公司内部：这是另一个问题——公司为什么要参与，IP 归属和商业价值在哪里

  ---
  基于你们实际可控资源重新看方向

  ┌─────────────────────┬───────────────┬──────────────────┬──────────────────┐
  │                     │ 方向 A（ADC） │ 方向 B（可靠性） │ 方向 C（软件栈） │
  ├─────────────────────┼───────────────┼──────────────────┼──────────────────┤
  │ UNT 资源            │ ✗             │ ✅ 强            │ ✅ 强            │
  ├─────────────────────┼───────────────┼──────────────────┼──────────────────┤
  │ 公司 digital design │ 部分          │ 部分             │ ✅               │
  ├─────────────────────┼───────────────┼──────────────────┼──────────────────┤
  │ 公司 firmware       │ ✗             │ 部分             │ ✅ 强            │
  ├─────────────────────┼───────────────┼──────────────────┼──────────────────┤
  │ contractor ADC      │ ✅ 但不可控   │ ✗                │ ✗                │
  ├─────────────────────┼───────────────┼──────────────────┼──────────────────┤
  │ 9 个月可交付        │ 风险高        │ 中               │ 中               │
  └─────────────────────┴───────────────┴──────────────────┴──────────────────┘

  方向 B + C 组合——用 AI 对 NVM CIM 做可靠性感知的软件栈设计——在你们可控资源范围内是最连贯的。可靠性问题（器件退化影响计算精度）可以用 AI
  surrogate model 来做，软件栈层面（mapping、scheduling）是你们 firmware 背景的延伸。

  ---
  我的问题

  你们 9 个月结束时，想要能展示什么？

  比如："我们用 AI 建了一个 NVM CIM 的退化模型，可以预测在 X 工作负载下，计算误差在 Y 范围内，比传统方法快 Z
  倍"——这种量化指标，你们内部觉得哪个方向能给出？

✻ Cooked for 34s

❯ 这个其实更加depend                                                                                                                        
  on另外一个事情:我们要做CIM,那么必然需要一个真的CIM作为基座,否则什么reliability/software都是空谈,这个基座是什么?可能通过什么途径拿到?      

● 这是一个非常关键的问题，你问到了整个 proposal 的地基。让我把可能的途径铺开，事实层面你来判断可行性。

  ---
  CIM 基座的几种现实途径

  途径 1：仿真平台（模拟器）

  学术界有几个成熟的 CIM 系统级仿真工具：

  - NeuroSim（Stanford）：电路级 CIM 仿真，支持多种 NVM 器件
  - MNSIM（清华）：系统级 CIM 仿真
  - DNN+NeuroSim：专注神经网络推理在 CIM 上的性能评估

  优势：免费、可控、学术界普遍接受、Phase I 用仿真平台做 AI methodology 验证是完全合理的
  劣势：不是真实硬件，Phase II 评审会追问"如何走向真实芯片"

  途径 2：FPGA 仿真 CIM 行为

  在 FPGA 上实现 CIM 阵列的行为级模型——你们公司的 digital design 背景在这里直接有用。

  优势：比纯软件仿真更有说服力，可以跑真实工作负载
  劣势：只能模拟数字近似，无法体现模拟计算的真实特性（变异、噪声）

  途径 3：商业 CIM 芯片采样

  市面上有几家公司提供 CIM/In-Memory Computing 芯片：
  - Mythic AI（模拟 CIM，专注推理）
  - Analog Inference
  - Samsung HBM-PIM / SK Hynix AiM（存储级 CIM，与你们 NVMe 背景最接近）
  - Micron CIM 相关产品

  优势：真实硬件，可直接测量
  劣势：获取渠道、授权、API 开放程度不确定；需要 Letter of Collaboration

  途径 4：通过 National Lab 获取纳米制造/测试资源

  DOE 的 SC User Facilities 里有几个专注纳米器件的：
  - Center for Nanophase Materials Sciences（ORNL）
  - Center for Functional Nanomaterials（Brookhaven）
  - Molecular Foundry（LBNL）

  这正是你们缺 National Lab 的痛点所在——Lab 既可以提供器件制备能力，也可以提供仿真算力。

  ---
  这个问题揭示了一个更深的策略问题

  Phase I 的现实路径：仿真平台（NeuroSim 等）+ FPGA emulation，用 AI 方法在上面做 architecture design space exploration 或可靠性建模——这在 9
   个月内是可交付的，学术界也接受。

  Phase II 的瓶颈：要从仿真走向真实器件，必须有硬件资源。这正是 National Lab 的价值——不是现在，是进 Phase II 时。

  ---
  我的问题

  你们有没有跟任何 CIM 芯片公司或 National Lab 的研究组有过任何接触？

  哪怕是松散的学术联系，都可能成为 Letter of Collaboration 的来源——这不要求他们加入团队，只需要两句话说"如果获奖我们愿意提供 X 支持"。

✻ Churned for 45s

❯ 到是有,之前公司那个做ADC的contractor就是做过SRAM的CIM,我可以问一下他; 但是除此之外,FPGA如何在这个里面扮演角色呢?我看neurosim是C++?        
  @../doe-genesis/cim-sim.pdf                                                                                                               
  ⎿  Referenced PDF ../doe-genesis/cim-sim.pdf (14 pages)

● 先读一下这个文档。

  Read 1 file (ctrl+o to expand)

● 好，读完了。让我把这几个工具的角色说清楚。

  ---
  NeuroSim V1.5 是什么

  是 Georgia Tech 开发的 C++ 框架，做的是 CIM 加速器的行为级仿真，不是真实硅片。它能模拟：

  - 不同 NVM 器件（SRAM、RRAM、PCM、Flash、FinFET）的电气特性
  - ADC 精度和噪声对推理精度的影响（Pareto 最优点在 5-7 bit ADC）
  - 设计参数空间搜索：阵列大小、位精度、器件类型 → 输出 TOPS/W、延迟、面积、推理精度
  - 支持 TensorRT 集成，可以直接跑真实神经网络

  对你们的意义：这是 Phase I 的"虚拟 CIM 基座"——不需要真实芯片就能做 AI-driven design space exploration。学术界普遍接受用 NeuroSim
  作为评估平台。

  ---
  FPGA 在这里的角色

  NeuroSim 是软件仿真（精确但抽象），FPGA 是硬件仿真（数字近似但可以跑真实数据流）。两者互补：

  NeuroSim (C++) → 告诉你"这个 CIM 设计参数下精度和功耗是多少"
  FPGA emulator  → 告诉你"你的 compiler/mapping 软件在 CIM 硬件行为上能不能跑通"

  你们 digital design 背景在 FPGA 上直接有用：在 FPGA 上实现 CIM 的数字近似行为，然后用你们的 firmware/software stack 去驱动它。这比纯
  NeuroSim 更有说服力——可以测量真实工作负载的数据流行为，而不只是参数扫描。

  ---
  最重要的发现：你们的 ADC contractor

  NeuroSim 这篇论文明确指出：

  ▎ "Pareto-optimal designs converge around the 5-7 bit ADC configuration, underscoring the importance of ADC overhead in ACIM
  ▎ architectures."

  ▎ ADC 是 CIM 系统里最大的能耗和面积开销，占主导地位。

  你们的 contractor 做过 SRAM CIM——这意味着他有：
  1. 真实器件参数（可以校准 NeuroSim，让仿真更可信）
  2. 可能有 SRAM CIM 的 test chip 或 tapeout 经验
  3. ADC-CIM 接口的第一手知识

  这是你们团队里技术含金量最高的资产，但他是 contractor、不受控制是最大的风险。

  ---
  我的问题

  你能不能把这个 contractor 以更正式的方式绑进来？有几个选项：

  4. 作为 key personnel（不一定要是正式员工，consultant 也可以被列为 senior/key personnel）
  5. 提供 Letter of Collaboration（两句话格式，说"如果获奖，我愿意提供 SRAM CIM 器件参数和技术咨询"）
  6. 正式 subcontract（最强但也最复杂）

  他的 SRAM CIM 经验如果能进 proposal，会直接填补"没有 National Lab、没有真实硬件"这个最大的评审漏洞。

✻ Cooked for 1m 15s

❯ 我们尽量把他拉进来,但是如果我们是做FPGA的话要ADC有什么用                                                                                  

● 这是一个非常锐利的问题。让我直接回答。

  ---
  FPGA 路线下 ADC 的实际角色

  FPGA 做 CIM 仿真时，一切都是数字计算。你在 FPGA 上模拟的是"如果有
  ADC，它会产生多少量化误差"——用定点数运算来近似，没有真实的模拟信号，也没有真实的 ADC。

  所以你的问题是对的：纯 FPGA 路线，ADC 专家不是必需的。

  ---
  那 ADC contractor 的价值在哪里

  他的价值不在于 FPGA 实现，而在于两件事：

  1. 他有 SRAM CIM 的真实器件数据

  NeuroSim 的仿真结果好不好，取决于器件参数输入是否真实。用从论文里扒来的参数，和用真实 tapeout 测量数据校准的参数，评审能看出差别。

  2. 他是从 FPGA 走向真实硅片的桥梁

  Phase I:  NeuroSim + FPGA emulation（软件/数字）
  Phase II: 需要真实 CIM 硬件验证
            ↑ 这里需要 ADC 和 SRAM CIM 的人

  ---
  更关键的问题：你们的核心定位是什么

  你们现在其实在两个定位之间：

  ┌───────────────┬──────────────────────────────────────────────────────────────────────────────────────┬──────────────────────┐
  │     定位      │                                     Phase I 内容                                     │      ADC 重要性      │
  ├───────────────┼──────────────────────────────────────────────────────────────────────────────────────┼──────────────────────┤
  │ 软件/仿真团队 │ AI-driven design space exploration（NeuroSim + 机器学习） + FPGA 上的 software stack │ 低，提供参数校准即可 │
  ├───────────────┼──────────────────────────────────────────────────────────────────────────────────────┼──────────────────────┤
  │ 软硬结合团队  │ 上述 + 真实 SRAM CIM 硬件验证                                                        │ 高，是核心能力       │
  └───────────────┴──────────────────────────────────────────────────────────────────────────────────────┴──────────────────────┘

  Phase I 9 个月、$500-750K 的现实：第一个定位更可交付，风险更低，deliverable 更清晰。

  ---
  我的问题

  你们 digital design + firmware 的人，他们平时做的是什么层级的工作？

  - RTL/Verilog 级别（能写 FPGA 上的 CIM 行为模型）？
  - 还是主要在 firmware/driver 层面（更接近软件栈）？

  这个答案决定了 FPGA 在你们方案里是真实的技术贡献，还是只是个说辞。

✻ Crunched for 37s

❯ 主要是RTL+firmware级别的                                                                                                                  

● 这个答案很重要。RTL + firmware 正好是 Focus Area C 明确要求的那个层级。

  ---
  你们的能力和 Focus Area C 的对应关系

  Focus Area C 原文：

  ▎ "integrate hardware and software development in the design of next-generation computing architectures, enabling optimization of complex
  ▎ hardware/software interactions"

  你们能做的：

  NeuroSim (AI-driven 参数搜索)
          ↓ 输出最优 CIM 架构参数
  RTL 实现 (公司)  ←→  Firmware/驱动层 (公司)
          ↓ 在 FPGA 上跑真实工作负载
  UNT: 工作负载选择（storage-relevant）+ 可靠性分析

  这个链条是完整的，而且是真实的——不是说说而已。"AI 驱动硬件软件联合设计"这个描述对你们成立。

  ---
  现在整个拼图变清晰了

  ┌────────────────────────┬────────────────────────────────┬──────────────────────────────────────────────────────────────────┐
  │          角色          │              谁做              │                             具体内容                             │
  ├────────────────────────┼────────────────────────────────┼──────────────────────────────────────────────────────────────────┤
  │ AI co-design 框架      │ UNT + 公司                     │ 用 ML surrogate model 替代 NeuroSim 慢速仿真，做快速设计空间搜索 │
  ├────────────────────────┼────────────────────────────────┼──────────────────────────────────────────────────────────────────┤
  │ CIM 行为模型           │ 公司 RTL                       │ FPGA 上实现数字近似的 CIM 阵列                                   │
  ├────────────────────────┼────────────────────────────────┼──────────────────────────────────────────────────────────────────┤
  │ Hardware-software 集成 │ 公司 Firmware                  │ 控制平面、数据流、weight mapping                                 │
  ├────────────────────────┼────────────────────────────────┼──────────────────────────────────────────────────────────────────┤
  │ 工作负载 / 验证场景    │ UNT                            │ Storage-relevant 计算（NDP 延伸）                                │
  ├────────────────────────┼────────────────────────────────┼──────────────────────────────────────────────────────────────────┤
  │ 器件参数校准           │ ADC contractor（如果能拉进来） │ 给 NeuroSim 提供真实 SRAM CIM 参数                               │
  └────────────────────────┴────────────────────────────────┴──────────────────────────────────────────────────────────────────┘

  ---
  还剩一个没想清楚的地方

  你们打算用什么具体的 AI 方法做设计空间搜索？

  NeuroSim 已经能做参数扫描，但那是暴力搜索。Focus Area C 要求的是 AI advantage——评审会问：为什么用 AI 比不用 AI 更好？

  你们 UNT 的 ML 背景（disk health monitoring、LLM）——他们用过什么 ML 方法？Bayesian optimization？强化学习？surrogate model？

  这个问题如果你们能回答，proposal 的核心论点就完整了。

✻ Baked for 36s

❯ 我有点没搞懂,注意我对CIM的了解仅限于知道是通过电阻和电流和欧姆定律来做乘加,我觉得你需要帮我完整的,逻辑清晰的,从头到尾的理清逻辑链条       

● 好，这是一个教育性的解释，帮你建立心智模型。之后你自己来判断哪些部分和你们的工作真正契合。

  ---
  CIM 完整逻辑链：从物理到软件

  第一层：为什么需要 CIM（问题的起点）

  传统计算机做神经网络推理时：

  DRAM（存权重）→ 搬数据到 Cache → 搬到 ALU → 做乘加 → 搬回去

  问题：搬运数据消耗的能量是计算本身的 100 倍以上。对 AI 工作负载来说，90% 以上的能耗在数据搬运，不在计算。这叫 Memory Wall。

  CIM 的解法：把计算搬到数据旁边，甚至在存储阵列里直接算。

  ---
  第二层：物理上怎么做（你说的欧姆定律）

  权重 → 存成电导值 G（单位：西门子）存在 SRAM/RRAM/PCM 单元里
  输入 → 变成电压 V 施加在行线上
  电流 → I = V × G （欧姆定律，这就是一次乘法）
  列电流自动求和 → I_total = Σ(V_i × G_i)（这就是点积/MAC）

  整列同时并行计算，不需要搬数据，计算在存储阵列里自然发生。

  但输出是模拟信号（电流），计算机需要数字信号——这就是 ADC 的工作：把模拟电流转换成数字数值。

  ADC 是整个系统最大的功耗和面积开销（NeuroSim 论文证实：占主导地位），精度越高代价越大，最优点在 5-7 bit。

  ---
  第三层：完整系统的层次结构

  ┌─────────────────────────────────────┐
  │  Level 5: 应用层                     │  神经网络推理 / 存储计算
  ├─────────────────────────────────────┤
  │  Level 4: 软件栈（Compiler/Firmware） │  ← 你们公司的 RTL+Firmware 在这里
  │  - Compiler: 把神经网络映射到硬件     │
  │  - Mapping: 权重分配到哪个阵列       │
  │  - Scheduling: 计算顺序             │
  │  - Driver/Firmware: 控制硬件        │
  ├─────────────────────────────────────┤
  │  Level 3: 架构层                     │  ← FPGA 仿真这一层
  │  - CIM Tile: 多个阵列 + 数字外围    │
  │  - Controller, Buffer, Interconnect │
  ├─────────────────────────────────────┤
  │  Level 2: 电路层                     │  ← ADC contractor 的专长
  │  - CIM 阵列（行列结构）              │
  │  - ADC/DAC、sense amplifier         │
  ├─────────────────────────────────────┤
  │  Level 1: 器件层                     │  ← NeuroSim 建模这一层
  │  - SRAM/RRAM/PCM 单元特性           │
  │  - 噪声、变异、老化                  │
  └─────────────────────────────────────┘

  ---
  第四层：为什么这五层是一个"联合优化"问题

  每一层都影响其他层，不能分开独立优化：

  - ADC 精度（Level 2）→ 决定推理精度（Level 5）
  - Mapping 策略（Level 4）→ 决定哪些阵列被使用（Level 3）→ 影响功耗
  - 阵列大小（Level 3）→ 决定局部求和的累积误差（Level 2）
  - 器件噪声（Level 1）→ 决定需要多少 ADC 精度来补偿（Level 2）

  这就是 co-design 问题的本质：设计空间是所有层参数的笛卡尔积，极其巨大。

  ---
  第五层：AI 在哪里介入、解决什么问题

  没有 AI 时：暴力搜索——把所有参数组合跑一遍 NeuroSim，找最优点。对大型网络不可行，太慢。

  AI 的作用：

  Step 1: 用少量 NeuroSim 仿真结果训练一个 surrogate model
          （ML 模型：输入设计参数 → 预测 TOPS/W、精度、面积）

  Step 2: 用 Bayesian Optimization / RL 在 surrogate model 上
          快速搜索最优设计（比暴力快 10-100 倍）

  Step 3: 把搜索结果转化成 RTL 实现，在 FPGA 上验证
          软件栈（Firmware/Compiler）在 FPGA 上测试 hardware-software 交互

  Step 4: 度量 go/no-go：AI 优化后的设计比基线提升了多少 TOPS/W？

  这就是 Focus Area C 要的 "AI-based methodologies to model, prototype, integrate hardware and software development"。

  ---
  你们的团队在这个链条里的位置

  UNT（ML + NDP 背景）→ 建 surrogate model + AI 优化算法
                         + 提供 storage workload 作为验证场景

  公司 RTL              → 把 AI 搜索出的最优架构实现在 FPGA 上（Level 3）

  公司 Firmware         → 写控制软件（Level 4）测试 hardware-software 集成

  ADC contractor        → 提供真实 SRAM CIM 器件参数校准 NeuroSim（Level 1-2）
                          Phase II 走向真实硅片的桥梁

  ---
  现在你有了完整的图景。我想问你一个问题：

  UNT 和你们公司之前做的 NDP（Near-Data Processing）工作——是在 Level 3/4（系统层面做数据放置和调度），还是也涉及过 Level 2 的硬件控制？

  这个答案决定了你们在这个链条里的深度是真实的，还是需要依赖 contractor 才能成立。

✻ Brewed for 1m 12s

❯ 我还是没搞懂CIM,你这里说的不够清晰,我觉得你要更加直接的说明: ├─────────────────────────────────────┤                                      
    │  Level 3: 架构层                     │  ← FPGA 仿真这一层                                                                             
    │  - CIM Tile: 多个阵列 + 数字外围    │                                                                                                 
    │  - Controller, Buffer, Interconnect │                                                                                                 
    ├─────────────────────────────────────┤                                                                                                 
    │  Level 2: 电路层                     │  ← ADC contractor 的专长                                                                       
    │  - CIM 阵列（行列结构）              │                                                                                                
    │  - ADC/DAC、sense amplifier         │                                                                                                 
    ├─────────────────────────────────────┤                                                                                                 
    │  Level 1: 器件层                     │  ← NeuroSim 建模这一层                                                                         
    │  - SRAM/RRAM/PCM 单元特性           │                                                                                                 
    │  - 噪声、变异、老化                  │                                                                                                
    └─────────────────────────────────────┘                                                                                                 
                                                                                                                                            
    ---                                                                                                                                     
    第四层：为什么这五层是一个"联合优化"问题                                                                                                
                                                                                                                                            
    每一层都影响其他层，不能分开独立优化：                                                                                                  
                                                                                                                                            
    - ADC 精度（Level 2）→ 决定推理精度（Level 5）                                                                                          
    - Mapping 策略（Level 4）→ 决定哪些阵列被使用（Level 3）→ 影响功耗                                                                      
    - 阵列大小（Level 3）→ 决定局部求和的累积误差（Level 2）                                                                                
    - 器件噪声（Level 1）→ 决定需要多少 ADC 精度来补偿（Level 2）                                                                           
                                                                                                                                            
    这就是 co-design 问题的本质：设计空间是所有层参数的笛卡尔积，极其巨大。                                                                 
                                                                                                                                            

● 好，我换一种方式，用一个具体的计算例子从头走一遍。

  ---
  一次矩阵乘法在 CIM 里是怎么发生的

  假设你要计算 y = W × x，其中：
  - W 是一个 4×4 的权重矩阵（神经网络的参数）
  - x 是输入向量

  传统 GPU/CPU 的做法

  从 DRAM 把 W 搬到 Cache
  从 DRAM 把 x 搬到 Cache
  在 ALU 里一个一个做乘加
  把结果搬回 DRAM
  问题：搬数据的能量是做乘法的 100 倍。

  CIM 的做法

  把 W 的每个元素存成一个电阻（电导 G = 1/R）：

          x[0]  x[1]  x[2]  x[3]   ← 输入变成电压，同时施加到每一行
           V     V     V     V
           ↓     ↓     ↓     ↓
  W[0,0] W[0,1] W[0,2] W[0,3]  → 列0的电流 = Σ V[i]×G[i,0] = y[0]
  W[1,0] W[1,1] W[1,2] W[1,3]  → 列1的电流 = Σ V[i]×G[i,1] = y[1]
  W[2,0] W[2,1] W[2,2] W[2,3]  → 列2的电流 = Σ V[i]×G[i,2] = y[2]
  W[3,0] W[3,1] W[3,2] W[3,3]  → 列3的电流 = Σ V[i]×G[i,3] = y[3]

  物理上自动发生：所有乘法（V×G）和加法（列电流求和）在同一瞬间完成，不搬数据。

  但输出是模拟电流，计算机要数字值 → 需要 ADC 把电流转换成数字。

  ---
  三层的具体含义

  现在用这个计算例子来解释每一层：

  Level 1：器件层（单个存储单元）

  W[0,0] 这个值是怎么存的？

  - SRAM：6个晶体管，存的是 0 或 1，开/关两种电导
  - RRAM：两个电阻态（高阻/低阻），可以存多个电平
  - 问题：两个都存了"1"的 SRAM 单元，实际电导不完全一样——有制造误差。这个误差会让电流求和结果出错。

  NeuroSim 建模的就是这个：给定器件类型，用统计模型描述电导的分布和噪声，预测它对最终计算结果的影响。

  ---
  Level 2：电路层（一个阵列）

  把 4×4 的单元连成阵列之后，还需要：

  [输入端]  DAC：把数字输入 x[i] 变成模拟电压 V[i]
  [输出端]  Sense Amplifier：检测列电流大小
            ADC：把模拟电流 → 数字值 y[j]

  关键决策：ADC 用几位精度？
  - 8-bit ADC：精度高，但面积和功耗占整个芯片的 60-70%
  - 4-bit ADC：省电省面积，但精度低，y[j] 的值会有误差
  - 最优点（NeuroSim 论文）：5-7 bit

  ADC contractor 的专长：知道怎么设计这个电路，知道真实测量数据和理想值的差距。

  FPGA 做不了这一层：FPGA 上没有真实的模拟电流，你只能用定点数运算去近似电流求和的结果，ADC 的效果用"截断到 N 位"来模拟。

  ---
  Level 3：架构层（多个阵列拼在一起）

  ResNet-50 有 2500 万个参数，一个 128×128 的阵列只能放 16384 个。

  问题：怎么把大模型拆分到多个阵列上？

  ┌──────────────────────────────────────┐
  │  CIM Chip                            │
  │  ┌────────┐  ┌────────┐             │
  │  │ Tile 0 │  │ Tile 1 │  ...        │  ← 多个阵列
  │  └────────┘  └────────┘             │
  │       ↕ 数据搬运                      │
  │  ┌──────────────┐                    │
  │  │  Controller  │  ← 指挥谁算什么    │
  │  └──────────────┘                    │
  │  ┌──────────────┐                    │
  │  │    Buffer    │  ← 存中间结果      │
  │  └──────────────┘                    │
  └──────────────────────────────────────┘

  FPGA 仿真的就是这一层：
  - 用 Verilog 写 Controller（控制数据流）
  - 用 Verilog 写 Buffer（存储中间结果）
  - 用数字定点运算近似每个 Tile 的计算行为
  - 你们公司 RTL 背景直接对应这里

  ---
  为什么五层必须联合优化（一个具体例子）

  假设你选了 128×128 的阵列（大阵列，并行度高）：

  → 128 行同时有电流流入列线
  → 列电流总和更大，动态范围更宽
  → ADC 需要更多位数才能区分这么大范围的值
  → ADC 精度必须提高 → 功耗飙升

  然后你的软件 Mapping 策略说"把一个 256×256 的权重矩阵拆成两个 128×128"：

  → 两个 Tile 分别算，结果需要在 Buffer 里加起来
  → 但 Buffer 传输也要消耗能量
  → 也许用四个 64×64 的阵列反而更省

  这些决策互相影响，单独优化任何一层都得不到全局最优。

  ---
  AI 在哪里切入

  设计空间 = 阵列大小 × ADC精度 × 权重精度 × Mapping策略 × Tile数量 × ...
           = 数百万种组合

  用 NeuroSim 暴力搜索：每个组合仿真一次，大模型需要几分钟 → 几百万次 = 不可行。

  AI 的做法：
  1. 随机采样 200 个组合，跑 NeuroSim，得到 (参数→性能) 的数据
  2. 训练一个 ML surrogate model（给定参数，预测 TOPS/W 和精度）
  3. 用 Bayesian Optimization 在 surrogate model 上快速找最优点
  4. 把最优架构参数给公司，用 RTL 实现在 FPGA 上
  5. 用 Firmware 驱动 FPGA，跑真实工作负载验证

  这就是"AI-driven co-design"的完整含义。

  ---
  现在这个图清楚了吗？你看完之后，觉得 UNT 那边做过的 NDP 工作——他们在这个栈里是处于哪个层级？

✻ Churned for 1m 37s

❯ 好，我们现在一层一层的来看，对于第一层：器件层，我们以RRAM作为例子，比如我们有2个电阻，一个存了1,一个存了0,那时不是就是说neurosim可以帮助 
  我们计算他们出现误差的概率？                                                                                                              

● 对，方向是对的，但有一个重要的细节需要修正。

  ---
  RRAM 存的不是精确值，是一个分布

  RRAM 存"1"和"0"实际上是两种电阻状态：

  "1" → 低阻态（LRS）：比如 10kΩ
  "0" → 高阻态（HRS）：比如 1MΩ

  问题：同样都写入"1"的 100 个 RRAM 单元，实际电阻不完全相同：

  理想值：      10kΩ
  实际值分布：  9.2kΩ, 10.8kΩ, 9.7kΩ, 11.3kΩ ...（有制造误差）

  图示：
          "0"的分布          "1"的分布
              ██                 ██
             ████               ████
            ██████             ██████
      ───────────────────────────────→ 电阻值
      1MΩ                    10kΩ

  只要两个分布不重叠，数字读取没问题（还是能区分 0 和 1）。

  ---
  但在 CIM 里，问题不是"读错位"

  这是关键区别：

  数字存储关心的问题：这个电阻是 0 还是 1？（二选一，错了就是 bit error）

  CIM关心的问题：这个电阻参与了电流求和，偏差多少影响最终的 MAC 结果精度？

  理想情况：G = 1/10kΩ = 0.0001 S
  实际情况：G = 1/9.2kΩ = 0.000109 S（偏高 9%）

  → 这个单元的乘法结果偏了 9%
  → 100 个单元的电流求和：误差会部分抵消，也会部分累积
  → 最终影响：推理精度从 75% 降到 72%（举例）

  所以 NeuroSim 在 Level 1 做的不是"计算 bit error 概率"，而是：

  ▎ 给定电导值的统计分布，计算整个神经网络的推理精度损失是多少。

  ---
  NeuroSim 具体怎么建模这件事

  Step 1: 输入器件参数
          - LRS 的均值和标准差（log-normal 分布）
          - HRS 的均值和标准差
          - 是否有 temporal drift（值随时间漂移）

  Step 2: 仿真时，每个 RRAM 单元从这个分布里随机采样一个实际电导值

  Step 3: 用这些"有噪声"的电导值做电流求和（MAC）

  Step 4: 跑完整个神经网络，得到最终分类精度

  Step 5: 重复多次（Monte Carlo），得到精度的分布

  ---
  还有一个更复杂的情况：多级存储（MLC）

  你说的存"0"和"1"是最简单的 1-bit/cell 情况。

  CIM 里为了存更多信息，常常用 Multi-Level Cell（MLC）：

  1 个 RRAM 单元存 2 bit：
  "00" → 1MΩ
  "01" → 333kΩ
  "10" → 100kΩ
  "11" → 33kΩ

  4 个电阻状态，分布必须更窄才能区分 → 误差问题更严重

  这就是为什么 Level 1 的器件特性会直接影响 Level 5 的推理精度——MLC 存的位数越多，对器件的精度要求越高，误差越难控制。

  ---
  理解了吗？下一层（Level 2 电路层）是：这些有误差的电流，ADC 如何把它们转成数字——这才是误差真正被"固定下来"的地方。要继续往下走吗？

✻ Sautéed for 44s

❯ 继续                                                                                                                                      

● Level 2：电路层——电流如何变成数字

  接着上面的例子。你的 RRAM 阵列做完 MAC，每列输出的是模拟电流，比如：

  列0的电流：0.000342 A（理想值应该是 0.000350 A，因为器件误差）
  列1的电流：0.000891 A
  列2的电流：0.000127 A
  ...

  这些是连续的模拟值，计算机没法直接用。Level 2 要解决三个问题：

  ---
  问题 1：输入端——怎么把数字 x[i] 变成模拟电压？

  神经网络的输入是数字（比如图片像素值 128、255、63...），但 RRAM 行线需要模拟电压。

  DAC（数字→模拟转换器） 做这件事：

  数字输入 x[i] = 200（8-bit）
          ↓ DAC
  模拟电压 V[i] = 1.56V（施加到行 i）

  DAC 精度同样有误差——8-bit DAC 把 0-255 映射到 0-3.3V，每一步是 0.013V，这个步进本身就是一种量化误差。

  ---
  问题 2：输出端——ADC 怎么把电流变成数字？

  列电流 → Sense Amplifier 先放大 → ADC 量化成数字

  ADC 的工作原理：把连续电流范围分成 2^N 个格子，看输入落在哪个格子里：

  4-bit ADC（16个格子）：
  电流范围 0 ~ 1mA，分成 16 格，每格 0.0625mA

  实际电流：0.342mA
  落在第 5 格 → 输出数字：0101
  真实值：   0.312mA（5×0.0625）

  误差：0.342 - 0.312 = 0.030mA  ← 量化误差，无法消除

  bit 数越少，格子越粗，误差越大：

  8-bit ADC：256个格子，每格 0.0039mA，误差小
  4-bit ADC：16个格子， 每格 0.0625mA，误差大
  2-bit ADC：4个格子，  每格 0.25mA，  误差非常大

  ---
  为什么 ADC 是瓶颈

  从面积和功耗来看（NeuroSim 论文数据）：

  一个 128×128 的 CIM 阵列：

  RRAM 单元本身的面积：  ~15%
  ADC（128列，每列一个）：~60-70%  ← 主导
  其他外围电路：          ~15-25%

  ADC 占了芯片面积的 60-70%，功耗同样。

  而且 ADC 精度和代价不是线性关系：

  4-bit ADC 的面积：  X
  6-bit ADC 的面积：  4X
  8-bit ADC 的面积：  16X
  （每增加 1 bit，面积大约翻 4 倍）

  这就是为什么 NeuroSim 论文说最优点在 5-7 bit——再高精度，ADC 代价超过收益。

  ---
  Level 2 的完整数据流

  数字输入 x[i]
      ↓ DAC（数字→模拟）
  模拟电压 V[i] 施加到 RRAM 行线
      ↓ RRAM 阵列（V×G = I，列电流求和）
  模拟电流 I_col[j]（含器件误差，来自 Level 1）
      ↓ Sense Amplifier（放大）
      ↓ ADC（模拟→数字，引入量化误差）
  数字输出 y[j]（含两层误差：器件误差 + 量化误差）
      ↓ 送往 Level 3

  ---
  误差在 Level 2 被"固定"的含义

  Level 1 的器件误差是连续的、随机的（服从分布）。

  Level 2 的 ADC 把所有误差固定成离散的数字——不管电流是 0.342mA 还是 0.344mA，ADC 精度不够时两者输出同一个数字。

  所以 ADC 精度决定了：
  - 你能"看见"多细的误差
  - Level 1 的器件精度要求是否有意义

  ▎ 如果 ADC 只有 4-bit，那 Level 1 的 RRAM 电导精度再高也没用——ADC 的量化粒度比器件误差还粗。

  这就是第一个 co-design 依赖：器件精度（Level 1）必须和 ADC 精度（Level 2）匹配。

  ---
  Level 2 清楚了吗？Level 3 是：多个这样的阵列拼在一起，怎么组织成一个可用的系统——这里才是你们 RTL 背景真正发挥作用的地方。继续？

✻ Crunched for 37s

❯ 所以你的意思是neurosim只建模了器件的精度,而ADC的精度需要我们自己来做?                                                                     

● 不，这是我之前说得不够准确造成的误解。让我更正：

  ---
  NeuroSim 同时建模了 Level 1 和 Level 2

  从论文里可以看到，NeuroSim V1.5 的仿真流程是：

  用户输入参数：
  ├── 器件参数（Level 1）：RRAM 电导分布均值/方差、drift 速率...
  └── 电路参数（Level 2）：ADC 精度（1-8 bit）、DAC 精度、阵列大小...

  NeuroSim 内部：
  ├── 从器件分布采样实际电导值
  ├── 模拟 DAC 量化误差
  ├── 模拟电流求和（MAC）
  ├── 模拟 ADC 量化误差
  └── 输出：推理精度 + TOPS/W + 面积估算

  所以 NeuroSim 是一个从器件到系统的完整仿真工具，Level 1 和 Level 2 它都覆盖了。

  ---
  那 ADC contractor 的价值在哪里

  NeuroSim 的 ADC 建模是行为级近似——它知道"6-bit ADC 会有多少量化误差"，但它不知道：

  NeuroSim 知道：          ADC contractor 知道：
  "6-bit ADC 误差是 X"    "真实 6-bit ADC 在这个工艺节点
                            下，实际测量误差是 Y，
                            而且在高温下会变成 Z"

  他的价值是提供真实测量数据来校准 NeuroSim 的参数，让仿真结果更可信，而不是替代 NeuroSim 做 ADC 建模。

  ---
  修正后的层级对应关系

  NeuroSim    → 同时覆盖 Level 1（器件）和 Level 2（电路）的行为仿真
  ADC contractor → 提供真实硅片数据，校准 NeuroSim 的参数
  公司 RTL    → Level 3（架构层），FPGA 实现
  公司 Firmware → Level 4（软件栈）

  ---
  现在继续 Level 3？

❯ 所以这个精度问题和UNT的storage reliability关系不大?                                                                                       

● 这是一个很好的质疑。诚实的回答是：关系有，但比较间接。

  ---
  精度问题 vs. Storage Reliability：逐条对照

  ┌────────────────────────────────────────────────┬─────────────────────────────────────┐
  │             CIM 的精度/可靠性问题              │          UNT 背景的相关性           │
  ├────────────────────────────────────────────────┼─────────────────────────────────────┤
  │ 制造时的器件变异（device-to-device variation） │ ❌ 无关，这是芯片制造问题           │
  ├────────────────────────────────────────────────┼─────────────────────────────────────┤
  │ ADC 量化误差                                   │ ❌ 无关，纯电路设计                 │
  ├────────────────────────────────────────────────┼─────────────────────────────────────┤
  │ RRAM/PCM 写入耐久性（endurance）               │ ✅ 有关：Flash 耐久性机制相同       │
  ├────────────────────────────────────────────────┼─────────────────────────────────────┤
  │ NVM 数据保持（retention drift）                │ ✅ 有关：UNT 研究过 Flash retention │
  ├────────────────────────────────────────────────┼─────────────────────────────────────┤
  │ 温度对电阻值的影响                             │ △ 间接：UNT 有 Flash 环境因素研究   │
  ├────────────────────────────────────────────────┼─────────────────────────────────────┤
  │ 推理精度随时间的下降                           │ △ 间接：方法论可以迁移              │
  └────────────────────────────────────────────────┴─────────────────────────────────────┘

  ---
  真正有直接连接的地方

  UNT 发表过：
  - "Impact of Environmental Factors on Flash Storage Performance"
  - "A Machine Learning based Disk Health Monitoring"

  CIM 里对应的问题：
  - RRAM/Flash-based CIM 的权重值会随温度、写入次数发生漂移 → 推理精度下降
  - 这个物理机制和 Flash 存储的退化是同一套物理，只是后果不同

  Flash 存储退化 → bit 翻转    → 数据错误
  Flash CIM 退化 → 电导漂移   → MAC 结果偏差 → 推理精度下降

  UNT 用 ML 预测磁盘故障的方法论，可以迁移到预测 CIM 精度退化。

  ---
  但你的怀疑是对的

  UNT 背景里更直接的价值其实不在 reliability，而在：

  NDP 工作（Near-Data Processing）
      → 这才是和 CIM 软件栈最直接相关的背景
      → 数据放置、调度、host-device 接口
      → 和 Level 3/4 直接对应

  Storage reliability 是可以讲的故事，但不是最强的连接点。

  ---
  这对 Proposal 意味着什么

  你们现在有两条可以走的叙事路线：

  路线 A（reliability 为主）：AI-driven reliability-aware CIM co-design
  - UNT 的 NVM 退化知识 + ML 预测方法 → 预测 CIM 精度退化
  - 相对小众，竞争少，但 DoE 认可度需要验证

  路线 B（软件栈/NDP 为主）：AI-driven hardware-software co-design for CIM
  - UNT 的 NDP + 系统背景 → CIM 的 compiler/mapping
  - 公司 RTL + Firmware → 硬件实现和集成
  - 更直接对应 Focus Area C 的原文

  这两条路线，哪个更接近你们实际打算做的事？

✻ Sautéed for 39s

❯ UNT的NDP是什么论文体现出来的?                                                                                                             

● 从你之前提供的论文列表里，有两篇：

  ---
  主要的 NDP 论文：

  ▎ "A storage computing architecture with multiple NDP devices for accelerating compaction performance in LSM-tree based KV stores"
  ▎ — H Sun, Q Wang, YL Yue, Y Zhao, S Fu — Journal of Systems Architecture, 2022

  相关的 Active Storage 论文：

  ▎ "ACTOR: active cloud storage with energy-efficient on-drive data processing"
  ▎ — Z Qiao, S Liang, N Damera, S Fu, H Chen, M Lang — 2018 Big Data

  ---
  这两篇论文实际做的是什么

  需要说清楚，这两篇研究的 NDP 是系统软件层面，不是硬件设计：

  他们研究的问题：
  "LSM-tree 的 compaction 操作很耗 CPU，
   能不能把这个计算卸载到存储设备旁边的处理器上，
   减少数据从 SSD 搬到 CPU 的开销？"

  他们做的事：
  - 如何把 compaction 任务分配给 NDP 设备
  - host 和 NDP 设备之间的接口和通信
  - 系统性能和能耗评估

  他们没做的事：NDP 设备内部的硬件设计。

  ---
  和 CIM 的连接：真实程度评估

  NDP（UNT 做的）         CIM（你们要做的）
  ─────────────────────   ─────────────────────
  把计算移近存储           把计算放进存储
  系统软件层面              硬件+软件层面
  host-device 接口设计      compiler-hardware 接口
  workload 分配策略         weight mapping 策略
  性能/能耗建模             TOPS/W 优化

  真实的连接：系统思维和问题框架是相通的——都在解决"减少数据搬运"这个根本问题。

  不能夸大的地方：UNT 没有做过 CIM 阵列、没有做过 compiler for CIM、没有做过 RTL 级别的 hardware-software 集成。

  ---
  这对你们的意义

  你们现在掌握的全部信息已经足够做一个判断了。我来问你：

  UNT 的教授（S. Fu）本人，他知道你们在考虑申报这个方向吗？他自己觉得他的团队在这个项目里能贡献什么？

  这个问题的答案比我们在这里分析重要——他是实际要写 narrative 和执行项目的人。

✻ Worked for 45s

❯ 他知道, 其实他做过一个rtl级别的NDP,只是是关于区块链的 @../doe-genesis/zkpu.pdf                                                            
  ⎿  Read ../doe-genesis/zkpu.pdf (1.6MB)

  Read 1 file (ctrl+o to expand)

● 读完了。这篇论文比我预期的更有价值。让我直接说清楚它揭示了什么。

  ---
  ZKPU 实际证明了什么

  这不只是"做过区块链相关的 RTL"——它是一个完整的硬件软件协同设计的实证：

  ┌───────────┬────────────────────────────────────────────────────────────────────────────────────┐
  │   能力    │                                   ZKPU 里的体现                                    │
  ├───────────┼────────────────────────────────────────────────────────────────────────────────────┤
  │ RTL 设计  │ 自定义 MSM Core，4 级流水线，hazard-aware scheduler，374-bit 乘法器映射到 FPGA DSP │
  ├───────────┼────────────────────────────────────────────────────────────────────────────────────┤
  │ FPGA 原型 │ Xilinx VCU118，100MHz 运行，真实 benchmark                                         │
  ├───────────┼────────────────────────────────────────────────────────────────────────────────────┤
  │ Firmware  │ RISC-V SoC 上运行，控制 DMA、寄存器配置、计算调度                                  │
  ├───────────┼────────────────────────────────────────────────────────────────────────────────────┤
  │ 驱动/接口 │ Python driver 封装 Linux nvme-cli，标准 NVMe 协议通信                              │
  ├───────────┼────────────────────────────────────────────────────────────────────────────────────┤
  │ Co-design │ 硬件（MSM Core）+ Firmware（RISC-V）+ 接口（NVMe）三层联动                         │
  └───────────┴────────────────────────────────────────────────────────────────────────────────────┘

  这和 Focus Area C 要的能力直接对应——他们做过真实的 hardware-software integration，不是纸上谈兵。

  ---
  和 CIM 的连接：更直接的一点

  论文 Discussion 里有一句话：

  ▎ "A promising direction is the integration of non-volatile flash memories directly onto the MSM accelerator chip. This would enable
  ▎ persistent, high-capacity storage of precomputed elliptic curve points..."

  他们自己已经在想：把 NVM 集成进加速器芯片。这和 CIM 的核心思路——把计算放进存储里——是同一个方向的延伸。

  ---
  但需要诚实面对的缺口

  ZKPU 做的计算是整数模运算（椭圆曲线上的点乘），CIM 做的是模拟电流求和（MAC）。两者的硬件性质完全不同：

  ZKPU：纯数字，374-bit 整数，确定性计算
  CIM： 模拟+数字混合，有噪声，概率性精度

  UNT 有 RTL 能力，但没有模拟电路经验。这意味着：
  - FPGA 上实现 CIM 的数字近似部分 → UNT 能做
  - 真实 CIM 阵列的模拟行为建模 → 需要 NeuroSim（软件）或 ADC contractor（硬件）

  ---
  现在团队图景清晰了

  UNT（S. Fu 团队）：
    - RTL + FPGA 原型能力（ZKPU 证明）✅
    - NVMe / 存储接口专长 ✅
    - ML for 系统优化（disk health）✅
    - 没有模拟电路经验 ❌
    - 没有 CIM 阵列设计经验 ❌

  公司：
    - Digital design + firmware ✅
    - ADC contractor（外围，不可控）△

  缺口：
    - CIM 模拟行为 → NeuroSim 填补（软件）
    - 真实器件参数 → ADC contractor 填补（如果能拉进来）
    - National Lab → Phase II 才需要

  ---
  现在你对自己团队的真实能力有了清晰的图景。

  一个问题：你们公司的 digital design 和 UNT 的 RTL 能力，在 Phase I 里打算怎么分工？两边都能做 RTL，这是资源重叠还是互补？

✻ Cogitated for 1m 5s

❯ 这是互补,我们继续上面的level 3吧                                                                                                          

● Level 3：架构层——多个阵列如何组成系统

  为什么需要 Level 3

  一个 128×128 的 RRAM 阵列能存 16,384 个权重值。但 GPT-2 最小版本有 1.17 亿个参数。

  一个阵列装不下，必须把很多阵列组织成系统。

  ---
  基本单元：Tile

  一个 Tile = 一个 CIM 阵列 + 它的数字控制外围：

  ┌─────────────────────────────────┐
  │           CIM Tile              │
  │  ┌──────────────────────────┐   │
  │  │   RRAM/SRAM 阵列          │   │  ← Level 2（模拟部分）
  │  │   DAC | ADC              │   │
  │  └──────────────────────────┘   │
  │  ┌──────────┐  ┌─────────────┐  │
  │  │ 本地Buffer│  │ Tile Controller│ │  ← Level 3 数字部分
  │  └──────────┘  └─────────────┘  │
  └─────────────────────────────────┘

  Tile Controller 做的事：
  - 控制 DAC 把数字输入转成电压
  - 收集 ADC 输出的数字结果
  - 把结果存入本地 Buffer
  - 等待来自上层的指令

  ---
  多个 Tile 拼成芯片

  ┌──────────────────────────────────────────┐
  │                CIM Chip                  │
  │  ┌────────┐  ┌────────┐  ┌────────┐     │
  │  │ Tile 0 │  │ Tile 1 │  │ Tile 2 │ ... │
  │  └────┬───┘  └────┬───┘  └────┬───┘     │
  │       └───────────┴───────────┘          │
  │              Interconnect（总线）         │
  │       ┌───────────────────────┐          │
  │       │   Global Buffer       │          │
  │       └───────────────────────┘          │
  │       ┌───────────────────────┐          │
  │       │   Global Controller   │          │
  │       └───────────────────────┘          │
  │       ┌───────────────────────┐          │
  │       │   Host Interface      │ ← NVMe/PCIe
  │       └───────────────────────┘          │
  └──────────────────────────────────────────┘

  你们看出来了吗——这个结构和 ZKPU 几乎一样：

  ZKPU：         MSM Core + HDMA + RISC-V SoC + NVMe Interface
  CIM Level 3：  Tile阵列  + DMA  + Controller + Host Interface

  ZKPU 的设计经验直接可以迁移到 CIM 的 Level 3 架构。

  ---
  Level 3 的关键设计决策

  决策 1：如何把大矩阵分配到多个 Tile？（Mapping）

  ResNet-50 的第一个卷积层是 64×3×7×7 = 9408 个权重，远超一个 128×128 Tile。

  选项 A：按列分割
  权重矩阵 W（256×512）
  → Tile 0 存第 0-127 列
  → Tile 1 存第 128-255 列
  → 两个 Tile 并行计算，结果在 Buffer 里相加

  选项 B：按行分割
  → Tile 0 存第 0-127 行（处理输入的前半段）
  → Tile 1 存第 128-255 行（处理输入的后半段）
  → 串行执行，但每个 Tile 只用一次

  不同的 Mapping 策略影响：数据搬运次数、Buffer 占用、Tile 利用率——这是 Level 3 和 Level 4 的交界，也是 co-design 最复杂的地方。

  决策 2：Global Buffer 多大？

  - Buffer 太小 → Tile 算完没地方放结果 → 等待 → 利用率低
  - Buffer 太大 → 面积、功耗增加

  决策 3：Interconnect 拓扑

  Tile 之间怎么连？Bus（总线）简单但有带宽瓶颈，Mesh（网格）并行度高但控制复杂。

  ---
  FPGA 在 Level 3 的具体角色

  FPGA 实现的就是这一层的全部数字部分：

  你们在 FPGA 上用 Verilog 写：
  ├── Tile Controller（控制 DAC/ADC 时序）
  ├── Global Controller（调度哪个 Tile 算什么）
  ├── Buffer（BRAM 实现）
  ├── Interconnect（AXI 总线，和 ZKPU 用的一样）
  └── Host Interface（NVMe，UNT 已经做过）

  模拟计算部分（Level 2）：
  └── 用定点数乘加近似 RRAM 的电流求和
      （这是数字近似，不是真实模拟计算）

  NeuroSim 告诉你：这个架构配置下，真实 RRAM 阵列的精度和功耗是多少。

  FPGA 告诉你：这个架构配置下，数字控制逻辑和软件栈能不能正确工作。

  两个工具互补，缺一不可。

  ---
  三层连起来看一次完整计算

  输入：图片像素值 [128, 255, 63, 200]（数字）

  Level 4（Firmware）：
    "把这个输入发给 Tile 0，计算第 0-127 列的点积"

  Level 3（Controller）：
    → 把输入写入 Global Buffer
    → 通知 Tile 0 开始计算
    → Tile 0 的 Controller 收到指令

  Level 2（电路）：
    → DAC 把 [128,255,63,200] 转成电压
    → 电压施加到 RRAM 行线
    → 电流求和（MAC，自动发生）
    → ADC 把电流转成数字（含量化误差）
    → 结果返回 Tile Controller

  Level 3（Controller 继续）：
    → 把 Tile 0 的结果存入 Global Buffer
    → 通知 Tile 1 做同样的事（处理 128-255 列）
    → 等 Tile 1 完成，把两个结果相加

  Level 4（Firmware）：
    → 把最终结果通过 NVMe 返回给 Host

  ---
  Level 3 清楚了吗？Level 4 是软件栈——Compiler 如何决定"让哪个 Tile 算什么"，这是你们 firmware 背景最直接的战场。继续？

✻ Worked for 46s

❯ 那么我们是否可以直接用neurosim的数据在FPGA上建模一个rram CIM? 这样就用不着真的ADC/DAC之类的(或者只是参考,不用真实实现相关行为)            

● 是的，这完全可行，而且这正是 CIM 研究领域的标准做法。让我说清楚怎么做。

  ---
  FPGA 上的 RRAM CIM 数字行为模型

  每一个 Level 2 的模拟组件，都有对应的数字近似

  ┌─────────────────────┬─────────────────────────────────────────┐
  │      真实硬件       │            FPGA 上的等价实现            │
  ├─────────────────────┼─────────────────────────────────────────┤
  │ RRAM 电导值         │ BRAM 里存的定点数权重                   │
  ├─────────────────────┼─────────────────────────────────────────┤
  │ 电流求和（MAC）     │ DSP Block 做整数乘加（ZKPU 里已经做过） │
  ├─────────────────────┼─────────────────────────────────────────┤
  │ 器件噪声（Level 1） │ 可编程高斯噪声注入（LFSR 随机数生成器） │
  ├─────────────────────┼─────────────────────────────────────────┤
  │ ADC 量化            │ 把累加结果截断到 K bit（一行 Verilog）  │
  ├─────────────────────┼─────────────────────────────────────────┤
  │ DAC                 │ 直接用数字输入，不需要转换              │
  └─────────────────────┴─────────────────────────────────────────┘

  ADC 的数字近似只需要一行代码：
  // 模拟 6-bit ADC：把 16-bit 累加结果截断到 6-bit
  assign adc_output = mac_result[15:10];  // 取高 6 位

  ---
  NeuroSim 和 FPGA 的具体分工

  NeuroSim 的输出                    FPGA 使用方式
  ─────────────────────────────────────────────────
  最优 ADC 精度：6-bit          →  截断位数设为 6
  最优阵列大小：128×128         →  BRAM 分配 128×128
  器件噪声 σ = 0.05            →  噪声注入幅度参数
  预期推理精度损失：2.3%        →  FPGA 实测精度对比验证

  工作流：
  Step 1: AI（ML模型）在 NeuroSim 上做设计空间搜索
          → 找到最优 (阵列大小, ADC精度, 权重精度) 组合

  Step 2: 把这个组合的参数输入 FPGA 行为模型
          → 修改 BRAM 大小、截断位数、噪声参数

  Step 3: 在 FPGA 上跑真实工作负载（比如 ResNet 推理）
          → 验证 firmware 和 software stack 是否正确
          → 测量真实数据吞吐量

  Step 4: 对比 NeuroSim 预测精度 vs FPGA 实测精度
          → 这就是 go/no-go 指标之一

  ---
  这个方法给你们的具体优势

  比纯 NeuroSim 强的地方：
  - 可以跑真实工作负载的完整数据流
  - 可以测试 firmware 和 host interface（NVMe，UNT 已经做过）
  - 可以验证 compiler/mapping 生成的指令是否正确执行
  - 有真实的时序行为（latency、throughput）

  ADC contractor 的价值重新定位：
  - 不需要他帮你造真实 ADC
  - 需要他提供真实 SRAM CIM 的器件参数 → 让 NeuroSim 仿真更可信
  - 他的价值是数据来源，不是硬件实现

  ---
  Phase I 的完整技术图景

  AI 搜索层（UNT ML）
      ↓ 输出最优架构参数
  NeuroSim 验证层（精度/功耗预测）
      ↓ 参数输入
  FPGA 行为模型（公司 RTL + UNT Chipyard 经验）
      ↓ 上面跑
  Firmware + Driver（公司 + UNT NVMe 经验）
      ↓ 连接
  Host 工作负载（存储相关计算，UNT NDP 背景）

  Phase I 的 go/no-go 指标可以是：

  ▎ "AI-driven 设计空间搜索找到的最优配置，在 FPGA 行为模型上实测 TOPS/W 比基线（非 AI 优化的默认配置）提升 X%，推理精度损失控制在 Y% 以内"

  这是完全可量化、9 个月内可交付的指标。

  ---
  现在你对整个技术链条清楚了吗？如果清楚了，我们可以开始讨论你要怎么写这篇申报笔记了。

✻ Worked for 51s

❯ 我其实好奇 我们的NVMe算是我们这套东西的一个唯一创新点,其他的东西应该别的做CIM的人也在做了,那NVMe有用吗在这里                              

● 这是一个很好的自我审视。让我诚实地分析。

  ---
  NVMe 在 CIM 里是不是真正的创新点？

  先看现有 CIM 研究用什么接口

  学术界 CIM 论文（典型）：
    - 片内：AXI 总线
    - 片外：PCIe（FPGA 原型）
    - ASIC：自定义专有接口

  你们：NVMe（标准化 NVM 协议，PCIe 之上）

  在 CIM 领域用 NVMe 的研究极少——这确实是差异化，但需要想清楚为什么用它比不用更好。

  ---
  NVMe 在 CIM 里真实有用的地方

  有价值的：

  1. 权重持久化：CIM 的核心是把权重存在 NVM 里。NVMe 本来就是管 NVM 读写的协议，自带磨损均衡、坏块管理——你们的 storage reliability
  背景在这里真的有用
  2. 大模型支持：GPT-4 这类模型权重超过 100GB，片上 SRAM 装不下。NVMe 可以从外部 NVM 流式加载权重——这是 AXI 接口做不到的
  3. 数据中心集成：NVMe 设备插标准 PCIe 槽，不需要定制驱动，ZKPU 已经证明了这条路
  4. Scale-out：ZKPU 论文里提到的 NVMe P2P——多个 CIM 加速器之间可以直接通信，不经过 CPU

  说不通的地方：

  推理时的核心计算（输入流进来，输出流出去）对 latency 要求极高。NVMe 的协议开销比直接 AXI 大——这个场景下 NVMe 反而是负担。

  ---
  真正的问题是：你们的创新定位在哪一层？

  创新层次               你们的情况
  ─────────────────────────────────────────
  器件层（新型 NVM）     ❌ 没有
  电路层（新型 ADC）     ❌ 没有（contractor 也不可控）
  架构层（新型 CIM 设计） △ 通过 AI co-design 优化，但别人也在做
  软件层（Compiler）     △ 有能力但还没做
  接口层（NVMe + CIM）   ✅ 这是你们独有的，但是系统集成创新
  AI 方法（surrogate model + 优化）✅ 这才是 Focus Area C 要的核心

  ---
  我的判断（供你参考，决策是你的）

  NVMe 不是这个 proposal 的核心创新，但可以是可行性和实用性的论据：

  ▎ "我们的 AI co-design 框架产出的 CIM 架构，通过 NVMe 接口集成进标准服务器基础设施，无需定制驱动，降低部署门槛"

  这样 NVMe 是系统集成层面的贡献，而不是和别人争 CIM 计算本身的创新。

  核心创新仍然应该是：AI-driven 的 hardware-software co-design 方法本身。

  ---
  现在你想清楚了吗？你们整个方案里，你认为最难被别的团队复制的部分是什么？

✻ Brewed for 49s

❯ 你觉得呢?最难被别的团队复制的部分是什么                                                                                                   

● 你问我的判断，我直说。

  从纯技术角度，你们没有任何单点是别人无法复制的。

  AI co-design、FPGA behavioral model、NeuroSim——做 CIM 的团队都在用。NVMe 接口独特但门槛不高，别人想做随时能做。

  ---
  但有一个组合是真正难以复制的

  做 CIM 的团队：          懂硬件，不懂存储工作负载
  做存储系统的团队：        懂存储，不懂 CIM 硬件
  你们：                   两者都有

  具体来说：

  其他 CIM 团队的目标负载：ResNet、BERT、GPT——所有人都在卷神经网络推理。

  你们独有的视角：你们知道存储系统里哪些计算是真正的瓶颈——LSM-tree compaction、erasure coding、KV store 的 index lookup。这些计算：
  - 大量矩阵运算（erasure coding 本质是有限域上的矩阵乘法）
  - 目前没人用 CIM 去加速
  - 你们的 NDP 论文已经证明"把这些计算卸载到存储侧"是有价值的

  NVMe 在这里的真实意义：不是"接口创新"，而是"让 CIM 加速器自然地成为存储系统的一部分"——weights 存在 NVM 里，通过 NVMe
  管理，工作负载也是存储相关的计算。这是一个自洽的故事，别的纯硬件团队讲不了。

  ---
  但我必须指出一个问题

  这个"存储工作负载 + CIM"的角度，我们今天还没有想清楚：

  哪个具体的存储计算，用 CIM 做比 CPU/GPU 有显著优势，而且 9 个月内能证明？

  Erasure coding？LSM-tree compaction？还是别的？

  这个问题没有答案，上面说的"最难复制的优势"就是空的。这才是你们现在真正需要想清楚的事。

✻ Worked for 37s

❯ 你给建议呢?                                                                                                                               

● 好，我直说我的分析。先评估几个候选，再给结论。

  ---
  候选工作负载评估

  Erasure Coding（你们发表过相关论文）

  计算本质：Galois Field 矩阵乘法（GF(2^8)）
  CIM 的问题：GF 运算是 XOR，不是加法
             CIM 做的是实数域的电流求和
             两者根本不匹配
  结论：❌ 技术上讲不通

  LSM-tree Compaction（NDP 论文的目标）

  计算本质：排序、合并、比较
  CIM 的问题：排序是顺序操作、不规则访问模式
             CIM 擅长的是密集矩阵运算
             这是 NDP 的场景，不是 CIM 的场景
  结论：❌ 错误的工具用在错误的地方

  Vector Similarity Search（向量检索）

  计算本质：内积/余弦相似度 = 向量点积 = 矩阵乘法
  CIM 的问题：完美匹配，没有问题
  存储连接：向量存在 NVM 里，NVMe 读取，CIM 计算
  市场：RAG、推荐系统、向量数据库（Pinecone、Weaviate）
  UNT 连接：LLM privacy 论文 + 存储系统背景
  结论：✅ 技术最匹配，市场最热

  用 CIM 跑存储管理的 ML 模型

  计算本质：神经网络推理 = 矩阵乘法 = CIM 完美匹配
  具体场景：把 UNT 自己的 disk health monitoring ML
           直接跑在嵌入存储设备的 CIM 加速器上
           权重永久存在 NVM 里，不用每次从 DRAM 加载
  UNT 连接：直接——他们自己造的 ML 模型跑在自己造的硬件上
  结论：✅ 叙事最自洽，但市场规模较小

  ---
  我的建议

  主攻：Vector Similarity Search

  理由：

  技术上：向量检索的核心计算就是大量向量点积，天然是 CIM 的强项，不需要任何适配。

  叙事上：
  "AI 工作负载（RAG、推荐系统）的瓶颈
   越来越在于从存储里检索向量
   我们用 AI co-design 出一个 CIM 架构
   直接在 NVM 存储侧做向量检索
   通过 NVMe 接口无缝集成进现有数据中心"

  这个故事把你们所有的背景串起来了：
  - CIM 做计算
  - NVM 存向量
  - NVMe 做接口
  - UNT 的存储 + ML 背景
  - 公司的 RTL + Firmware

  对 DoE 的意义：DoE 明确提到"rapid growth of domestic data centers"——向量检索是数据中心 AI 基础设施的核心需求。

  ---
  但有一件事只有你们能验证

  向量检索这个场景，9 个月内你们能交付什么具体的 demo？

  比如："在 FPGA 行为模型上，对 100 万维度的向量库，AI 优化的 CIM 架构比 CPU baseline 快 X 倍，能耗低 Y 倍"——这个数字现实吗？

  这是你们需要跟 UNT 的教授确认的事。

✻ Baked for 53s

❯ 我找到一篇 @../doe-genesis/CQ-CiM: Hardware-Aware Embedding Shaping for Robust.pdf                                                        
  的论文,好像是有关于这个方向的,那我们要做的东西将会是什么样子的?                                                                           

● 先读这篇论文。

  Read 1 file (ctrl+o to expand)

● 读完了。这篇论文对你们来说是一个重要的发现。让我把它说清楚。

  ---
  CQ-CiM 做了什么

  问题：RAG 系统的 embedding 向量是高精度（FP32）、高维度（384D+），但 CIM 阵列只能支持低精度（1-2
  bit）、低维度。两者之间有一个"representation gap"。

  他们的解法：一个软件框架，联合优化：
  原始 embedding（384D, FP32）
      ↓ LoRA adapter（压缩维度）
      ↓ 噪声注入训练（模拟 CIM 器件噪声）
      ↓ N2UQ 量化（适配 1-2 bit CIM 精度）
  CIM 兼容 embedding（128D, 2-bit）
      ↓ 在 FeTET CIM crossbar 上做 MIPS 检索

  他们没有做的事：

  CQ-CiM 做的：
    把 embedding 适配到【已知固定的】CIM 硬件

  CQ-CiM 没有做的：
    这个 CIM 硬件本身应该怎么设计？
    - 用 SRAM、RRAM 还是 FeTET？
    - 阵列多大？
    - ADC 几个 bit？
    - Tile 怎么组织？
    - 硬件和软件如何联合优化？

  论文里明确说：这些硬件参数是固定的约束条件，不是优化对象。

  ---
  这篇论文对你们意味着什么

  好消息：CQ-CiM 证明了"CIM 做 RAG 向量检索"这个方向是真实、有价值的——你们不需要再论证这件事了，引用这篇论文就够了。

  你们的位置：

  CQ-CiM：      硬件固定 → 优化软件（embedding 适配硬件）
  你们要做的：   AI 驱动 → 同时优化硬件+软件（co-design）

  具体来说：
  - CQ-CiM 发现不同 CIM 架构（SRAM/RRAM/FeTET，不同 bit 精度）对检索精度影响很大
  - 但没有工具告诉你：针对 RAG 这个工作负载，什么样的 CIM 硬件配置是最优的
  - 这正是你们的 AI co-design 框架要填的空白

  ---
  你们的方案现在有了一个清晰的形状

  输入：RAG 工作负载特征（query 分布、corpus 规模、精度要求）
    ↓
  AI co-design 框架（UNT ML + NeuroSim）：
    同时搜索：
    - 硬件空间：阵列大小、ADC 精度、NVM 类型
    - 软件空间：embedding 压缩率、量化策略
    找到 Pareto 最优的硬件+软件组合
    ↓
  FPGA 行为模型（公司 RTL）：
    实现最优硬件配置，验证软件栈
    ↓
  go/no-go 指标：
    "AI co-design 出的最优配置，检索精度比 CQ-CiM 的
     固定硬件假设提升 X%，同等精度下功耗降低 Y%"

  ---
  现在有一个问题需要你判断：

  CQ-CiM 用的是 FeTET（铁电 FET），你们打算用什么类型的 NVM？SRAM 最成熟，RRAM 是你们 ADC contractor
  做过的——这个选择会影响你们整个实验的可行性。

✻ Cogitated for 1m 3s

❯ 等一下?你说"他们用的FeFET",也就是说他们有一个真实的硬件?                                                                                  

● 这是一个很重要的观察。让我回到论文里确认。

  Read 1 file (ctrl+o to expand)

● 是的，他们有真实的硬件——但要看清楚他们用它做了什么。

  ---
  他们的真实硬件是什么

  Figure 2 的说明写得很清楚：

  ▎ "Experimental characterization and functionality of the FeTET-based crossbar array in 28nm CMOS. (b) fabricated die photograph, (c)
  ▎ measured bitline current accumulation, (d) programmed 2-bit multi-level FeTET operation of 50 devices"

  他们有一块真实流片的 FeTET crossbar 芯片，在 28nm 工艺上制造的。

  ---
  但他们用这块芯片做了什么

  Table 1 的注释说：

  ▎ "device parameters are derived from measured FeTET and ReRAM arrays, ensuring that the simulated noise closely reflects real CIM
  ▎ hardware behavior"

  然后他们所有的 RAG 实验：

  ▎ "By default, experiments are run on an NVIDIA A10 GPU"

  结论：

  他们的芯片用途：
    测量器件噪声参数（Vt分布、σ值）→ 填入软件模型

  他们的 RAG 系统实验：
    全部在 GPU 上跑软件仿真，不是在真实 CIM 上

  他们没有做的：
    FPGA 原型
    完整系统的 hardware-software 集成
    真实工作负载在 CIM 硬件上端到端运行

  ---
  这对你们意味着什么

  你们的劣势：没有自己的流片芯片，无法自己测量器件参数。

  但这个劣势是可以绕过的：
  - CQ-CiM 这篇论文已经公开了 FeTET 的器件参数（Table 1）
  - NeuroSim 论文也有 RRAM、SRAM 的实测参数
  - ADC contractor 有 SRAM CIM 的第一手测量数据

  用已发表的器件参数校准 NeuroSim，是完全合规的学术做法。

  ---
  更重要的是：你们比 CQ-CiM 更"硬件"

  CQ-CiM：         流片芯片（用于量噪声）+ GPU 软件实验
  你们计划：        发表参数校准 NeuroSim + FPGA 硬件原型

  CQ-CiM 没有 FPGA 实现
  CQ-CiM 没有 hardware-software 集成
  CQ-CiM 没有 AI-driven 硬件架构搜索

  你们的 FPGA 行为模型反而是比 CQ-CiM 更接近真实系统的验证。

  ---
  现在你们整个方案的轮廓已经很清楚了。你觉得是时候开始写那篇申报笔记了吗？

✻ Churned for 1m 10s

❯ 所以整体的流程就是:用neurosim的参数作为实现标准,运用ZKPU中的DSP等相关的硬件模块实现矩阵乘法,用NVMe作为与主机的交互(因为确实现在RAG        
  database就是在SSD中,但是我们不用接flash,直接FPGA上面的DRAM即可),对吗?                                                                     

● 大方向对，但缺了一个关键步骤。让我把完整流程说清楚：

  ---
  你描述的流程（正确的部分）

  NeuroSim 参数
      ↓
  FPGA（DSP 做 MAC + DRAM 存 embedding + NVMe 接主机）

  这个理解是对的，而且 NVMe + FPGA DRAM 的理由很清晰：

  ▎ RAG 的向量数据库现实中就在 SSD 里 → NVMe 是自然接口
  ▎ Phase I 不需要真接 Flash → FPGA 上的 DRAM 模拟存储

  ---
  缺少的那一步：AI Co-design

  你描述的流程里，NeuroSim 直接跳到了 FPGA 实现。但中间缺了让整个 proposal 成立的核心：

  NeuroSim 参数（器件特性）
      ↓
  【AI Co-design 搜索】← 这是 Focus Area C 要的核心
    问题：针对 RAG 向量检索，什么样的 CIM 配置最优？
    搜索空间：阵列大小 × ADC 精度 × 向量压缩率 × Tile 数量
    AI 方法：用少量 NeuroSim 仿真训练 surrogate model
            用 Bayesian Optimization 找 Pareto 最优点
    输出：最优的 (阵列大小=128×128, ADC=6bit, 压缩=128D) 等具体参数
      ↓
  FPGA 实现（用 AI 找到的最优参数）
    - DSP Block：做定点数 MAC（模拟 CIM 电流求和）
    - 截断到 6-bit：模拟 ADC 量化
    - DRAM：存 128D 压缩后的 embedding 向量
    - NVMe 接口：主机发 query → FPGA 返回 Top-K 结果
      ↓
  验证
    NeuroSim 预测的精度/功耗 vs FPGA 实测吞吐量
    对比 CQ-CiM（固定硬件）vs 你们（AI 优化硬件）

  ---
  你们和 CQ-CiM 的分工现在很清晰

  CQ-CiM 做的：          你们做的（互补）：
  硬件固定               AI 搜索最优硬件
  embedding 适配硬件     硬件+软件联合优化
  GPU 软件验证           FPGA 硬件原型验证
  器件参数自己测量        用 CQ-CiM 发布的参数 + NeuroSim

  ---
  一个需要你确认的细节

  ZKPU 用 DSP 做的是 374-bit 大整数乘法（椭圆曲线运算），CIM 需要的是 6-8bit 定点数 MAC——简单得多，你们的 RTL 工作量比 ZKPU 小很多。

  这对 Phase I 9 个月的可行性是好消息。

  现在这个技术图景你觉得清楚了吗？如果清楚了，我们可以开始你写申报笔记了。

✻ Crunched for 48s

❯ 但是CQCIM不是做了很多AI的东西吗? 我好奇CQCIM做了什么创新点                                                                                

● 好问题。让我把 CQ-CiM 的 AI 创新点说清楚，这样你才能看清楚你们的位置。

  ---
  CQ-CiM 的 AI 创新

  他们做的全部 AI 都在模型/软件层面，解决一个问题：

  ▎ "如何把高精度、高维度的 embedding 向量，变成 CIM 硬件能接受的低精度、低维度形式，同时保持检索精度？"

  三个组件联合训练：

  原始 embedding（384D, FP32）
      ↓
  ① LoRA Adapter
    借用已有技术（Hu et al. 2021）
    用低秩矩阵微调 embedding 模型，不改全部参数
      ↓
  ② Dense 压缩头（384D → 128D）
    一个小 MLP，学习降维
    创新：用对比学习+重建损失联合训练
      ↓
  ③ 噪声注入（训练时加入器件噪声）
    用真实 FeTET 测量的噪声分布
    让 embedding 学会"抗噪"
      ↓
  ④ N2UQ 量化头（FP → 1-2 bit）
    借用已有量化技术
    学习非均匀量化阈值，比固定截断更好

  他们真正的创新：把这四个组件端到端联合训练。之前的方法是分开优化维度压缩和量化，CQ-CiM 证明联合训练效果更好。

  ---
  他们的 AI 做了什么、没做什么

  做了：
    ✅ 如何压缩 embedding 维度适配 CIM
    ✅ 如何量化 embedding 到 1-2 bit
    ✅ 如何让 embedding 对器件噪声鲁棒

  没做：
    ❌ CIM 硬件本身应该怎么设计
    ❌ 阵列大小应该是多少
    ❌ ADC 应该几个 bit
    ❌ 用什么 NVM 类型
    ❌ 硬件和软件如何联合优化

  他们的 AI 的输入是"已知的 CIM 硬件约束"，不是优化对象。

  ---
  现在你们的定位非常清晰

  CQ-CiM 的 AI：          你们的 AI：
  给定硬件 → 优化软件      AI 同时优化硬件+软件

  "我的 CIM 是 128×128、   "什么样的 CIM 配置
   2-bit，embedding 怎么    对 RAG 最优？
   压缩适配它？"            阵列大小、ADC精度、
                           embedding 压缩率
                           一起搜索"

  两者是互补关系，不是竞争：

  - CQ-CiM 解决了"给定硬件，软件怎么适配"
  - 你们解决"硬件本身应该长什么样"
  - 你们的工作完成后，CQ-CiM 的方法可以直接运行在你们 AI 找到的最优硬件上

  ---
  这个定位清楚了吗？现在你对整个技术方向有没有足够的理解，可以开始写申报笔记了？

✻ Cogitated for 45s

❯ 我觉得我们可以回头来看一下要求,然后一个一个做一下对照: AI-Driven Architecture Design (ASCR)                                               
  Develop and apply AI-based methodologies to model, prototype, integrate                                                                   
  hardware and software development in the design of next-generation computing                                                              
  architectures, enabling optimization of complex hardware/software interactions, multi-                                                    
  scale systems modeling, and identification of highly efficient, application-specific                                                      
  computing architectures.                                                                                                                  

● 好，我们逐句拆解。每一个关键词组对照你们有什么、缺什么。

  ---
  逐句对照

  1. "AI-based methodologies"

  要求：用 AI 方法驱动整个设计过程

  你们有：
  - Surrogate model（用少量 NeuroSim 仿真数据训练）
  - Bayesian Optimization / RL 搜索设计空间
  - UNT 有 ML 背景（disk health monitoring 用的就是这类方法）

  缺口：具体用什么 AI 方法还没确定。Surrogate model 的输入输出是什么？模型结构是什么？这个细节在 proposal 里需要说清楚。

  ---
  2. "to model"

  要求：建立系统模型

  你们有：
  - NeuroSim V1.5 覆盖器件→电路→架构→系统全链条
  - CQ-CiM 发布的 FeTET/RRAM 器件参数作为输入
  - ADC contractor 可提供 SRAM CIM 实测参数

  缺口：NeuroSim 是别人的工具，你们的贡献是"用它+AI 做搜索"，不是建模工具本身。需要说清楚你们在 modeling 上的具体贡献是什么。

  ---
  3. "prototype"

  要求：构建原型

  你们有：
  - FPGA 行为模型（VCU118，ZKPU 已验证这条路）
  - RTL 实现 CIM Tile 的数字近似
  - NVMe 接口（ZKPU 直接复用）

  这是你们最强的部分：CQ-CiM 没有 FPGA 原型，你们有。✅

  ---
  4. "integrate hardware and software development"

  要求：硬件开发和软件开发的集成

  你们有：
  硬件侧（公司 RTL）：CIM Tile 的数字行为模型
  软件侧（公司 Firmware + UNT）：NVMe driver、embedding 压缩、query 处理
  集成证明：ZKPU 已经做过完整的 RTL + Firmware + NVMe 集成

  这是你们第二强的部分。✅

  ---
  5. "next-generation computing architectures"

  要求：下一代计算架构

  你们有：CIM（Compute-in-Memory）是公认的 beyond-Moore 路线之一

  不需要额外论证，引用 DOE 自己的 Challenge 9 描述即可。✅

  ---
  6. "optimization of complex hardware/software interactions"

  要求：优化硬件软件交互

  你们有：
  - CIM 阵列参数（硬件）和 embedding 压缩率/量化（软件）联合优化
  - 这正是 CQ-CiM 没做、你们要做的

  这是你们最核心的差异化。✅

  ---
  7. "multi-scale systems modeling"

  要求：多尺度系统建模

  你们有：
  器件尺度：RRAM/FeTET 电导分布（NeuroSim Level 1）
  电路尺度：ADC 量化、阵列噪声（NeuroSim Level 2）
  架构尺度：Tile 组织、Buffer、Controller（FPGA）
  系统尺度：RAG 端到端检索精度（应用层验证）

  这个词组实际上是你们的强项，因为 NeuroSim + FPGA 的组合天然覆盖了四个尺度，只是需要在 proposal 里明确说出来。✅

  ---
  8. "identification of highly efficient, application-specific computing architectures"

  要求：找到针对特定应用的高效架构

  你们有：
  - 特定应用：RAG 向量检索（有 CQ-CiM 作为 related work 支撑）
  - AI 搜索找到针对这个应用的最优 CIM 配置
  - "application-specific"是你们区别于通用 CIM 研究的关键词

  这是叙事的终点。✅

  ---
  对照总结

  ┌──────────────────────────────────┬──────────────────────────┬───────────────────────────┐
  │               要求               │      你们的覆盖程度      │         最大风险          │
  ├──────────────────────────────────┼──────────────────────────┼───────────────────────────┤
  │ AI-based methodologies           │ △ 方向对，细节待定       │ 需要说清楚具体 AI 方法    │
  ├──────────────────────────────────┼──────────────────────────┼───────────────────────────┤
  │ model                            │ ✅ NeuroSim + 实测参数   │ 贡献是使用不是创建        │
  ├──────────────────────────────────┼──────────────────────────┼───────────────────────────┤
  │ prototype                        │ ✅ FPGA（ZKPU 证明可行） │ 是数字近似，非真实模拟    │
  ├──────────────────────────────────┼──────────────────────────┼───────────────────────────┤
  │ H/W + S/W integration            │ ✅ ZKPU 直接证明         │ 无                        │
  ├──────────────────────────────────┼──────────────────────────┼───────────────────────────┤
  │ next-gen architecture            │ ✅ CIM 本身              │ 无                        │
  ├──────────────────────────────────┼──────────────────────────┼───────────────────────────┤
  │ H/W-S/W interaction optimization │ ✅ 核心差异化            │ 需要量化                  │
  ├──────────────────────────────────┼──────────────────────────┼───────────────────────────┤
  │ multi-scale modeling             │ ✅ 四个尺度都有          │ 需要在 narrative 里点出来 │
  ├──────────────────────────────────┼──────────────────────────┼───────────────────────────┤
  │ application-specific             │ ✅ RAG 向量检索          │ 无                        │
  └──────────────────────────────────┴──────────────────────────┴───────────────────────────┘

  ---
  现在最需要你想清楚的一件事：

  "AI-based methodologies"那一栏，具体的 AI 方法是什么？这是 Criterion 1（Scientific
  Merit）评审会第一个追问的地方。你们现在能回答这个问题吗？

✻ Churned for 47s

❯ 我觉得这种搜索问题应该用一种强化学习的方法来解决吧                                                                                        

● 这是一个值得仔细想的问题。RL 是一种选择，但我需要直接说：对这个具体问题，RL 可能不是最合适的工具。

  ---
  这个问题的本质

  你们要搜索的设计空间：

  参数组合：
  - 阵列大小：32×32 / 64×64 / 128×128 / 256×256
  - ADC 精度：1 / 2 / 4 / 6 / 8 bit
  - NVM 类型：SRAM / RRAM / FeTET
  - Embedding 维度：64 / 128 / 256
  - 量化精度：1 / 2 / 4 bit
  ...

  目标：找到 TOPS/W 和检索精度的 Pareto 最优点

  这是一个在固定参数空间里找最优点的问题，不是一个序列决策问题。

  ---
  RL 的问题

  RL 擅长的场景：
  ✅ 序列决策（每步动作影响下一步状态）
  ✅ AlphaChip：芯片布局（放置每个模块的顺序有依赖关系）
  ✅ 编译器优化（每个变换影响后续可用变换）

  用在你们这个问题上的缺陷：
  ❌ 设计空间里的参数之间没有"时序依赖"
     先选 ADC 精度还是先选阵列大小，结果一样

  ❌ 极度样本低效
     RL 需要数千到数万次评估才能收敛
     每次 NeuroSim 仿真需要几分钟
     数万次 = 不可行

  ❌ 多目标优化（精度 vs 功耗）RL 处理起来很复杂

  ---
  更合适的工具：Bayesian Optimization

  这个问题和 **Neural Architecture Search（NAS）**本质相同——都是在离散参数空间里找最优硬件配置。NAS 领域的标准方法是：

  Bayesian Optimization（BO）的优势：

  1. 样本高效：只需 50-200 次 NeuroSim 评估
     （RL 需要数万次）

  2. 专为"黑盒、评估代价高"的问题设计
     NeuroSim 正是这类问题

  3. 天然支持多目标（Pareto front）
     直接找 TOPS/W vs 精度的权衡曲线

  4. 有成熟库：BoTorch（Meta）、Ax、Optuna
     UNT 团队不需要从零实现

  实际流程：
  Step 1: 随机采样 20 个配置，跑 NeuroSim，得初始数据
  Step 2: 用 Gaussian Process 拟合 surrogate model
  Step 3: 用 acquisition function 选下一个最有价值的配置
  Step 4: 跑 NeuroSim，更新 surrogate model
  Step 5: 重复 Step 3-4，约 50-100 次后收敛
  Step 6: 输出 Pareto 最优配置集合

  ---
  RL 不是完全错的

  如果你们的问题扩展到编译器层面——比如"如何把 RAG 的 embedding 计算序列映射到 CIM Tile 上"——这个 mapping 和 scheduling 问题是序列决策，RL
  在这里更合适。

  参数空间搜索（CIM 架构选择）→ Bayesian Optimization
  Mapping/Scheduling（软件栈）  → RL 或启发式算法

  ---
  我的问题

  UNT 的 ML 团队，他们平时用的是什么工具？有没有用过 BO 或者 NAS 相关的框架？

  这个答案会决定 "AI-based methodology" 那个栏目里，你们能写什么是真实可交付的。

✻ Brewed for 50s

❯ 我们对这些都没有涉及,不过你说软件层面的mapping,我感觉是不是我们的prototype这一步也需要做阿                                                

● 对，你观察到了一个重要的点。让我把这个想清楚。

  ---
  RAG 的 Mapping 到底有多复杂

  先看 RAG 向量检索的计算本质：

  存储端（Corpus）：
    100万个 embedding 向量，每个 128D
    → 存成 CIM 的权重矩阵

  查询端（Query）：
    1个 query embedding，128D
    → 作为 CIM 的输入电压

  操作：
    query × corpus_matrix = 100万个点积（同时并行）
    → 找出最大的 Top-K 个结果

  这个操作本质上就是一次大型矩阵-向量乘法，映射到 CIM 非常直接，不需要 RL。

  ---
  但 Mapping 仍然是真实的工作

  100 万个向量装不进一个 Tile，需要固件来处理：

  Corpus：1M × 128D 矩阵
  一个 128×128 Tile：只能存 128 × 128 个值
  需要：1M / 128 = 7812 个 Tile 的容量

  Firmware 需要做的：
  ① 把 corpus 分块存入多个 Tile（数据加载）
  ② 对同一 query，依次或并行激活各 Tile
  ③ 收集各 Tile 的部分点积结果
  ④ 聚合后排序，返回 Top-K
  ⑤ 通过 NVMe 把结果发回 Host

  这正是 ZKPU 做过的事情的 CIM 版本——不是 RL，是确定性的固件调度逻辑。

  ---
  Phase I Prototype 的完整构成

  所以你是对的，prototype 需要包括三个部分：

  ┌─────────────────────────────────────────────┐
  │  Phase I Prototype                          │
  │                                             │
  │  ① AI 搜索层（UNT ML）                      │
  │     Bayesian Optimization + NeuroSim        │
  │     输出：最优 (阵列大小, ADC精度, 向量维度)  │
  │                    ↓                        │
  │  ② 硬件层（公司 RTL）                        │
  │     FPGA 上的 CIM 行为模型                   │
  │     - DSP 做 MAC                            │
  │     - DRAM 存 corpus embeddings             │
  │     - 截断模拟 ADC 量化                      │
  │                    ↓                        │
  │  ③ 软件层（公司 Firmware + UNT）             │
  │     - Corpus 分块加载固件                    │
  │     - Query 调度与 Tile 激活                 │
  │     - 部分结果聚合与 Top-K 排序              │
  │     - NVMe 接口（ZKPU 直接复用）             │
  └─────────────────────────────────────────────┘

  ---
  和 Focus Area C 的对应

  "model"      → ① NeuroSim + surrogate model
  "prototype"  → ② FPGA 行为模型
  "integrate hardware and software" → ② + ③ 联合工作
  "AI-based"   → ① Bayesian Optimization

  三层都有，而且你们三层都有对应的真实能力：

  ① UNT ML 背景 → 能做 BO + surrogate model
  ② 公司 RTL    → 能做 FPGA CIM 行为模型
  ③ 公司 Firmware + UNT NVMe 经验 → 能做调度固件

  ---
  现在你们的 Phase I 技术方案是完整的。

  我想问你一个 go/no-go 的问题：

  这三层里，9 个月内哪一层是你们最不确定能完成的？
我其实很好奇阿,这个具体的计算是如何发生的?我觉得你需要举一个例子,比如我们之前在MSM中做的东西,其实就是通过bucket                           
  algorithm,对大数乘法进行取余操作后在field内向加,本质上是一个深度pipeline,这个RAG的搜索的计算长什么样子呢?                                 

● 好，用你熟悉的方式来讲。

  ---
  MSM vs RAG MIPS：两个计算的对比

  MSM 你们做的：
  输入：n 个标量 s_i，n 个椭圆曲线点 P_i
  目标：计算 Σ s_i × P_i

  难点：
  - 点加法有数据依赖（bucket accumulation 是串行的）
  - 374-bit 大整数运算，进位链很长
  - 需要深度 pipeline 来隐藏延迟

  RAG 向量检索：
  输入：1 个 query 向量 q（128维）
  存储：M 个 corpus 向量 E_1...E_M（每个 128维）
  目标：计算 dot(q, E_i) 对所有 i，找最大的 Top-K

  难点：
  - 几乎没有数据依赖（每列完全独立）
  - 只需要 8-bit 定点数乘加，比 374-bit 简单太多
  - 主要挑战是规模（M 可以是 100 万）

  这个计算比 MSM 简单得多。

  ---
  具体的计算长什么样

  假设 corpus 有 4 个向量，每个 4 维（简化）：

  第一步：把 corpus 存成 CIM 的权重矩阵

           E1    E2    E3    E4    ← 4 个 corpus 向量（列）
  Row 0:  [0.9] [-0.5] [0.7] [0.1]  ← 第 0 维
  Row 1: [-0.2] [0.7] [-0.4] [0.9]  ← 第 1 维
  Row 2:  [0.4] [-0.3] [0.6] [-0.2] ← 第 2 维
  Row 3:  [0.1] [0.8] [0.3] [0.5]   ← 第 3 维

  这是一次性的——corpus 不变时权重不需要重写。

  第二步：query 作为输入，同时施加到所有行

  query q = [0.8, -0.3, 0.5, 0.2]

  Row 0 施加 V = 0.8
  Row 1 施加 V = -0.3  （负值用差分对处理）
  Row 2 施加 V = 0.5
  Row 3 施加 V = 0.2

  第三步：列电流自动求和（物理并行）

  Col 0 的电流 = 0.8×0.9 + (-0.3)×(-0.2) + 0.5×0.4 + 0.2×0.1
               = 0.72 + 0.06 + 0.20 + 0.02 = 1.00  → dot(q, E1)

  Col 1 的电流 = 0.8×(-0.5) + (-0.3)×0.7 + 0.5×(-0.3) + 0.2×0.8
               = -0.40 - 0.21 - 0.15 + 0.16 = -0.60 → dot(q, E2)

  Col 2 的电流 = 0.8×0.7 + (-0.3)×(-0.4) + 0.5×0.6 + 0.2×0.3
               = 0.56 + 0.12 + 0.30 + 0.06 = 1.04  → dot(q, E3)

  Col 3 的电流 = -0.19 → dot(q, E4)

  4 个点积同时完成，一个时钟周期。

  第四步：ADC 量化，找 Top-K

  数字结果：[1.00, -0.60, 1.04, -0.19]
  Top-1：E3（相似度 1.04）← 返回给 LLM 作为上下文

  ---
  和 MSM 的本质区别

  MSM（ZKPU）：               RAG MIPS（你们要做的）：
  ─────────────────────────   ──────────────────────────
  374-bit 大整数乘法           8-bit 定点数乘法
  有限域取模（昂贵）            普通整数加法（便宜）
  bucket 之间有依赖            各列完全独立，无依赖
  深度 pipeline（必须）         浅 pipeline（可选）
  计算是瓶颈                   规模（M 的大小）是瓶颈

  结论：这个计算在 RTL 层面比 ZKPU 简单很多。

  ---
  在 FPGA 上长什么样

  ZKPU 里你们已经有了：

  HDMA → Input FIFO → Scheduler → Adder → Output FIFO → DRAM

  CIM 行为模型的 RTL 结构：

  NVMe → Query Buffer → MAC Array → ADC模型（截断）→ Top-K排序 → NVMe
                ↑
         Corpus DRAM（预加载 corpus embeddings）

  MAC Array 的核心：

  // 每列独立计算，完全并行
  // 用 FPGA DSP block（和 ZKPU 一样的硬件资源）

  for col in 0..COLS:
      acc = 0
      for row in 0..ROWS:
          acc += query[row] * weight[row][col]  // DSP 做乘加

      // ADC 量化模型：截断到 6-bit
      output[col] = acc[MSB -: 6]

  ZKPU 里你们已经做过 Montgomery 乘法（374-bit），这个 8-bit MAC 轻松太多了。

  ---
  那 pipeline 在哪里

  RAG MIPS 没有 MSM 那种深度 pipeline 的必要，但有另一种并行结构：

  时间轴：
  Cycle 1：Tile 0 处理 corpus[0..127]     同时 Tile 1 处理 corpus[128..255]
  Cycle 2：Tile 0 处理 corpus[256..383]   同时 Tile 1 处理 corpus[384..511]
  ...

  100 万个向量 / 128 个 Tile = 7812 轮
  每轮 1 个 CIM 周期

  Firmware 做的就是协调这 7812 轮的调度，和 ZKPU 里 RISC-V 固件协调 bucket accumulation 的角色一样。

  ---
  现在这个计算在你脑子里清楚了吗？

✻ Cooked for 1m 27s

❯ 所以还是一个深度pipeline来模拟CIM? 那我们这个比GPU好在什么地方?                                                                           

● 这是一个非常关键的问题，而且你问到了整个提案最需要想清楚的地方。

  直接回答：你们的 FPGA 原型本身不比 GPU 好。

  让我解释为什么这不是问题。

  ---
  FPGA 和 GPU 的对比（诚实版）

  GPU 做 RAG 向量检索：
    corpus 存在 HBM（高带宽显存）
    每次 query：从 HBM 加载向量 → 计算点积 → 返回 Top-K
    A100 HBM 带宽：3.9 TB/s

  FPGA 行为模型：
    用 DSP 模拟 CIM 的 MAC
    带宽和计算能力都不如 A100

  结论：Phase I 的 FPGA 打不过 GPU，也不需要打过。

  ---
  那 FPGA 的角色是什么

  FPGA 不是最终产品，是验证工具：

  FPGA 证明的是：
    ✅ 硬件控制逻辑是否正确
    ✅ Firmware 调度是否正确
    ✅ NVMe 接口是否工作
    ✅ 软件栈（query处理、Top-K排序）是否对

  FPGA 不需要证明的：
    ❌ 性能比 GPU 好
    ❌ 能耗比 GPU 低

  性能和能耗的论证靠 NeuroSim 来做，不靠 FPGA。

  ---
  真正的主张：真实 CIM 芯片为什么比 GPU 好

  这才是 proposal 的核心论点：

  GPU 的根本问题：

  1M 个 128 维 embedding，float32 存储
    = 1,000,000 × 128 × 4 bytes = 512 MB

  每次 query：
    把 512 MB 从存储搬到 GPU HBM → 计算点积

    内存访问能量 >> 计算能量（差 100 倍）
    即使是 HBM，每次 query 都要搬这 512 MB

  真实 CIM 的解法：

  corpus 永久存在 NVM（非易失性存储）里
    作为 CIM 阵列的"权重"

  每次 query：
    只传输 1 个 query 向量（128 × 8 bit = 128 字节）
    点积计算在存储阵列内部发生（无搬运）
    只返回 Top-K 的索引（几十字节）

  数据移动减少量：
    512 MB → 128 字节 + 返回结果
    减少约 400 万倍的数据搬运

  这就是 CIM 的根本优势：消灭数据搬运，不是加快计算。

  ---
  你们的 NVMe 在这里的真实价值

  现在 NVMe 的意义变得清晰了：

  GPU 方案：
    Host → NVMe → 加载 512MB corpus → GPU 计算 → 返回 Top-K

  CIM 方案：
    Host → NVMe → 传 128 字节 query → CIM 计算（在存储侧）→ 返回 Top-K 索引

  NVMe 是"计算存储"（Computational Storage）的接口：
    计算发生在存储设备里，而不是 GPU 里
    主机只看到：发了一个问题，收到了答案

  这和你们 ZKPU 里 NVMe 的定位完全一致——NVMe 让加速器变成"可插拔的存储计算设备"。

  ---
  对 Proposal 的影响

  你们的论点结构应该是：

  Phase I 的声明：
    "我们用 AI co-design 方法，找到了针对 RAG 向量检索
     的最优 CIM 架构参数，并在 FPGA 上验证了硬件软件集成"

  Phase I 的 go/no-go 指标：
    NeuroSim 预测：真实 CIM 芯片在 RAG 任务上
    能耗比 GPU 低 X 倍（基于 AI 优化的最优配置）

    FPGA 验证：硬件软件集成正确，端到端 RAG pipeline 可跑通

  Phase II 的愿景：
    基于 Phase I 找到的最优配置，
    流片真实 CIM 芯片，实测验证 NeuroSim 的预测

  ---
  现在你对整个提案的逻辑链清楚了吗？可以开始写申报笔记了。
❯ 所以还是一个深度pipeline来模拟CIM? 那我们这个比GPU好在什么地方?                                                                           

● 这是一个非常关键的问题，而且你问到了整个提案最需要想清楚的地方。

  直接回答：你们的 FPGA 原型本身不比 GPU 好。

  让我解释为什么这不是问题。

  ---
  FPGA 和 GPU 的对比（诚实版）

  GPU 做 RAG 向量检索：
    corpus 存在 HBM（高带宽显存）
    每次 query：从 HBM 加载向量 → 计算点积 → 返回 Top-K
    A100 HBM 带宽：3.9 TB/s

  FPGA 行为模型：
    用 DSP 模拟 CIM 的 MAC
    带宽和计算能力都不如 A100

  结论：Phase I 的 FPGA 打不过 GPU，也不需要打过。

  ---
  那 FPGA 的角色是什么

  FPGA 不是最终产品，是验证工具：

  FPGA 证明的是：
    ✅ 硬件控制逻辑是否正确
    ✅ Firmware 调度是否正确
    ✅ NVMe 接口是否工作
    ✅ 软件栈（query处理、Top-K排序）是否对

  FPGA 不需要证明的：
    ❌ 性能比 GPU 好
    ❌ 能耗比 GPU 低

  性能和能耗的论证靠 NeuroSim 来做，不靠 FPGA。

  ---
  真正的主张：真实 CIM 芯片为什么比 GPU 好

  这才是 proposal 的核心论点：

  GPU 的根本问题：

  1M 个 128 维 embedding，float32 存储
    = 1,000,000 × 128 × 4 bytes = 512 MB

  每次 query：
    把 512 MB 从存储搬到 GPU HBM → 计算点积

    内存访问能量 >> 计算能量（差 100 倍）
    即使是 HBM，每次 query 都要搬这 512 MB

  真实 CIM 的解法：

  corpus 永久存在 NVM（非易失性存储）里
    作为 CIM 阵列的"权重"

  每次 query：
    只传输 1 个 query 向量（128 × 8 bit = 128 字节）
    点积计算在存储阵列内部发生（无搬运）
    只返回 Top-K 的索引（几十字节）

  数据移动减少量：
    512 MB → 128 字节 + 返回结果
    减少约 400 万倍的数据搬运

  这就是 CIM 的根本优势：消灭数据搬运，不是加快计算。

  ---
  你们的 NVMe 在这里的真实价值

  现在 NVMe 的意义变得清晰了：

  GPU 方案：
    Host → NVMe → 加载 512MB corpus → GPU 计算 → 返回 Top-K

  CIM 方案：
    Host → NVMe → 传 128 字节 query → CIM 计算（在存储侧）→ 返回 Top-K 索引

  NVMe 是"计算存储"（Computational Storage）的接口：
    计算发生在存储设备里，而不是 GPU 里
    主机只看到：发了一个问题，收到了答案

  这和你们 ZKPU 里 NVMe 的定位完全一致——NVMe 让加速器变成"可插拔的存储计算设备"。

  ---
  对 Proposal 的影响

  你们的论点结构应该是：

  Phase I 的声明：
    "我们用 AI co-design 方法，找到了针对 RAG 向量检索
     的最优 CIM 架构参数，并在 FPGA 上验证了硬件软件集成"

  Phase I 的 go/no-go 指标：
    NeuroSim 预测：真实 CIM 芯片在 RAG 任务上
    能耗比 GPU 低 X 倍（基于 AI 优化的最优配置）

    FPGA 验证：硬件软件集成正确，端到端 RAG pipeline 可跑通

  Phase II 的愿景：
    基于 Phase I 找到的最优配置，
    流片真实 CIM 芯片，实测验证 NeuroSim 的预测

  ---
  现在你对整个提案的逻辑链清楚了吗？可以开始写申报笔记了。

✻ Sautéed for 55s

❯ 那我们这个东西终究还是一个模拟,那么我们模拟的是一个由比如FEFET构成的SSD吗? 如果只是模拟一张加速卡那NVMe的价值在什么地方?                  
  NVMe主要是为了SSD设计的吧                                                                                                                 

● 这个问题问得非常好，你发现了一个核心的架构定义问题。

  ---
  你的问题揭示了一个重要的设计选择

  你们的系统有两种可能的定位：

  Vision A：CIM 加速卡（碰巧用 NVMe）
    Host → NVMe → FPGA 加速卡（DRAM 存 corpus）→ 返回结果
    NVMe 的价值：只是方便的标准接口，和 ZKPU 一样
    问题：为什么不用 PCIe/CXL？GPU 加速卡都用那个

  Vision B：CIM-in-SSD（计算存储设备）
    Host → NVMe → SSD 设备（NVM 阵列既存储又计算）→ 返回结果
    NVMe 的价值：这本来就是 SSD 的接口，天然合理
    优势：corpus 永久住在存储设备里，不需要搬运

  你的直觉是对的：Vision B 才是 NVMe 真正有价值的场景。

  ---
  Vision B 是什么：CIM-in-SSD

  传统 SSD：
    NVM 阵列（Flash/FeFET）← 只做存储
         ↕ NVMe 协议
    Host CPU/GPU           ← 做计算

  CIM-enabled SSD：
    NVM 阵列（FeFET/RRAM） ← 同时做存储 AND 计算
         ↕ NVMe 协议
    Host                   ← 只发 query，收 Top-K 结果

  同一块物理 NVM 阵列：
  - 当 Host 读写文件时：是普通 SSD
  - 当 Host 发 query 时：是 CIM 计算阵列

  这才是"无数据搬运"的真正来源——corpus 根本就没有离开过存储设备。

  ---
  和 Focus Area D 的直接连接

  这里有一个重要的发现：你们同时符合 Focus Area C 和 Focus Area D

  Focus Area D 原文：

  ▎ "enable back-end-of-line integration of 3D non-volatile memory for electronic, optoelectronic, or photonic computing applications"

  BEOL（Back-End-Of-Line）集成 = 把 NVM 层叠在逻辑芯片上方 = CIM-in-SSD 的制造方式

  FeFET 为什么合适：
    - 是下一代 Flash 存储器的候选技术
    - 可以做 BEOL 集成（不影响底层逻辑层）
    - 同一个 FeFET 单元可以存储数据 AND 做 CIM 计算
    - CQ-CiM 论文用的就是 FeFET

  ---
  Phase I FPGA 模拟的是什么

  现在定义清楚：

  你们模拟的目标系统：
    一块 FeFET-based CIM-enabled SSD
    - NVM 阵列存储 RAG corpus（NVMe 可读写）
    - 同一阵列做向量相似度计算（CIM）
    - 通过 NVMe 接收 query，返回 Top-K

  FPGA 如何模拟它：
    - FPGA DRAM 替代 FeFET NVM 阵列（存 corpus）
    - DSP Block 替代 FeFET 的模拟 MAC 计算
    - ADC 截断模拟 FeFET 的量化效果
    - NVMe 接口保持真实（不是模拟）
    - NeuroSim 提供真实 FeFET 的性能/功耗预测

  FPGA 验证的是：
    数字控制逻辑 + 固件 + NVMe 接口是否正确工作

  NeuroSim 验证的是：
    真实 FeFET CIM-SSD 的 TOPS/W 和检索精度

  ---
  现在整个叙事变得完整

  问题：RAG 系统的瓶颈在于把海量 corpus 从 SSD 搬到 GPU

  你们的解法：
    不要搬 corpus——让 SSD 自己做计算
    用 AI co-design 找到最优的 FeFET CIM-SSD 架构
    通过 NVMe 接口无缝集成进现有数据中心基础设施

  为什么 NVMe：
    因为目标设备本来就是 SSD，NVMe 是它的原生接口

  为什么 FeFET：
    BEOL 兼容（Focus Area D），可以叠在标准 CMOS 逻辑上
    CQ-CiM 已经证明 FeFET CIM 可以做向量检索

  你们的贡献：
    AI co-design 找到最优 FeFET CIM-SSD 配置
    FPGA 验证硬件软件集成
    端到端 RAG pipeline 在计算存储设备上的完整实现

  ---