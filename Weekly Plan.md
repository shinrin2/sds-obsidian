# Weekly Plan

Verification: 1+2+1+2+2 

AI: 1+2+1+1+2+2+2

Trading:

Blockchain:

Hardware: 1+1+1+1+2

# 2025-8-11 - 2025-8-17

- Verification 7h-3=4-1=3-1=2
    - 最终呈现: 将MCDF 单元2的所有file都誊抄到cad上，并确保能run
        - reg_pkg.sv: 1h ok
        - arb_pkg.sv: 1h ok
        - mcdf_pkg.sv: 3h-1=2-1=1 ok
        - fmt_pkg.sv: 1h ok
        - run the make 1h
- 探究UBM/PLDM/MCTP机制 19.5 h-2.5=17-1=16
    - presentation 19.5h-2.5-1=16
        - UBM 3.5h-3.5=0
            - How UBM PCIe reset works? 1.5h ok
            - How UBM Chassis Mapping work? 1h ok
            - How does CPRSNT# / CHANGE_DETECT works? 1h ok
        - How does the MCTP interact with the backplane?  16h - 2 = 14
            - How do we use the storcli to interact with the backplane? & get familiar with storcli. 2h ok
            - How does the MCTP Over I2C work? 6h-1=5
                - find ways to communicate with the backplane through MCTP over I2C. 2h-1=1h-1=0
                    - Try using the original backplane(because it supports Redfish, should also support the PLDM/MCTP) 1h ok
                    - [https://zhuanlan.zhihu.com/p/19128978647](https://zhuanlan.zhihu.com/p/19128978647) talks about how to connect the mctp device. But the problems is that when we are using raid card to connect to the backplane, seems that we cannot find the backplane drives as a mctp devices? 2h
                        - 尝试使用这个link提到的工具去连接背板 1h ok
                - 直接看csdn post并撰写关于pldm decoding的slides 2h
                - op try to catch the packets 1h
                - op analyze based on I2C packets decoding 2h
            - How does the MCTP Over PCIe VDM work? 8h
                - 直接看csdn post并撰写关于mctp over pcie decoding的slides 2h
                - op find ways to communicate with the backplane through MCTP over I2C. 2h
                - op try to catch the packets through PCIe analyzer 2h
                - op analyze based on I2C packets decoding 4h
            - What role does the BMC play in this? 2h
- Phison白皮书 8h
    - 最终呈现：写一个报告，8h
        - read this blog: [https://www.phison.com/zh/aidaptiv-plus-ai-data-storage-solution](https://www.phison.com/zh/aidaptiv-plus-ai-data-storage-solution) 2h
        - answer these question: 2h
            - Who develop this product?
            - what is this product?
            - when does this product develop?
            - why do we need this product?
            - where is this product’s progress?
            - How this product can help?
        - 弄清楚phison的产品在整个推理流程中处于什么位置，
        - 解决了什么问题
- Andrew AI: Makemore系列：2个video, 7h-2=5-1=4
    - 最终呈现：将andrew给出的ipynb file运行完毕
    - MLP part 1: 1h ok
    - MLP part 2: 1h ok
    - MLP part 3: 1h ok
    - activations & gradients & batchnorm part1: 1h
    - activations & gradients & batchnorm part2: 1h
    - activations & gradients & batchnorm part3: 1h
    - activations & gradients & batchnorm part4: 1h
- PCIe retimer business plan: 2h
    - presentation: an initial presentation of what we want to do.
    - modify the slides we had before to show off that we have the possibilities of Phison’s PCIe retimer.
    - technology map needs to be improved.
- exercise 7h(1h per day)
- cooking(1.5h per day) * 3

## Schedule

## 2025-8-11

9:30 起床

9:30-10:00 吃饭

10:00-10:30 到办公室

10:30-11:30 plan this week

11:30-12:30 verification(reg_pkg.sv)

12:30-13:30 吃饭

13:30-17:30 UBM+storcli

17:30-18:30 运动

18:30-19:00 吃饭

19:00-19:30 back home

19:30-21:00 cooking

21:00-22:00 Andrew

22:00-22:30 洗澡

22:30-23:00 漱口

22:30-23:30 architecture

23:30 睡觉

### total time=6.5h

11:30-12:30 1h

13:30-17:30 4h

21:00-22:00 1h

spare 0.5h

verification 1h ~~reg_pkg.sv,~~ arb_pkg.sv ok

ubm 2h

storcli 1.5h

deploy blockchain 0.5h

andrew ai 1h

## 2025-8-12

9:00-10:00 AI part 1 MLP

10:00-12:00 组会

12:00-15:00 成绩认证

15:00-16:00 在家打电话等

16:00-17:30 做饭

17:30-18:30 AI part 2 MLP

18:30-19:00 到达办公室

19:00-20:00 运动

20:00-20:30 吃饭

20:30-21:00 Verification

21:00-22:00 UBM Chassis mapping

22:00-22:30 回家

22:30-23:00 洗澡

23:00-23:30 漱口

## 2025-8-13

11:00-11:30 早饭

11:00-12:00 到达办公室

12:00-13:00 选课

13:00-13:30 吃饭

13:30-15:00 选课

15:00-16:00 Verification

16:00-18:00 PLDM/MCTP

18:00-19:00 运动

19:00-19:30 回家

19:30-20:00 吃饭

20:00-20:30 洗碗

20:30-21:00 做饭

21:00-22:00 AI

22:00-22:30 封装

22:30-23:00 洗澡

23:00-23:30 漱口

23:30 睡觉

## 2025-8-15

9:30-10:00 吃早饭

10:00-10:30 到办公室

10:30-11:30 Verification

11:30-12:30 pldm

12:30-13:00 午饭

13:00-18:00 pldm

18:00-19:00 运动

19:00-20:00 吃饭

20:00-21:00 到羽毛球场馆

21:00-22:30 打球

22:30-23:00 回家

23:00-23:30 洗澡

23:30-0:00 漱口

### 2025-8-17

9:30-10:00 吃早饭

10:00-10:30 到办公室

10:30-11:30 Verifcation

11:30-12:30 pldm

12:30-13:00 午饭

13:00-18:30 pldm

18:30-19:00 吃饭

19:00-20:30 pldm

20:30-22:00 开会

22:00-22:30 回家

22:30-23:00 洗澡

23:00-23:30 漱口

# 2025-8-18 - 2025-8-25

## Plan

- PCIe retimer slides ok
    - 需要有团队，具体的团队是谁（最好能让人看到就觉得很厉害）。 谁来签协议 CEO CTO是谁， 谁做对赌协议。（最关键的人是谁， 谁可以替代谁不可以替代）。
        1. CEO→ 商务上 机会是什么？风险是什么？==资源 0.5h
        2. CTO→ 技术上 机会是什么？风险是什么？（市面上有什么了，我们做过什么了）==独有技术 0.5h
    1. 潜在客户？潜在订单 ？单一客户？众多客户？
        1. 增量需求还是存量需求？0.5h
        2. 上下游关系（我要卖给谁）0.5h
        3. 国产替代什么的人家应该都知道 0.5h
        4. 这样投资人可以估计出现在值多少钱，之后能多少钱（上市后估值）。
    2. 要融多少钱，投资计划一定要清楚
        1. 多少钱能做到什么阶段？（到什么阶段？量产还是NPW？） 0.5h
        2. 第一笔钱能做到什么程度 0.5h
        3. 钱一定要算清楚
        4. 融资计划（最好能产生收益） 0.5h
- AI Profiling
- Verification
    - 完成makefile的运行 1
    - 完成第二周的所有作业 1
    - 完成第三周的视频 3
        - 通信管道
        - TLM2通信
        - 同步通信元件1
        - 同步通信元件2
        - 同步通信元件3
    - 完成第三周的作业 5
        - 实验3代码讲解 1
        - 实验3TLM端口通信缓存与信箱的比较
        - 实验3回调函数与继承的应用区别
        - 实验3UVM回调函数分析
- MCTP
- 
- AI course

## Schedule

### 2025-8-18

10:16-11:30 PCIe retimer

11:30-14:30 unt

14:30-18:30 PCIe retimer

18:30-19:30 dinner

19:30-21:30 PCIe retimer

### 2025-8-19

8:30-9:00 吃饭

9:00-9:30 到达办公室

9:30-13:00 AI Profiling

13:00-14:00 吃饭

14:00-18:00 验证

18:00-19:30 做饭

19:30-20:00 吃饭

20:00-21:00 运动

21:00-22:00 验证

22:00-22:30 洗澡

22:30-23:00 漱口

23:00 睡觉

# 2025-8-25 - 2025-8-31

- PCIe retimer slide deck
- AI profiling
- MCTP
- Verification

### 2025-8-25

11:30-12:30 到学校

12:30-13:00 吃饭

13:00-14:30 上课

14:30-15:00 交流

15:00-16:00 返回办公室

16:00-18:00 MCTP

18:00-19:00 吃饭

19:00-19:30 回家

19:30-21:30 Verification

21:30-22:00 刷题

22:00-22:30 运动(拉伸)

22:30-23:00 洗澡

23:00-23:30 漱口

23:30 睡觉

### 2025-8-27

7:00-9:30 验证

9:30-10:30 到学校

10:30-11:30 汇报

11:30-13:00 吃饭（如有空闲，看AI）

13:00-14:30 上课

14:30-15:45 到达test drive

15:45-17:00 test drive

17:00-17:30 回家

17:30-19:00 做饭

19:00-19:30 吃饭

19:30-20:30 运动

20:30-22:00 验证

22:00-22:30 刷题

22:30-23:00 洗澡

23:00-23:30 漱口

23:30 睡觉

### 2025-8-28

9:30-10:30 验证

10:30-11:30 到学校

11:30-12:30 验证

12:30-13:30 吃饭

13:30-14:30 Verif

14:30-16:30 AI

16:30-17:30 回家

17:30-19:00 做饭

19:00-19:30 吃饭

19:30-20:30 运动

20:30-21:00 刷题

21:00-21:30 洗澡

21:30-22:00 漱口

22:00 睡觉

# 2025-9-1 - 2025-9-7

## Plan

- PCIe retimer slides ok
- Andrej Karpathy 课程
- Verification
    - 完成第三周的视频 3
        - 通信管道
        - TLM2通信
        - 同步通信元件1
        - 同步通信元件2
        - 同步通信元件3
    - 完成第三周的作业 5
        - 实验3代码讲解 1
        - 实验3TLM端口通信缓存与信箱的比较
        - 实验3回调函数与继承的应用区别
        - 实验3UVM回调函数分析

## MCTP

- **2025-9-7**
    - MCTP: 6.5
        - 记录Host ↔ Lecroy ↔ HBA 的trace 4（plan）
            - boot部分 3
                - 目的：验证假设“在开机时主机先不断的问询HBA是否开始 prepare endpoint discovery → HBA在开始时并不回复 → HBA在UBM向其发送endpoint discovery后开始和主机进行交互” 1（注意此时要将录的trace size调大，希望可以录到PLDM message）ok
                    - trace 1: 在这种情况下，Host应该不断向HBA发送mctp ep prepare msg，直到UBM发送**Discovery Notify**命令；
                        - 这种情况下我们应该在追踪到toR的时候trigger，并且录较大的trace
                    - trace 2: 如果没有UBM，那么我们应该无法录到prepare notify
                - decode这一部分 2 ok
            - regular部分 2
                - 目的：此时应该有持续不断的PLDM message，我们需要去看
                    - PLDM是怎么开始的？ 1
                    - PLDM msg在HBA和host之间的目的是什么？ 1
                    - 是否在issue mctp相关命令时，会有特殊的pldm message？
    - Verification
        - requirement 0.5
- AI course

## Schedule

### 2025-9-1

7:30 起床

7:30-9:30 PCIe slides

9:30-12:30 Verification

12:30-13:30 Lunch

13:30-14:00 到办公室

14:00-17:30 工作

17:30-18:00 回家

18:00-18:30 吃饭

18:30-19:30 买菜

19:30-20:30 运动

20:30-21:00 洗澡

21:00-21:30 漱口 

21:30-22:30 AI

22:30 睡觉

### 2025-9-4

8:30 起床

8:30-9:30 吃饭

9:30-11:30 rtos

11:30-12:00 吃饭

12:00-12:30 到办公室

12:30-18:00 PCIe VDM

18:00-18:30 吃饭

18:30-19:30 运动

19:30-21:30 PCIe

21:30-22:00 回家

22:00-22:30 洗澡

22:30-23:00 漱口

23:00 睡觉

### 2025-9-5

8:30 起床

8:30-9:30 吃饭

9:30-13:00 rtos

13:00-13:30 吃饭

13:30-14:00 到办公室

13:00-18:00 PCIe VDM

18:00-18:30 吃饭

18:30-19:30 运动

19:30-21:30 PCIe

21:30-22:00 回家

22:00-22:30 洗澡

22:30-23:00 漱口

23:00 睡觉

### 2025-9-7

9:30 起床

9:30-10:00 吃饭

10:00-11:00 Verification

11:00-11:30 到办公室

11:30-13:00 PCIe VDM 1

13:00-13:30 吃饭

13:30-18:00 MCTP 4.5

18:00-18:30 吃饭

18:30-19:30 MCTP 1

19:30-20:30 运动

20:30-21:30 开会

21:30-22:00 回家

22:00-22:30 洗澡

22:30-23:00 漱口

23:00 睡觉

# 2025-9-8 - 2025-9-14

- Andrej Karpathy 课程
- Verification
    - 完成第三周的作业 3
        - 实验3代码讲解 1
        - 实验3TLM端口通信缓存与信箱的比较
        - 实验3回调函数与继承的应用区别
        - 实验3UVM回调函数分析
    - 完成第四周的视频 4
- 调研车载serdes芯片

## 2025-9-8

13:00-13:30 吃饭

13:30-14:30 看医生

15:00-17:00 verification

17:30-18:30 AI

18:30-19:00 吃饭

19:00-19:30 到办公室

19:30-20:30 运动

20:30-21:30 开会

21:30-22:00 回家

22:00-22:30 洗澡

22:30-23:00 漱口

23:00 睡觉

## 2025-9-9

8:00 起床

8:00-9:00 AI Andrej

9:00-9:30 到办公室

10:30-11:00 牙齿

11:00-11:30 到办公室

11:30-14:30 AI

12:30-13:00 吃饭

13:00-15:30 Verification

15:30-17:30 AI

17:30-18:00 吃饭

18:00-19:00 运动

19:00-20:30 PLDM

20:30-21:30 开会

21:30-22:00 回家

22:00-22:30 洗澡

22:30-23:00 漱口

23:00 睡觉

## 2025-9-11

7:30 起床

7:30-8:00 吃饭

8:00-9:00 AI

9:00-9:30 开会

9:30-12:30 Verification

12:30-13:30 做饭

13:30-14:00 封装

14:00-15:00 吃饭

15:00-15:30 到办公室

15:30-17:30 PCIe

17:30-18:30 运动

18:30-19:00 吃饭

19:00-21:00 PCIe

21:00-21:30 刷题

21:30-22:00 回家

22:00-22:30 洗澡

22:30-23:00 漱口

23:00 睡觉

## 2025-9-12

8:00 起床

8:00-8:30 吃饭

8:30-10:30 AI

10:30-11:30 waste

11:30-12:00 到办公室

12:00-12:30 整理文档

12:30-13:00 吃饭

13:00-14:00 PLDM

14:00-15:00 开会

15:00-17:30 PCIe

17:30-18:30 运动

18:30-19:00 吃饭

19:00-21:00 PCIe

21:00-21:30 刷题

21:30-22:00 回家

22:00-22:30 洗澡

22:30-23:00 漱口

23:00 睡觉

## 2025-9-14

10:30 起床

10:30-11:00 吃饭

8:00-8:30 吃饭

8:30-10:30 AI

10:30-11:30 waste

11:30-12:00 Verification

12:00-12:30 吃饭

13:00-14:00 整理文档

14:00-15:00 PLDM

15:00-17:30 PCIe

17:30-18:30 运动

18:30-19:00 吃饭

19:00-21:00 PCIe

21:00-21:30 刷题

21:30-22:00 回家

22:00-22:30 洗澡

22:30-23:00 漱口

23:00 睡觉

# 2025-9-15 - 2025-9-22

- Andrej Karpathy 课程 4
- Verification 5
    - 完成第三周的作业 3
        - 实验3代码讲解 1
        - 实验3TLM端口通信缓存与信箱的比较
        - 实验3回调函数与继承的应用区别
        - 实验3UVM回调函数分析
    - 完成第四周的视频 4
- PCIe
    - feature+协议+尝试配置不同的参数（到什么样的极限，spec规定可以改的）
    - 根据协议探索现有的PCIe trace（接着看config）3
    - 找出JMB585有可能的feature
    - 找出可以配置的相关参数
    - 配置相关参数

### 2025-9-18

9:30 起床

9:30-10:00 吃早饭

10:00-11:00 到租房签约地点

11:00-12:00 敲定租房

12:00-13:00 吃饭

13:00-13:30 到办公室

13:30-14:30 RTOS

14:30-17:00 PCIe

17:00-18:00 到办公室

18:00-19:00 录制trace

19:00-20:00 运动

20:00-20:30 回家

20:30-21:00 吃饭

21:00-22:00 PCIe

22:00-22:30 洗澡

22:30-23:00 漱口

23:00 睡觉

### 2025-9-19

10:00 起床

10:00-10:30 吃早饭

10:30-12:30 PCIe

12:30-13:00 做饭

13:00-13:30 吃饭

13:30-18:00 PCIe

18:00-18:30 吃饭

18:30-19:00 收拾

19:00-20:00 运动

20:00-22:00 PCIe

22:00-22:30 洗澡

22:30-23:00 漱口

23:00 睡觉

# 2025-9-22 - 2025-9-29

- Andrej Karpathy 课程
- Verification
    - 完成第三周的作业 3
        - 实验3代码讲解 1
        - 实验3TLM端口通信缓存与信箱的比较
        - 实验3回调函数与继承的应用区别
        - 实验3UVM回调函数分析
    - 完成第四周的视频 4
- 调研车载serdes芯片
- Andrej Karpathy 课程 4
- Verification 5
    - 完成第三周的作业 3
        - 实验3代码讲解 1
        - 实验3TLM端口通信缓存与信箱的比较
        - 实验3回调函数与继承的应用区别
        - 实验3UVM回调函数分析
    - 完成第四周的视频 4
- PCIe
    - feature+协议+尝试配置不同的参数（到什么样的极限，spec规定可以改的）
    - 根据协议探索现有的PCIe trace（接着看config）3
    - 找出JMB585有可能的feature
    - 找出可以配置的相关参数
    - 配置相关参数

### 2025-9-22

10:30 起床

10:30-11:00 吃饭

11:00-12:00 Andrej

12:00-13:00 到学校

13:30-14:30 RTOS

14:30-15:30 回家

15:30-18:00 PCIe

18:00-18:30 吃饭

18:30-19:00 收拾

19:00-20:00 运动

20:00-22:00 Andrej

22:00-22:30 洗澡

22:30-23:00 漱口

23:00 睡觉

### 2025-9-23

9:30 起床

9:30-10:00 吃饭

10:00-12:00 路科

12:00-12:30 吃饭

12:30-17:00 AI

17:00-18:00 AI

18:00-18:30 吃饭

18:30-19:00 收拾

19:00-20:00 运动

20:00-22:00 AI

22:00-22:30 洗澡

22:30-23:00 漱口

23:00 睡觉

### 2025-9-25

8:30 起床

8:30-9:00 吃饭

9:00-11:00 AI

11:00-13:00 PCIe

13:00-13:30 吃饭

13:30-18:30 PCIe

18:30-19:00 吃饭

19:00-20:30 PCIe

20:30-21:30 开会

21:30-22:00 洗澡

22:00-22:30 漱口

23:00 睡觉

# 2025-10-2 - 2025-10-5

- Andrej Karpathy 课程
- Verification
    - 完成第三周的作业 3
        - 实验3代码讲解 1
        - 实验3TLM端口通信缓存与信箱的比较
        - 实验3回调函数与继承的应用区别
        - 实验3UVM回调函数分析
    - 完成第四周的视频 4
- 调研车载serdes芯片
- Andrej Karpathy 课程 4
- Verification 5
    - 完成第三周的作业 3
        - 实验3代码讲解 1
        - 实验3TLM端口通信缓存与信箱的比较
        - 实验3回调函数与继承的应用区别
        - 实验3UVM回调函数分析
    - 完成第四周的视频 4
- PCIe
    - feature+协议+尝试配置不同的参数（到什么样的极限，spec规定可以改的）
    - 根据协议探索现有的PCIe trace（接着看config）3
    - 找出JMB585有可能的feature
    - 找出可以配置的相关参数
    - 配置相关参数

### 2025-9-22

10:30 起床

10:30-11:00 吃饭

11:00-12:00 Andrej

12:00-13:00 到学校

13:30-14:30 RTOS

14:30-15:30 回家

15:30-18:00 PCIe

18:00-18:30 吃饭

18:30-19:00 收拾

19:00-20:00 运动

20:00-22:00 Andrej

22:00-22:30 洗澡

22:30-23:00 漱口

23:00 睡觉

### 2025-9-23

9:30 起床

9:30-10:00 吃饭

10:00-12:00 路科

12:00-12:30 吃饭

12:30-17:00 AI

17:00-18:00 AI

18:00-18:30 吃饭

18:30-19:00 收拾

19:00-20:00 运动

20:00-22:00 AI

22:00-22:30 洗澡

22:30-23:00 漱口

23:00 睡觉

- 3+10+8+5+12+5
- Andrej Karpathy 课程  3
    - tokenizer 3
- 搬家 10
- Verification 8
    - 完成第四周的视频 3
    - 完成第四周作业 5.5
        - driver 与 sequencer 的改建 0.5
        - 底层 sequence 的提取 1
        - 移除 generator 的踪迹 0.5
        - 移除 uvm_base_test 的 transaction 发送方法 0.5
        - 添加顶层的 virtual sequencer 1
        - 重构 mcdf_base_test 1
        - 重构 mcdf_data_consistence_basic_test 1
- RTOS 5
    - 复习RTOS现在讲的内容和作业
- PCIe 12
    - pcie协议视频 5 - 2 = 3
    - feature+协议+尝试配置不同的参数（到什么样的极限，spec规定可以改的）
    - 根据协议探索现有的PCIe trace（接着看config）
    - 找出JMB585有可能的feature
    - 找出可以配置的相关参数
    - 配置相关参数
    - **jack 看一下相关feature的触发条件，列一个表出来 5**
    - **sam要看一下hba nvme相关的触发 2**
- trading 5

### 2025-9-28

10:00 起床

10:00-10:30 吃饭

10:30-11:00 改论文

11:00-12:30 verification

12:30-13:00 到办公室

13:30-14:30 PCIe

14:30-17:30 收东西

17:30-18:30 回家

18:30-19:30 做饭

19:30-20:00 吃饭

20:00-20:30 收拾

20:30-21:30 跑步

20:00-22:00 Andrej

22:00-22:30 洗澡

22:30-23:00 漱口

23:00 睡觉

### 2025-9-28

8:30 起床

8:30-9:00 吃饭

9:00-11:00 PCIe 视频 2

11:00-12:00 做饭（或接着看pcie视频）

10:00 起床

10:00-10:30 吃饭

10:30-11:00 改论文

11:00-12:30 verification

12:30-13:00 到办公室

13:30-14:30 PCIe

14:30-17:30 收东西

17:30-18:30 回家

18:30-19:30 做饭

19:30-20:00 吃饭

20:00-20:30 收拾

20:30-21:30 跑步

20:00-22:00 Andrej

22:00-22:30 洗澡

22:30-23:00 漱口

23:00 睡觉

- PCIe 12
    - pcie协议视频 5 - 2 = 3
    - feature+协议+尝试配置不同的参数（到什么样的极限，spec规定可以改的）
    - 根据协议探索现有的PCIe trace（接着看config）
    - 找出JMB585有可能的feature
    - 找出可以配置的相关参数
    - 配置相关参数
    - **jack 看一下相关feature的触发条件，列一个表出来 5**
    - **sam要看一下hba nvme相关的触发 2**
- 3+10+8+5+12+5
- Andrej Karpathy 课程  3
    - tokenizer 3
- 搬家 10
- Verification 8
    - 完成第四周的视频 3
    - 完成第四周作业 5.5
        - driver 与 sequencer 的改建 0.5
        - 底层 sequence 的提取 1
        - 移除 generator 的踪迹 0.5
        - 移除 uvm_base_test 的 transaction 发送方法 0.5
        - 添加顶层的 virtual sequencer 1
        - 重构 mcdf_base_test 1
        - 重构 mcdf_data_consistence_basic_test 1
- RTOS 5-1
    - 复习RTOS现在讲的内容和作业
- trading 5

### 2025-10-2

13:30-14:30 PCIe

14:30-17:30 收东西

17:30-18:30 回家

18:30-19:30 做饭

19:30-20:00 吃饭

20:00-20:30 收拾

20:30-21:30 跑步

20:00-22:00 Andrej

22:00-22:30 洗澡

22:30-23:00 漱口

23:00 睡觉

### 2025-10-6

15:00-16:00 复习

16:00-18:00 PCIe

18:00-19:30 吃饭

19:30-20:30 买菜

20:30-21:00 跑步

21:00-22:30 收东西

22:30-23:00 洗澡

23:00-23:30 漱口

23:30 睡觉

### 2025-10-7

11:30-12:30 PCIe course

12:30-13:00 吃饭

13:00-15:00 PCIe Course

15:00-16:30 复习

16:30-18:00 PCIe 找相关的测试点

18:00-18:30 放菜

18:30-19:30 吃饭

19:30-20:30 跑步

20:30-22:30 PCIe设备准备

22:30-23:00 洗澡

23:00-23:30 漱口

23:30 睡觉

# 2025-10-17 - 2025-10-23

- Andrej Karpathy 课程
- Verification
    - 完成第三周的作业 3
        - 实验3代码讲解 1
        - 实验3TLM端口通信缓存与信箱的比较
        - 实验3回调函数与继承的应用区别
        - 实验3UVM回调函数分析
    - 完成第四周的视频 4
- 调研车载serdes芯片
- Andrej Karpathy 课程 4
- Verification 5
    - 完成第三周的作业 3
        - 实验3代码讲解 1
        - 实验3TLM端口通信缓存与信箱的比较
        - 实验3回调函数与继承的应用区别
        - 实验3UVM回调函数分析
    - 完成第四周的视频 4
- PCIe
    - feature+协议+尝试配置不同的参数（到什么样的极限，spec规定可以改的）
    - 根据协议探索现有的PCIe trace（接着看config）3
    - 找出JMB585有可能的feature
    - 找出可以配置的相关参数
    - 配置相关参数

### 2025-9-22

10:30 起床

10:30-11:00 吃饭

11:00-12:00 Andrej

12:00-13:00 到学校

13:30-14:30 RTOS

14:30-15:30 回家

15:30-18:00 PCIe

18:00-18:30 吃饭

18:30-19:00 收拾

19:00-20:00 运动

20:00-22:00 Andrej

22:00-22:30 洗澡

22:30-23:00 漱口

23:00 睡觉

### 2025-9-23

9:30 起床

9:30-10:00 吃饭

10:00-12:00 路科

12:00-12:30 吃饭

12:30-17:00 AI

17:00-18:00 AI

18:00-18:30 吃饭

18:30-19:00 收拾

19:00-20:00 运动

20:00-22:00 AI

22:00-22:30 洗澡

22:30-23:00 漱口

23:00 睡觉

- 3+10+8+5+12+5
- Andrej Karpathy 课程  3
    - tokenizer 3
- 搬家 10
- Verification 8
    - 完成第四周的视频 3
    - 完成第四周作业 5.5
        - driver 与 sequencer 的改建 0.5
        - 底层 sequence 的提取 1
        - 移除 generator 的踪迹 0.5
        - 移除 uvm_base_test 的 transaction 发送方法 0.5
        - 添加顶层的 virtual sequencer 1
        - 重构 mcdf_base_test 1
        - 重构 mcdf_data_consistence_basic_test 1
- RTOS 5
    - 复习RTOS现在讲的内容和作业
- PCIe 12
    - pcie协议视频 5 - 2 = 3
    - feature+协议+尝试配置不同的参数（到什么样的极限，spec规定可以改的）
    - 根据协议探索现有的PCIe trace（接着看config）
    - 找出JMB585有可能的feature
    - 找出可以配置的相关参数
    - 配置相关参数
    - **jack 看一下相关feature的触发条件，列一个表出来 5**
    - **sam要看一下hba nvme相关的触发 2**
- trading 5

### 2025-9-28

10:00 起床

10:00-10:30 吃饭

10:30-11:00 改论文

11:00-12:30 verification

12:30-13:00 到办公室

13:30-14:30 PCIe

14:30-17:30 收东西

17:30-18:30 回家

18:30-19:30 做饭

19:30-20:00 吃饭

20:00-20:30 收拾

20:30-21:30 跑步

20:00-22:00 Andrej

22:00-22:30 洗澡

22:30-23:00 漱口

23:00 睡觉

### 2025-9-28

8:30 起床

8:30-9:00 吃饭

9:00-11:00 PCIe 视频 2

11:00-12:00 做饭（或接着看pcie视频）

10:00 起床

10:00-10:30 吃饭

10:30-11:00 改论文

11:00-12:30 verification

12:30-13:00 到办公室

13:30-14:30 PCIe

14:30-17:30 收东西

17:30-18:30 回家

18:30-19:30 做饭

19:30-20:00 吃饭

20:00-20:30 收拾

20:30-21:30 跑步

20:00-22:00 Andrej

22:00-22:30 洗澡

22:30-23:00 漱口

23:00 睡觉

- PCIe 12
    - 阅读diodes的packet switch datasheet，看能不能找出一些有用的信息 1.5
    - feature+协议+尝试配置不同的参数（到什么样的极限，spec规定可以改的）
    - 根据协议探索现有的PCIe trace（接着看config）
    - 找出JMB585有可能的feature
    - 找出可以配置的相关参数
    - 配置相关参数
    - **jack 看一下相关feature的触发条件，列一个表出来 5**
- Andrej Karpathy 课程  3
    - tokenizer 3
- Verification 8
    - 完成第四周作业 5.5
        - driver 与 sequencer 的改建 0.5
        - 底层 sequence 的提取 1
        - 移除 generator 的踪迹 0.5
        - 移除 uvm_base_test 的 transaction 发送方法 0.5
        - 添加顶层的 virtual sequencer 1
        - 重构 mcdf_base_test 1
        - 重构 mcdf_data_consistence_basic_test 1
- trading 5
    - 将上次的bug找出来
    - 调整spread，需要能够至少cover费用
    - 杜绝take order
    - 尝试运行2个小时

### 2025-10-18

11:00-13:00 verification 视频

13:00-13:30 吃饭

13:30-14:30 无人机继续调研

14:30-18:00 PCIe Spec阅读

18:00-18:30 回家

18:30-19:00 吃饭

19:00-20:00 做饭

20:00-20:30 收拾

20:30-21:30 跑步

21:30-22:00 洗澡

22:00-22:30 漱口

23:00 睡觉

### 2025-10-20

11:00-12:30 工作

12:30-13:00 吃饭

13:00-14:20 上课

14:20-17:00 工作

17:00-17:30 到超市

17:30-18:00 采购

18:00-18:30 吃饭

18:30-19:00 回家

19:00-20:30 做饭 

20:30-21:30 跑步

21:30-22:00 洗澡

22:00-22:30 漱口

23:00 睡觉

# 2025-10-17 - 2025-10-23

- Andrej Karpathy 课程
- Verification
    - 完成第三周的作业 3
        - 实验3代码讲解 1
        - 实验3TLM端口通信缓存与信箱的比较
        - 实验3回调函数与继承的应用区别
        - 实验3UVM回调函数分析
    - 完成第四周的视频 4
- 调研车载serdes芯片
- Verification 5
    - 完成第三周的作业 3
        - 实验3代码讲解 1
        - 实验3TLM端口通信缓存与信箱的比较
        - 实验3回调函数与继承的应用区别
        - 实验3UVM回调函数分析
    - 完成第四周的视频 4
- PCIe
    - feature+协议+尝试配置不同的参数（到什么样的极限，spec规定可以改的）
    - 根据协议探索现有的PCIe trace（接着看config）3
    - 找出JMB585有可能的feature
    - 找出可以配置的相关参数
    - 配置相关参数

## 2025-9-22

10:30 起床

10:30-11:00 吃饭

11:00-12:00 Andrej

12:00-13:00 到学校

13:30-14:30 RTOS

14:30-15:30 回家

15:30-18:00 PCIe

18:00-18:30 吃饭

18:30-19:00 收拾

19:00-20:00 运动

20:00-22:00 Andrej

22:00-22:30 洗澡

22:30-23:00 漱口

23:00 睡觉

### 2025-9-23

9:30 起床

9:30-10:00 吃饭

10:00-12:00 路科

12:00-12:30 吃饭

12:30-17:00 AI

17:00-18:00 AI

18:00-18:30 吃饭

18:30-19:00 收拾

19:00-20:00 运动

20:00-22:00 AI

22:00-22:30 洗澡

22:30-23:00 漱口

23:00 睡觉

- 3+10+8+5+12+5
- Andrej Karpathy 课程  3
    - tokenizer 3
- 搬家 10
- Verification 8
    - 完成第四周的视频 3
    - 完成第四周作业 5.5
        - driver 与 sequencer 的改建 0.5
        - 底层 sequence 的提取 1
        - 移除 generator 的踪迹 0.5
        - 移除 uvm_base_test 的 transaction 发送方法 0.5
        - 添加顶层的 virtual sequencer 1
        - 重构 mcdf_base_test 1
        - 重构 mcdf_data_consistence_basic_test 1
- RTOS 5
    - 复习RTOS现在讲的内容和作业
- PCIe 12
    - pcie协议视频 5 - 2 = 3
    - feature+协议+尝试配置不同的参数（到什么样的极限，spec规定可以改的）
    - 根据协议探索现有的PCIe trace（接着看config）
    - 找出JMB585有可能的feature
    - 找出可以配置的相关参数
    - 配置相关参数
    - **jack 看一下相关feature的触发条件，列一个表出来 5**
    - **sam要看一下hba nvme相关的触发 2**
- trading 5

### 2025-9-28

10:00 起床

10:00-10:30 吃饭

10:30-11:00 改论文

11:00-12:30 verification

12:30-13:00 到办公室

13:30-14:30 PCIe

14:30-17:30 收东西

17:30-18:30 回家

18:30-19:30 做饭

19:30-20:00 吃饭

20:00-20:30 收拾

20:30-21:30 跑步

20:00-22:00 Andrej

22:00-22:30 洗澡

22:30-23:00 漱口

23:00 睡觉

### 2025-9-28

8:30 起床

8:30-9:00 吃饭

9:00-11:00 PCIe 视频 2

11:00-12:00 做饭（或接着看pcie视频）

10:00 起床

10:00-10:30 吃饭

10:30-11:00 改论文

11:00-12:30 verification

12:30-13:00 到办公室

13:30-14:30 PCIe

14:30-17:30 收东西

17:30-18:30 回家

18:30-19:30 做饭

19:30-20:00 吃饭

20:00-20:30 收拾

20:30-21:30 跑步

20:00-22:00 Andrej

22:00-22:30 洗澡

22:30-23:00 漱口

23:00 睡觉

- PCIe 12
    - 阅读diodes的packet switch datasheet，看能不能找出一些有用的信息 1.5
    - feature+协议+尝试配置不同的参数（到什么样的极限，spec规定可以改的）
    - 根据协议探索现有的PCIe trace（接着看config）
    - 找出JMB585有可能的feature
    - 找出可以配置的相关参数
    - 配置相关参数
    - **jack 看一下相关feature的触发条件，列一个表出来 5**
- Andrej Karpathy 课程  3
    - tokenizer 3
- Verification 8
    - 完成第四周作业 5.5
        - driver 与 sequencer 的改建 0.5
        - 底层 sequence 的提取 1
        - 移除 generator 的踪迹 0.5
        - 移除 uvm_base_test 的 transaction 发送方法 0.5
        - 添加顶层的 virtual sequencer 1
        - 重构 mcdf_base_test 1
        - 重构 mcdf_data_consistence_basic_test 1
- trading 5
    - 将上次的bug找出来
    - 调整spread，需要能够至少cover费用
    - 杜绝take order
    - 尝试运行2个小时

### 2025-10-18

11:00-13:00 verification 视频

13:00-13:30 吃饭

13:30-14:30 无人机继续调研

14:30-18:00 PCIe Spec阅读

18:00-18:30 回家

18:30-19:00 吃饭

19:00-20:00 做饭

20:00-20:30 收拾

20:30-21:30 跑步

21:30-22:00 洗澡

22:00-22:30 漱口

23:00 睡觉

### 2025-10-20

11:00-12:30 工作

12:30-13:00 吃饭

13:00-14:20 上课

14:20-17:00 工作

17:00-17:30 到超市

17:30-18:00 采购

18:00-18:30 吃饭

18:30-19:00 回家

19:00-20:30 做饭 

20:30-21:30 跑步

21:30-22:00 洗澡

22:00-22:30 漱口

23:00 睡觉

### 2025-10-31

15:00-16:00 通读文章

16:00-17:00 pliops

17:00-18:00 吃饭

18:00-20:30 准备nvme的东西

20:30-21:30 开会

21:30-22:30 回家

22:30-23:30 洗漱

23:30 睡觉

# 2025-11-8 - 2025-11-10

- RAID
    - How does hardware handle:
        1. 掉电处理
        2. 虚拟化
        3. 系统盘
    - How does software RAID handle:
        1. 掉电处理
        2. 虚拟化
        3. 系统盘
    - Can we use PCIe expansion ROM to mirror the ASIC card’s memory to Host RAM so that our card will serve as a hardware RAID but with all the support of hardware RAID but we don’t need to intervene the IO?
- Verification
    - A4
- AI
    - Try looking into the statistics
- Trading
    - Run bot for 2 hours, see if something happens

# 2025-11-11 - 2025-11-13

- RAID
    - 理顺installation guide
    - UEFI书
- Verification
    - A4
- AI
    - Try looking into the statistics
- Trading
    - Run bot for 2 hours, see if something happens

## 2025-11-14

15:30-18:00 trading

18:00-20:30 UEFI驱动

20:30-21:00 回家

21:00-22:00 健身房

22:00-23:00 洗澡漱口

23:20 睡觉

# 2026

8:00-9:30 吃饭+看书+起床准备

9:30 到位置

9:30-12:30 working 3 

12:30-13:30 吃饭

13:30-18:00 Working 4.5

18:00-19:00 晚饭

19:00-20:00 运动

20:00-22:00 working 2

22:00-23:30 洗漱睡觉

# 2026-1月

### 6

- ~~香港身份申请（暂时搁置，续签太麻烦）~~
- ~~Hyperliquid下order~~
- 看一下怎么转钱(需要从招商银行买汇)
- PCIe Retimers商业计划再探
- Pliops商业计划进一步

### 7

- Pliops技术细节+nvidia dynamo
- 面试准备
- 问我的号码（subscriber ID）(用苹果电脑)
- 看书
- ~~reschedule Appointment~~
- ~~面试预约~~
- Rambus（需要苹果电脑）

### 9

- ~~Rambus NDA~~
- 按照邮件内容复习
- 看书，并且理解内容

### 22

- 做一个PPT展示Conditional Memory这篇论文
    - 这篇文章解决的问题是什么？
    - 这篇文章是如何解决这些问题的？

### 24

- 看一篇semianalysis的文章
- KVCache的项目（SSD Profiling）

### 31

- 刷题
- 制定vector database query计划
- 进行对vector database的研究

# 2026-2月

### 2.4 Chris CIM 看SRAM是如何运作的？

- 看Chris发的CIM的相关邮件
    - **Intro**
        - Advancements in LLM
        - Scaling Challenges in NN
        - Efficiency Gains through CIM
        - Hardware-Software codesign in CIM
    - **Theoretical Background**
        - Transformer Architecture
        - Attention Computation
        - LLM
        - Conventional Approaches to LLM Acceleration
        - CIM
        - Memory Device Technology
            - CMOS
            - ReRAM
            - PCM
            - FeFET
            - MRAM
    - **Design and Reliability Challenges**
        - Analog Computation
        - Peripheral Overhead
        - Limited Precision
        - Endurance
        - Computation
    - **Overview of Strategies in CIM Acceleration**
        - Algo Enhancement
        - Resilience & Fault Tolerance
        - Hardware-Aware Training
        - High-precision Techniques
        - Comprehensive Full-circuit Design
        - Heterogeneous Computing
        - Analog AI Chip
    - Near-Memory Compute
    - 3D DRAM
- Memory is all you need 论文？

2.5 开会时需要

- WEKA/VAST本身的商业模式（小文件问题？）
- 一个“落地GPU-Initiated IO的方案”

2.6 和符老师开会需要KVCache相关的数据

2.10 Square Kettle需要例会展示

2.18 square kettle due

### 2.11

- panel inheritance + Custom indicator
- LMCache
- RDMA的东西需要整理

### 2.14

- 检查一下为什么Jonathan的关于trades的部分没有融合到我的里面？
- iPad做题
- LMCache

### 2.16

- LMCache的分析
- 看semianalysis的inference相关的东西
- trading
- 开始投入进入NVMeVirt的开发

### 20

- vLLM的进一步深入 3h
- 听课 1h
- 对我们的问题进行一个基础的调研 2h

### 21

- 产品的基本构思和开始 3h
- trading产品的构思 4h

### 22

- 产品实现 7h

### 23

- 产品实现 7h

### 25

- trading product finalize
- 无法做vLLM产品的原因(slides)
- 继续做实验，有针对性的论文

# 2026-2-27 - 2026-3-25

[GPU KVSSD prototype](https://www.notion.so/GPU-KVSSD-prototype-3147a3ff359280fbb541c2907c729556?pvs=21)

- KVCache SSD论文大体成型
- SK trade infra
- Thierry Trading
- KVDPU systemc dev
- blockchain paper submission to journal
- Verisilicon调研
- Uber
- KV Compression paper impl

## CP1：2026-3-2晚

- 考试 2025-2-27 6:00 PM ok
- 开会 2025-2-27 7:00PM-7:30PM ok
- 开会 2025-2-28 6PM-8PM ok
- trade infra DBN files：2025-2-28晚due ok
- GPU KV SSD需要能够开始 2025-3-2晚上due
- 验证的最后的register部分要看完 2025-3-2晚上due

## CP2: 2026-3-5晚

- ~~Backtester 开工 & 理解制定计划 2025-3-3 晚 ok~~
- ~~验证的最后的register slides部分看完 2025-3-4 晚~~
- GPU KV CP2 2025-3-5晚
- GPU SSD的论文 2025-3-5晚
- blockchain paper submission to journal 2025-3-5晚
- driver license?(2025-3-4晚)
- Backtester完成 2025-3-6晚

## CP3: 2026-3-9晚

- ~~GPU KV CP3完成 2025-3-9晚~~
- Verisilicon调研
- smartswitch调研
- GPU SSD的论文实验 2025-3-9晚

## CP4: 2026-3-12晚

- ~~Backtester的进一步规划 2026-3-10晚~~
- GPU SSD的下一步
- GPU SSD的论文
- OpenClaw了解 2026-3-12晚

[3-12](https://www.notion.so/3-12-3217a3ff359280cf84ccd64130ca26e0?pvs=21)

## 2026-3-16晚

- Thierry Trading Doc reading 3-14
- ~~SK Trading Infra 3-14~~
- ~~canvas final project~~
- GPU SSD experiment continue 3-14
    - 完成目标：所有实验做完
- Learn to learn 学习：[https://gordicaleksa.medium.com/5-tips-to-boost-your-learning-d6eb5edfe6d](https://gordicaleksa.medium.com/5-tips-to-boost-your-learning-d6eb5edfe6d)
- RL+Robot调研学习
- Verisilicon调研
- ~~blockchain paper submission to journal~~
- ~~需要将我们的chipyard project进行打包和撰写大概的instruction~~

## 2026-3-19晚

- ~~Thierry Trading Doc feedback 3-18早~~
- ~~GPU SSD experiment continue 3-18中~~
    - ~~完成目标：完成SSD 同时读取的实验~~
- ~~KVDPU systemc 3-19晚~~

## 2026-3-23晚

- ~~slides修改 2025-3-20晚~~
- ~~DBN branch修改 2025-3-20 晚~~
- ~~简历完成 2025-3-20晚~~
- ~~Canvas quiz 3-22晚~~
- ~~SSE 2025-3-22晚~~
- ~~ASIC架构进一步实施 12~~
- ~~论文修改 2025-3-24晚~~
    - ~~title~~
    - ~~data~~
    - ~~reference~~
    - ~~format~~

## 2026-3-26晚

- ~~blockchain论文修改 3-25中午~~
- ~~进一步整理Trading infra，思考下一步 3-24下午~~
- ~~帮助Chris完成他的slides~~
- ~~LLM论文继续探索 3-25中午~~
- ~~ASIC架构问题探究+继续实现 3-26 晚上~~

## 2026-3-30晚

### blockchain论文提交

3-28早上

### KVDPU

~~For Llama-3.1-8B with bf16, per-token KV = `32 layers x 2 (K+V) x 8 kv_heads x 128 head_dim x 2 bytes(bfloat16)` = 131,072 bytes (128 KB per token). So `chunk_size=256` tokens = 256 x 128 KB = 32 MB per chunk.~~

- ~~搞清楚LMCache的per-layer的运作方式。目前假设：每个Layer的KVCache是: `token_num*2 (K+V) x 8 kv_heads x 128 head_dim x 2 bytes(bfloat16)` ，那么此时的per layer kvcache其实是一个变长，且单调递增的value~~ 3-27下午
    - ~~方式：做试验~~
- ~~自己写一个逻辑链条 3-27晚上~~
- ~~将整个的plan重新制作 3-30晚上~~

### Trading Infra

- ~~meeting  3-27晚上~~
- ~~Lazy loading 3-28晚上~~

### 调研

- ~~Learn to learn 学习：[https://gordicaleksa.medium.com/5-tips-to-boost-your-learning-d6eb5edfe6d](https://gordicaleksa.medium.com/5-tips-to-boost-your-learning-d6eb5edfe6d)~~
- ~~DoE Genesis项目学习 2026-3-29晚~~

# 2026-4月

## 2026-4-2晚

### Trading Infra

- ~~调研TradingView是否适合我们的项目 2026-3-31晚~~
- ~~为接下里我们的产品路线做计划 2026-3-31晚~~

### KVDPU

- ~~思考会上问题的解决方案 2026-4-2 晚~~
- ~~实现Python的model 2026-4-2 晚~~
- Chipyard的架构部署 2026-4-2 晚 **(暂时搁置)**
    - 把不需要的部分去掉（比如MSM）
    - 搞清楚如何把带DRAM的模型跑出来

### 调研

- ~~深度去看Chris的firmware defined的IDEA 2026-3-31晚~~
    - ~~想清楚和Chris 要讲什么（主要就是我们大体的产品方案和可能把Ulka整合进来？）~~
        - ~~CIM ADC? Ian?~~
        - ~~我们做digital 的部分（FFM & KVCache）~~
        - ~~Firmware? Compiler?~~

### 论文

- ~~理清现在的data-analysis的pipeline 2026-4-1晚~~
- ~~把另外一个per-layer的实验跑一下，总结一下数据 2026-4-1 晚~~

## 2026-4-6 晚

- Verisilicon调研
- ~~机器人学习 2026-4-5 晚~~
- OpenClaw部署

### Trading Infra

- ~~开会的slides 2026-4-3 晚上~~
- 实现滑动窗口 2026-4-4晚
    - 需要先用PRO跑一下 明确一下我们的实现方向

### 调研

- ~~机器人学习~~
    - ~~能够大概读一遍semianalysis的5篇文章 2026-4-5 晚~~
- Verisilicon&ulkasemi 调研
    - 了解这种design service公司的商业模式 2026-4-5 晚
    - 找出我们合作的契合点
- OpenClaw部署

### KVDPU

[KVcache](https://www.notion.so/KVcache-1f67a3ff35928056bd83d961081a8229?pvs=21)

- ~~整理一下所需的数据结构和对应的大小 → 整理成一张表~~
    - ~~用PRO跑一下，先整理出每个数据结构~~
    - ~~我们要解决的问题~~
- ~~根据新的AXI架构画出一个图~~

### 论文

- 写single-user local deploy论文

## 2026-4-19晚
### 论文
- ~~明确我们这篇论文要写什么 2026-4-17 下午~~
### Genesis
- ~~明确我们需要什么 2026-4-18晚上~~
- 进行申报材料的填写并发送
	- ~~完成除了Chris 那边发公司名字之外的所有部分~~ 2026-4-19晚上
### KVDPU
- 环境安装完成 2026
- -4-19晚上
### Trading Infra
- ~~完成我们关于滑动窗口问题的笔记 2026-4-17晚上~~
- 继续修完成我们的滑动窗口问题
### 调研
- 进行Chris说的verisilicon的掉要
