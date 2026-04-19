# Time Navigation Workspace: Implementation Path

## What — 我们要解决什么问题

我们的 trading panel 正在从一个"流式图表播放器"升级为一个**以时间轴为核心的 run workspace**。

目前的产品有两个根本性限制：

**限制 1：浏览器是 archive，不是 navigator。**

当前 streaming 模式下，所有 1-minute bars 从第一根到最后一根都堆在浏览器内存里。一周的 backtest（7k bars）没问题，但一个月（30k bars）开始吃力，一年（525k bars）会直接崩溃。浏览器不应该存全量数据 — 它只应该存用户"此刻正在看的那一段"。

**限制 2：所有数据通过同一条 SSE 管道从头推到尾。**

历史数据和实时数据混在同一条 SSE 流里。用户点 Run 之后，系统从第一根 bar 开始一根一根推到图表上。这意味着：
- 无法"只看最近一段" — 必须等所有数据推完
- 无法"跳到中间某个时间" — 必须顺序播放到那里
- 无法"换一个 timeframe" — 必须用浏览器里的全量 raw data 重新聚合

**核心问题一句话：** 我们的前端把"数据传输"和"数据浏览"绑死在了一起。用户只能按照数据到达的顺序看，不能自由地沿时间轴导航。

---

## Why — 为什么我们要解决这个问题

### 用户真正需要的是什么

用户使用 backtest panel 的核心动作只有一个：**沿着时间轴导航，理解 run 的行为。**

具体来说，用户在一次典型的 backtest 分析中会做这些事：

1. 跑 backtest，看 equity 曲线逐步形成
2. 发现某段回撤，暂停，点击那笔可疑的 trade
3. 三张图（Price / Equity / Indicator）同时跳到那个时间点
4. 从 1-min 切到 1H 看更宏观的 price regime
5. 往左拖看之前发生了什么
6. 回到最新位置，继续看 run 的进展
7. Run 结束后，zoom out 看全局，开始正式复盘

**这些动作的共同点：它们都是"时间导航"。** 左拖、右拖、点 trade、切 TF、zoom in/out — 都是用户在时间轴上移动视角的不同方式。

### 现在的架构为什么支撑不了

```mermaid
graph LR
    subgraph 现在
        BT[BackTester] -->|SSE: 所有 bars 从头到尾| Browser
        Browser -->|存全量 raw data| Memory[浏览器内存]
        Memory -->|client-side resample| Chart
    end
```

- SSE 是唯一的数据入口 — 没有"按需拉取某段历史"的能力
- 浏览器是唯一的数据存储 — 没有"丢掉旧数据、需要时再取"的能力
- Client-side resample 是唯一的聚合方式 — 全量 raw data 在内存里做聚合，数据量大了就爆

### 应该变成什么

```mermaid
graph LR
    subgraph 目标架构
        SSE[SSE] -->|只推新增的 bar| DWC[Data Window Controller]
        QuestDB[QuestDB History API] -->|按需拉取历史段| DWC
        DWC -->|只保留 viewport 附近| Chart
    end
```

- SSE 只负责"新产生的数据"（右边缘追加）
- History API 负责"用户想看的历史段"（按需拉取）
- Data Window Controller 统一协调：什么时候从哪里取数据、保留多少、丢弃什么

---

## How — 如何解决

### 总体思路：分离历史与实时，统一导航体验

我们需要做的核心改变是：**让前端同时拥有两个数据来源，但用户感受到的是一个统一的时间导航体验。**

```mermaid
flowchart TD
    User[用户动作] --> DWC[Data Window Controller]
    
    SSE[SSE 实时流] --> DWC
    History[History API<br/>QuestDB] --> DWC
    
    DWC --> Hot[Hot Window<br/>viewport 附近的 raw data]
    DWC --> Warm[Warm Cache<br/>粗粒度全局概览]
    DWC --> Panels[Price / Equity / CI / Trades]
    
    Hot -.超预算.-> Evict[淘汰远离 viewport 的数据]
```

