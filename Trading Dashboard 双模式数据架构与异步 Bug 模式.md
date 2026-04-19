---
date: 2026-04-18
tags: trading, frontend, lightweight-charts, architecture
related: "[[Lazy Load 链路与右向加载 Bug 分析]]"
---

# Trading Dashboard 双模式数据架构与异步 Bug 模式

这份笔记的背景:一次苏格拉底式对话之后的整理。之前斩杀了，心梗就是血管堵了，很容易引发心源性死亡的，张圣就是心源性猝死。你还可以搜一下什么程序员周末猝死当天还在批oa和被拉入工作群，他好像是呼吸心脏骤停。

在 P3 memory eviction + lazy load 的联合调试里被一堆 bug 淹没,脑子乱,所以重新自底向上把"**代码如何 handle 2-mode**"走了一遍。核心目的是:**下次再碰到类似 bug,能立刻知道它属于哪一层、该怎么想。**

---

## 1. 为什么要分两种模式

一次 backtest 以 200x 回放,用户面对两种相互矛盾的需求:

- **跟着策略跑**:看每一根新 bar,看实时 PnL(相当于 live mode)
- **停下来检查历史**:在某个回撤处停住,分析为什么,翻看历史 trade

这两种需求不能同时成立:如果图表一直跟最新 bar 跑,用户根本停不下来;如果图表完全停住,就看不到最新 bar。所以必须**区分两种模式**:

- **Follow mode(跟随):** 图表自动跟最新 bar 推进
- **Inspect mode(检查):** 图表停在某个历史段,SSE 继续在后台推,但**画面不动**

> **两种模式的本质区别不是"用户按了什么按钮",而是"viewport 里有没有最新那根 bar"。**

这条判据简单,但它的含义决定了整个数据架构。

---

## 2. 三层数据模型

理解 bug 的第一个抽象:数据**分三层存**,每一层是上一层的子集。

```
┌─────────────────────────────────────────────────────────────┐
│  rawBarsRef   (useStreamingData.js 管)                      │
│  [bar0, bar1, bar2, ..., barN]  最全的数据                  │
│  SSE 新 bar 进这里;lazy load 回填进这里                    │
│  总量由 BAR_CAP 上限控制(当前 500),超了触发 eviction      │
└─────────────────────────────────────────────────────────────┘
                          ↓ buildChartWindow() 取一段
┌─────────────────────────────────────────────────────────────┐
│  chart        (lightweight-charts 内部,Canvas/GPU)          │
│  [barA, barB, ..., barM]  rawBarsRef 的一个子集             │
│  只有 series.setData(...) 过的那一段在这里                  │
└─────────────────────────────────────────────────────────────┘
                          ↓ 用户拖 / zoom
┌─────────────────────────────────────────────────────────────┐
│  viewport     (屏幕上实际可见)                              │
│  [barX, ..., barY]  chart 中的一个窗口                      │
└─────────────────────────────────────────────────────────────┘
```

**关键不变量:**每一层都是上一层的子集 / 切片。

**关键观察:**这三层**可能互相走丢**,尤其是在 Inspect 模式下。大多数 bug 都源于某一层"漂移"而其他层没同步。

---

## 3. 两种模式下三层的对齐关系

| | rawBarsRef 最右 | chart 最右 | viewport 最右 |
|---|---|---|---|
| **Follow** | 最新 SSE bar | 最新 SSE bar | 最新 SSE bar |
| **Inspect** | 最新 SSE bar(仍在更新) | 冻结在用户当前看的那段 | 在 chart 范围内,但不一定在 chart 最右 |

Inspect 模式下 **chart 跟 rawBarsRef 会"走丢"** —— SSE 继续在 rawBarsRef 右侧追加,但 chart 被冻结不跟随。

---

## 4. Inspect 模式下的数据淘汰难题

SSE 在 200x 下每秒推十几根 bar。用户停在 Dec 03 inspect 半分钟,rawBarsRef 可能涨到几千根。必须淘汰。

