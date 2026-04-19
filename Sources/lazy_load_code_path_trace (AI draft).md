---
type: ai-draft
source: AI 代码追踪
generated_date: 2026-04-11
generator: Claude Opus 4.6
prompt_gist: 追踪 make-money-infra 中 lazy load 的完整调用链（左滑/右滑/zoom 三种场景）
project:
  - "[[Trading Workspace]]"
status: raw
tags:
  - ai-drafts
  - trading
  - lazy-loading
---

> ⚠️ **这是 AI 一次性生成的草稿，不是我写的。** 只作参考原料。我的理解应体现在 root 里的 evergreen/project notes 中，那些 notes 会 `[[link]]` 回到本文件。详见 [[笔记原则与 AI 协作准则]] Part 2。

# Lazy Load 调用链追踪

基于 `make-money-infra/viz/src/` 代码。涉及两套 hook：
- `useLazyBars.js` — 批量模式（非 streaming），当前 streaming 场景下**未使用**
- `useStreamingData.js` — streaming 模式下的 lazy load，本文追踪的对象

## 统一入口链

三种场景（左滑、右滑、zoom out）共享同一条入口链：

```
BaseChart.jsx:403  subscribeVisibleLogicalRangeChange
  │  200ms debounce，跳过 __isDataUpdating / scrollAnimation / isDragging
  ▼
PricePanel.jsx:29  handleVisibleRangeChange(range, scrollPos)
  │  1. controls.updateFollowingFromScroll(scrollPos)  → 更新 follow/inspect 状态
  │  2. controls.lazyLoadIfNeeded(range)               → 触发 lazy load 判断
  ▼
useStreamingData.js:1350  lazyLoadIfNeeded(logicalRange)
```

## 前置守卫（1350-1370 行）

进入 `lazyLoadIfNeeded` 后，依次检查：
- `lazyFetchLockRef.current` — 是否有请求正在进行
- `!runId` — 是否有有效 run
- `Date.now() - lazyLastFetchTimeRef.current < 2000` — 2 秒冷却
- `!bars.length` — rawBarsRef 是否有数据
- `priceChart.timeScale().getVisibleRange()` — 能否获取 visible time range

## 方向判定（1374-1390 行）

```javascript
// 左侧触发
const nearLeftEdge = logicalRange.from < 1

// 右侧触发（仅 inspect 模式 + streaming 期间有 gap）
const nearRightEdge = chartRightEdge
  && !isFollowingRef.current
  && hasRightGapToLive()
  && visibleTimeRange.to > chartRightEdge - 600

if (nearLeftEdge && !lazyNoMoreRef.current) {
  fetchDirection = 'left'
  fetchTime = bars[0].time
} else if (nearRightEdge) {
  fetchDirection = 'right'
  fetchTime = chartDataRightEdgeRef.current
}
```

`hasChartDataGapToLive()`（198-203 行）：比较 chart 右边缘和 rawBarsRef 最新 bar 的时间。

## API 调用（1398-1407 行）

| 方向 | 调用 | 含义 |
|------|------|------|
| 左 | `fetchBarsFromServer(runId, tf, null, bars[0].time, 500, 'desc')` | 取 bars[0] 之前的 500 根，最新优先 |
| 右 | `fetchBarsFromServer(runId, tf, chartDataRightEdgeRef, null, 500, 'asc')` | 取右边缘之后的 500 根，时间升序 |

底层：`viz/src/utils/api.js:91` → `GET /api/runs/bars`

后端：`viz/backend/routes/history.py:64-83` → QuestDB 查询，含 ASOF JOIN 嵌入 equity/position。

## 数据 merge（1418-1434 行）