这就是研究文档中所说的 **"bimodal data sourcing, unimodal UI contract"** — 后端有 streaming 和 history 两套来源，但前端只暴露一套时间导航体验。

---

### 第一部分：Workspace 状态机 — 用户在哪种模式下

用户和 workspace 的交互可以用一个状态机来描述：

```mermaid
stateDiagram-v2
    [*] --> prepared: 选择 run
    
    prepared --> running_follow: 点击 Run
    
    running_follow --> running_inspect: 左拖 / 点 trade / 切 TF / zoom
    running_inspect --> running_follow: Go to latest
    
    running_follow --> completed_explorable: stream_end
    running_inspect --> completed_explorable: stream_end
    
    completed_explorable --> prepared: Reset
```

**每个状态意味着什么：**

**prepared** — 用户选了 run，但还没开跑。workspace 已经知道 strategy、instrument、indicators、初始资金。这些信息来自 `GET /api/runs/{run_id}`，在 SSE 连接之前就能拿到。此时的价值是：**让用户知道自己即将看什么，而不是面对一片空白。**

**running_follow** — 默认模式。SSE 在推新数据，图表贴着最右边。用户在"看 run 正在形成"。这个阶段的关键行为：
- 新 bar 到达 → 自动追加到右边缘
- 图表自动滚动跟随最新数据
- 如果内存超预算 → 自动淘汰最左边的旧数据

**running_inspect** — 用户脱离了最右边，在检查历史中的某一段。SSE 还在后台继续推数据，但图表不再自动跟随。触发这个状态的动作：任何让 viewport 离开最新位置的操作。恢复 follow 的方式：点 "Go to latest" 按钮。

**completed_explorable** — run 结束了，但 workspace 还活着。这是 backtest 分析最有价值的阶段 — 用户开始正式复盘。TF 切换、sync、lazy load 全部继续工作。这个状态靠 `isStreaming` 和 `hasStreamData` 的分离来实现（已有）。

---

### 第二部分：每个用户动作触发什么 — 两个简单判断

面对任何用户动作，系统只需要回答两个问题：

```mermaid
flowchart TD
    A[用户动作] --> B{离开最新位置了吗?}
    B -->|是| C[进入 inspect]
    B -->|否| D[继续 follow]
    
    C --> E{本地数据够吗?}
    D --> E
    
    E -->|够| F[本地渲染/重采样]
    E -->|不够| G[后端补数据]
```

**判断 1：这个动作有没有让用户离开最新位置？**
- 是 → 退出 follow，进入 inspect
- 否 → 继续 follow

**判断 2：当前本地数据够不够支撑这个动作？**
- 够 → 本地直接渲染（resample / sync）
- 不够 → 去后端补数据（lazy load / server-side aggregation）

**套到具体动作上：**

| 动作 | 离开最新？ | 本地够吗？ |
|------|-----------|-----------|
| 左拖 | 是 | 可能不够 → lazy load |
| 右拖（回到最新附近） | 否 → reattach follow | 通常够 |
| 点某笔 trade 跳转 | 是 | 看那段是否已加载 |
| 切 TF（1m → 1H） | 看是否还贴着最新 | 可能需要 server-side aggregation |
| zoom out | 看是否还贴着最新 | 可能需要更粗粒度 |
| 打开新 indicator | 通常不离开 | 可能需要 warm-up bars |
| Go to latest | 否 → 恢复 follow | 通常够 |

---

### 第三部分：浏览器内存策略 — 三层数据模型

浏览器不应该是 archive，只应该是 navigator + working set。数据分三层：

```mermaid
flowchart LR
    subgraph 浏览器
        Hot[Hot Window<br/>viewport ± buffer<br/>raw 1-min bars]
        Warm[Warm Cache<br/>全局粗粒度概览<br/>1H/1D 聚合]
    end
    
    subgraph 后端
        Cold[Cold History<br/>QuestDB + Parquet<br/>完整数据]
    end
    
    Hot -.淘汰旧数据.-> Cold
    Cold -.按需拉取.-> Hot
    Cold -.聚合查询.-> Warm
```