### 直觉解法(错):淘汰最左边

```
淘汰前:rawBarsRef = [Dec 03, Dec 03, ..., Dec 06]   (超过 BAR_CAP)
淘汰后:rawBarsRef = [Dec 04, Dec 05, ..., Dec 06]   (砍掉 Dec 03)
```

**问题:用户正在看 Dec 03。砍了用户正在看的数据,违背 inspect 模式的初衷。**

这里有一个微妙点:虽然 rawBarsRef 丢了 Dec 03,但 chart 内部还有一份 Dec 03 的拷贝(因为 `series.setData()` 之后 lightweight-charts 自己存了一份)。所以画面不会立刻崩。但接下来用户向左拖触发 lazy load,代码要算 "fetch 之前的 anchor 是什么?",如果用 `rawBarsRef[0].time`,得到的是 Dec 04 —— fetch Dec 04 之前 —— 得到 Dec 03 的数据 —— 已经在 chart 里了 —— 重复数据,setData 之后 chart "跳" 到错位置。

> **这就是"chart / ref drift"bug 的来源。** Commit `6323f15` 修了它,方法是引入 `chartDataLeftEdgeRef` 独立追踪 chart 最左边的时间,lazy load 用这个值而不是 `rawBarsRef[0].time`。

### 两种正确设计

#### 设计 A:两个独立结构(概念上清晰)

```
rawBarsRef   : [live zone]      ← 只存最新右端,SSE 推入,左端淘汰
chartDataRef : [inspect zone]   ← 只存用户看的那段,lazy load 进这里
```

切换模式时:
- Follow → Inspect:`chartDataRef` 从 `rawBarsRef` 分离,之后 SSE 只进 `rawBarsRef`
- Inspect → Follow("Go to Latest"):`chartDataRef = rawBarsRef`

**缺点:**用户 inspect 时向右拖到 live zone 附近,需要判断"这个时间的数据在 chartDataRef 还是 rawBarsRef 里",要写额外分支代码。

#### 设计 B:单一结构,双锚点淘汰(当前代码的选择)

```
rawBarsRef : [inspect zone] ... gap ... [live zone]
              ↑ 左锚                    ↑ 右锚
              (用户在看)                (SSE 在推)
```

中间那段(inspect 和 live 之间的)被淘汰。淘汰区域如果用户 drag 回去,触发 lazy load 回填。

**优点:**只有一个 source of truth。lazy load 只问一个问题:"这段时间的数据在 rawBarsRef 里吗?在就画,不在就 fetch。"不用区分"在哪个结构"。

> **两个设计存储的数据本质上一样**(inspect zone + live zone 两部分),只是打包方式不同。当前代码选了 B。

---

## 5. anchorTime:决定 chart 里放哪些 bar

rawBarsRef 包含 `[inspect zone] + gap + [live zone]`,如果全塞给 `series.setData()`,lightweight-charts 会把两段拼接起来画,x 轴从 Dec 03 14:02 "跳" 到 Dec 06 10:00 —— 用户看到的是**假的连续时间**,误导。

所以必须从 rawBarsRef 里**挑一段**再 setData。这是 `buildChartWindow(rawBarsRef, anchorTime)` 的作用。

**anchorTime 是什么:**"用户眼睛现在看哪个时间"。通常是 `getVisibleRange()` 返回的中点。

**buildChartWindow 怎么用 anchorTime:**

```
以 anchorTime 为圆心,往左取 leftSlack 根,往右取 rightSlack 根,凑出一个 BAR_CAP 大小的窗口。
```

为什么不简单地"挑最左边的 inspect zone"?因为这样用户向右拖动立刻就碰到右边缘,触发不必要的 lazy load。**对称缓冲**给用户左右拖动留余量。

---

## 6. Logical range save/restore:决定 viewport 看哪里