```javascript
// 1. Dedup
const existingTimes = new Set(bars.map(b => b.time))
const newBars = result.bars.filter(b => !existingTimes.has(b.time))

// 2. 提取嵌入的 equity/position（来自 QuestDB ASOF JOIN）
const { equityPoints, positionPoints } = extractStateSnapshotsFromBars(newBars)
rawEquityRef.current = mergePointUpdates(rawEquityRef.current, equityPoints)
rawPositionRef.current = mergePointUpdates(rawPositionRef.current, positionPoints)

// 3. 合并 + 排序
rawBarsRef.current = [...newBars, ...bars].sort((a, b) => ...)
```

`mergePointUpdates`（28-44 行）：Map 去重 + sort。
`extractStateSnapshotsFromBars`（60-74 行）：从每根 bar 提取 `{time, equity}` 和 `{time, position}`。

## Resample（1437-1451 行）

merge 后对每个 panel 的 timeframe 重新聚合：
```javascript
pricePs.bars = resampleBars(rawBarsRef.current, priceTf)
equityPs.bars = resampleBars(rawBarsRef.current, equityTf)
```

## Chart 更新（1457-1529 行）

### Price chart（1457-1493 行）
```javascript
series.priceSeries.setData(bars)        // 全量替换
series.volumeSeries.setData(volData)     // 全量替换

// Viewport 调整
if (fetchDirection === 'left') {
  // 左移 logicalRange 补偿新增 bars
  restoredLogicalRange = { from: saved.from + addedBarsLeft, to: saved.to + addedBarsLeft }
} else {
  restoredLogicalRange = savedPriceLogicalRange  // 右向：不动
}
chart.timeScale().setVisibleLogicalRange(restoredLogicalRange)
```

### Equity chart（1497-1529 行）
```javascript
const { normalizedEquity, normalizedPosition } = buildOverlaySeriesForBars(
  equityPs.bars, equityTf, rawEquityRef, rawPositionRef,
  lastEquityValueRef.current, lastPositionValueRef.current
)
eqSeries.equitySeries.setData(eqPoints)
eqSeries.positionSeries.setData(posPoints)
```

`buildOverlaySeriesForBars`（46-58 行）→ `buildCarryForward`（80-101 行）：对每根 bar 做 equity/position 的 forward-fill。

## 左向 vs 右向的结构性差异

|             | 左向                      | 右向                                        |
| ----------- | ----------------------- | ----------------------------------------- |
| 触发条件        | `logicalRange.from < 1` | inspect 模式 + gap to live + 距右边缘 < 600s    |
| API 方向      | `order=desc`            | `order=asc`                               |
| Viewport 调整 | 左移补偿                    | 不动                                        |
| 数据竞争        | **无** — 纯历史区域           | **有** — fetch 区域可能和 SSE 推送的 rawBarsRef 重叠 |
| 触发频率        | 有 `lazyNoMoreRef` 终止    | 无终止条件（只要 gap 存在就可能反复触发）                   |

## 相关辅助函数

### trimByTimeRanges（681-714 行）
内存淘汰。过滤 rawBarsRef / rawEquityRef / rawPositionRef / closedTradesRef / markersRef / customIndicatorsRef / panelResampledRef，只保留指定时间范围内的数据。

被 `evictRefs()`（720-794 行）调用：
- Follow 模式：保留最近 `BAR_CAP` 根 bar
- Inspect 模式：dual-anchor，保留 inspect zone + live zone

### syncChartsToRefs（801-896 行）
批量同步所有 chart 的数据。调用时机：
- streaming 期间每 50 根 bar
- inspect → follow 切换时
- goToLatest 时

## 文件索引

| 文件 | 职责 |
|------|------|
| `components/BaseChart.jsx:403` | visible range 变化订阅 |
| `panels/PricePanel.jsx:29` | handler 分发 |
| `hooks/useStreamingData.js:1350-1541` | lazy load 主逻辑 |
| `hooks/useLazyBars.js` | 批量模式 lazy load（streaming 下未使用） |
| `utils/api.js:91` | `fetchBarsFromServer` API 封装 |
| `backend/routes/history.py:64-83` | REST 端点 |
| `backend/questdb_client.py:286-314` | QuestDB 查询（ASOF JOIN） |