**Hot Window** — 给主图细看。只保留用户当前 viewport 附近的 raw data + 左右 buffer。建议起步参数：
- visible raw target: ~2,000 bars
- left/right buffer: 各 ~2,000 bars
- raw cap per series: ~20,000 bars

**Warm Cache** — 给全局感。不是逐根 bar 精读，而是粗粒度表示（1H / 1D 聚合）。可以用于 navigator/minimap、全局 equity 概貌、drawdown 概貌。

**Cold History** — 完整数据留在 QuestDB / Parquet。用户拖过去、跳过去、zoom 出去时再取。浏览器丢掉的只是本地缓存，不是历史本身。

**Streaming 期间的特殊情况：** 当用户在 inspect 模式检查历史时，SSE 还在右边继续推新数据。这时形成"双锚点"：

```mermaid
flowchart LR
    L[Left: inspect zone<br/>用户正在看的历史段] --- M[Middle gap<br/>可压缩/可淘汰]
    M --- R[Right: live zone<br/>最新 streaming 数据]
```

左边保用户正在看的，右边保最新推来的，中间可以压缩或丢弃。

---

### 第四部分：Data Window Controller — 统一控制层

现在我们的 lazy loading primitives（fetch lock、earliest time tracker、no-more-data flag）散落在 `useLazyBars` hook 里。这些需要提升为一个统一的 **Data Window Controller**，管理所有数据相关的决策。

```mermaid
flowchart TD
    Intent[用户意图<br/>follow / pan / click trade /<br/>zoom / TF change] --> DWC[Data Window Controller]
    
    DWC --> A{当前 hot window<br/>覆盖目标时间范围吗?}
    
    A -->|Yes| B{当前数据密度<br/>适合这个缩放级别吗?}
    A -->|No| F[Fetch history<br/>to / countBack / order=desc]
    
    B -->|Yes| L[本地 sync / resample]
    B -->|No| G[切到更粗粒度<br/>或 fetch aggregated]
    
    F --> M[Merge + dedupe +<br/>更新 earliest/latest/noMoreHistory]
    G --> M
    L --> R[渲染 panels]
    
    M --> X{超过前端内存预算?}
    X -->|No| R
    X -->|Yes| E[淘汰远处 raw chunks<br/>保留 overview + trade index]
    E --> R
```

**这个 controller 要管什么状态：**
- 当前 run 是谁、是 backtest 还是 live
- 当前是 follow 还是 inspect
- 每个 panel 的 viewport 是什么、TF 是什么
- 每种 series 已经加载到什么范围
- 是否 no more history
- 是否有请求正在进行（fetch lock / debounce / cancel）
- 当前内存预算使用情况

---

### 第五部分：完整用户流程 — Backtest 模式

把所有部分串起来，一个完整的 backtest 用户流程是：

```mermaid
sequenceDiagram
    participant U as 用户
    participant UI as Workspace
    participant DWC as Data Window Controller
    participant S as SSE
    participant H as History API

    U->>UI: 选择 run
    UI->>H: GET /api/runs/{run_id}
    H-->>UI: metadata / indicators / initial equity

    U->>UI: 点击 Run
    UI->>S: 打开 EventSource

    loop Backtest 运行中
        S-->>DWC: bars / equity / trades / indicators
        DWC-->>UI: 追加右边缘 + 更新 panels
        DWC->>DWC: 检查内存预算，必要时淘汰旧数据
    end

    U->>UI: 发现异常，左拖 / 点 trade
    UI->>DWC: navigation intent

    alt 本地数据够
        DWC-->>UI: 本地 sync + resample
    else 需要更多历史
        DWC->>H: fetch history
        H-->>DWC: bars + noMoreHistory
        DWC-->>UI: prepend / aggregate / render
    end

    S-->>DWC: stream_end
    DWC-->>UI: completed but explorable

    U->>UI: 正式复盘：zoom out / 切 TF / 点 trades
```

**分步说明：**

**Step 0 — 选 run，建立上下文。** 不是先看图，而是先知道"我在看什么"。Strategy name、instrument、indicators、初始资金 — 这些来自 run metadata API。