`buildChartWindow` 解决了"哪些 bar 进 chart",但还没解决"viewport 显示其中的哪一段"。

**关键副作用:**`series.setData()` 会把 visible range 重置(通常 fit-all)。

假设 setData 前 viewport = `[Dec 03 13:58, Dec 03 14:04]`(6 根 bar 宽,约 6 分钟)。setData 之后 chart 把**整个新窗口 500 根 bar** 塞进 viewport(500 分钟 ≈ 8 小时宽)—— 用户眼前突然缩小,找不到刚才看的那几根 bar。

### 错误解法:保存时间范围

```js
const saved = chart.timeScale().getVisibleRange()   // {from: Dec 03 13:58, to: Dec 03 14:04}
series.setData(newBars)
chart.timeScale().setVisibleRange(saved)
```

**踩过的坑:**`getVisibleRange()` 返回的是 **"可见区间 ∩ 实际数据范围"**。如果 viewport 稍微超出数据边缘(右侧空白),它被截断。多次 save/restore 之后 viewport **越缩越小**,最后 1 根 bar 宽。

### 正确解法:保存逻辑范围

```js
const saved = chart.timeScale().getVisibleLogicalRange()   // {from: 12.3, to: 18.7}  ← 数组下标
series.setData(newBars)   // 假设左侧 prepend 了 N 根
chart.timeScale().setVisibleLogicalRange({
  from: saved.from + N,
  to:   saved.to   + N
})
```

逻辑范围用**数组下标**而不是时间,不会被数据边界截断。只要知道 prepend 了多少根就能精确恢复。

### anchorTime vs logical range 的职责分离

| 机制 | 决定 | 错了会怎样 |
|---|---|---|
| anchorTime | chart 里**有哪些 bar** | chart 里根本没有用户在看的那根 bar → 画面跳到别的地方 |
| logical range save/restore | chart 里**viewport 看哪一段** | chart 里 bar 对,但 viewport fit-all → 画面缩放 |

**两件事独立,缺一不可。**

---

## 7. Lazy load 的完整流程

```
1. 用户拖到触发阈值 → 检测到 nearLeftEdge
2. fetchLockRef 检查:已有 fetch 在飞?有就跳过
3. 记下 generationRef snapshot(应对 TF/run 切换)
4. 发起 fetch
5. 数据回来,检查 generationRef:变了就丢弃
6. 在 setData 之前:
      const saved = chart.getVisibleLogicalRange()   ← 这里才 save
      const anchorTime = getVisibleRange().midpoint  ← 此刻真实位置
7. merge 进 rawBarsRef
8. __isDataUpdating = true
9. const {bars} = buildChartWindow(rawBarsRef, anchorTime)
10. series.setData(bars)   ← 触发 range change 事件,被 __isDataUpdating 屏蔽
11. chart.setVisibleLogicalRange({from: saved.from + N, to: saved.to + N})
12. __isDataUpdating = false
13. fetchLockRef 解锁
```

每一步的顺序都不是随意的。下面那 5 类 bug 就是理解每一步**为什么非得这么做**的角度。

---

## 8. 五种异步 bug 模式

这五种是"异步 / 事件驱动系统"的通病,不是 trading chart 特有的。掌握了模式,**下次做 infinite scroll 表格 / 实时 dashboard 都会复现**。

### Bug #1: Saved logical range 过期

**场景:**fetch 触发时就 save,300ms 后 fetch 回来 setData + restore,结果 viewport 回弹到用户几百毫秒前的位置。

**原因:**快照时机太早。用户在 fetch 飞行期间继续拖动了,旧 saved 值过期。

**解法:**把 save 移到 **setData 之前的那一瞬间**,让 saved 反映"此刻"真实 viewport。

### Bug #1': 并发多 fetch

**场景:**拖动快,onRangeChange 连发,每次都看到 "near edge",发起多个 fetch 并行。

**原因:**无互斥。

**解法:**`fetchLockRef` 单飞行锁。

```js
if (fetchLockRef.current) return
fetchLockRef.current = true
fetchBars(...).finally(() => { fetchLockRef.current = false })
```

### Bug #2: TF / Run 切换污染

**场景:**fetch 1-minute 数据飞行中,用户切 TF 到 1H。旧 fetch 回来,merge 进去,rawBarsRef 变成 1m + 1H 混合。

**原因:**异步回来时不知道 UI 状态变了。

**解法:**`generationRef` 代际计数。切 TF/run 时 `generation++`。fetch 触发时记下 snapshot,回来时对比,不一致就丢弃。

### Bug #3: 反方向拖动(未修,可接受)

**场景:**左拖触发左 fetch,飞行中反向右拖。fetch 回来还是 prepend 老数据。

**原因:**没有请求级别的 cancellation。

**现状:**不修。靠 fetchLock 防叠加,回来就认,轻微内存/带宽浪费,无视觉 bug。真要修可以用 `AbortController` + 回来时再校验方向。

### Bug #4: 狂拖抖动

**场景:**trackpad 滚动 60Hz 触发 onRangeChange,每次都跑 near-edge 判断。

**原因:**输入事件频率 >> 决策频率。

**解法:**200ms debounce。"拖动停稳 200ms 才决策一次"。用户扫过边缘再离开,根本不触发。

### Bug #5: setData 触发自循环

**场景:**setData + setVisibleLogicalRange 都会触发 `visibleLogicalRangeChange` 事件,订阅者看不出"是用户拖的还是代码调的",于是再次触发 fetch,然后 setData,然后再触发...

**原因:**事件不区分来源。

**解法:**`__isDataUpdating` 标志位。setData 前置 true,完成后置 false。事件处理器看到 true 就 return。

### 抽象小结

| Bug | 本质 |
|---|---|
| #1 | 状态快照时机错了(太早) |
| #1' | 缺并发控制 |
| #2 | 异步回来时世界已变 |
| #3 | 用户中途改主意,未取消旧请求 |
| #4 | 输入事件频率 >> 决策频率 |
| #5 | 程序操作和用户操作共享事件流 |

---

## 9. 碰到新 bug 时的诊断清单

**先问:是哪一层的问题?**
- 数据问题(rawBarsRef 里对不对?)→ eviction 或 merge 逻辑
- chart 问题(setData 传的对不对?)→ buildChartWindow / anchorTime
- viewport 问题(用户看到的位置对不对?)→ logical range save/restore
- 模式问题(Follow/Inspect 判定错?)→ isFollowingRightEdge 翻转逻辑

**再问:是不是异步 / 事件驱动的通病?**
- 状态快照早了?→ Bug #1
- 多次触发?→ Bug #1'
- 状态中途变了?→ Bug #2
- 事件风暴?→ Bug #4
- 自循环?→ Bug #5

这两个维度的交叉大概能覆盖大多数情况。

---

## 10. 关键文件索引

| 文件 | 负责 |
|---|---|
| `viz/src/hooks/useStreamingData.js` | 主战场:rawBarsRef、Follow/Inspect、lazy load、eviction |
| `viz/src/components/BaseChart.jsx` | `subscribeVisibleLogicalRangeChange` + near-edge 检测 |
| `viz/src/hooks/useLazyBars.js` | 封装 fetch 调用 |
| `viz/src/panels/PricePanel.jsx` | 消费 rawBars 并 setData 给 chart |
| `viz/backend/core/questdb_client.py` | 后端 bars/fills/equity 查询(踩过 SAMPLE BY + LIMIT + ORDER DESC 的坑) |

---

## 11. 一句话记忆

> **bug 的 90% 都是"某一层的状态跟另一层不同步"。** 数据有三层(ref / chart / viewport),模式有两种(follow / inspect),异步有五类坑。把这几个维度组合一下,大多数问题都能快速定位在哪个格子里。