**Step 1 — 点 Run，进入 follow mode。** 默认贴着最右边。用户此刻的心智模型是"我在看这个 run 正在形成"。

**Step 2 — Progressive overview 逐步长出来。** 随着 SSE 推送，equity 曲线在长、trades 在累积、metrics 在更新。Overview 不是"完整回测概览"，而是"到当前为止的 run 形状"。

**Step 3 — 发现异常，进入 inspect。** 用户看到回撤、异常 fill、signal 变化，开始检查。动作可以是：pause、点 trade、左拖、zoom out、切 TF。SSE 继续在后台推数据，但图表不再跟随。

**Step 4 — Controller 判断本地够不够。** 够 → 本地处理。不够 → history fetch。太粗 → 切 LOD。超预算 → 淘汰旧数据。

**Step 5 — stream_end，进入 completed_explorable。** Run 结束，但 workspace 继续活着。这是 `isStreaming` vs `hasStreamData` 分离的价值所在。

**Step 6 — 正式复盘。** 用户做最有价值的分析：zoom out 看全局、jump to max drawdown、点 suspicious trades、切 TF 看不同粒度、对比 price / equity / indicators。

---

### 第六部分：已有基础 — 我们不是从零开始

| 能力 | 现状 | 还需要什么 |
|------|------|----------|
| SSE 实时流 | ✅ K-way merge 从 Redis streams 推送 | 需要支持"从某个时间点开始推" |
| History API | ✅ QuestDB bars + SAMPLE BY + order=desc | 需要支持更多 series（equity、fills） |
| Lazy loading | ✅ `useLazyBars` + `fetchBefore` + merge | 需要统一到 Data Window Controller |
| History mode | ✅ `?mode=history` 初始加载最后 N bars | 需要与 streaming mode 融合 |
| Chart sync | ✅ ChartSyncContext + trade click jump | 已经是 time navigation 的雏形 |
| State separation | ✅ `isStreaming` vs `hasStreamData` | 需要加 `isFollowingRightEdge` |
| TF switch | ✅ Client-side resample | 需要 server-side aggregation fallback |
| Run metadata | ✅ `/api/runs/{run_id}` | 已有 |
| Memory eviction | ❌ 不存在 | 需要实现 |
| Follow/inspect mode | ❌ 不存在 | 需要实现 |
| Progressive overview | ❌ 不存在 | 需要 navigator/minimap/KPI strip |
| Data Window Controller | ❌ 散落在各 hook | 需要统一 |

---

### 第七部分：实现优先级

基于用户价值和工程依赖，建议的实现顺序：

**P0 — 融合 streaming 和 history（核心架构改变）**

让 SSE 不再从头推所有数据。而是：
1. 页面加载时，从 QuestDB 拉最近 N bars 作为初始数据
2. SSE 只推"从那个时间点之后的新 bar"
3. 用户往左拖 → lazy load from QuestDB

这一步让"浏览器不再是 archive"成立。

**P1 — Follow / Inspect mode 切换**

加 `isFollowingRightEdge` 状态。用户拖离最新位置 → inspect；点 Go to latest → follow。SSE 在 inspect 模式下继续推数据但不移动 viewport。

**P2 — Server-side TF aggregation**

TF 切换不再只靠 client-side resample。Stream 结束后（或 history mode），切 TF → `GET /api/runs/bars?tf=1H` → QuestDB SAMPLE BY 返回聚合好的 bars。

**P3 — Memory eviction**

当 raw data 超过预算，淘汰离 viewport 最远的 chunks。保留 overview cache 和 trade index。

**P4 — Progressive overview layer**

Navigator strip / minimap / KPI strip。让 "overview first" 在 streaming 场景里真正成立。

---

### 一句话总结

**我们不是在做一个 "会 streaming 的图表" 加一个 "lazy loading 补丁"。我们是在做一个"在 run 进行中始终可导航、但前端内存始终有界的 time workspace"。** Lazy loading、TF switch、trade click jump、follow mode、memory eviction — 都是这个 workspace 的不同入口，不是零散的功能。
