---
created: 2026-04-11
categories:
  - "[[Projects]]"
tags:
  - trading
  - debugging
status: in-progress
---

# Lazy Load 链路与右向加载 Bug 分析

> 参考资料：[[lazy_load_code_path_trace (AI draft)]]、[[time_navigation_workspace]]

## 我想解决的问题

<!-- 用你自己的话描述：dual-anchor 是什么？你观察到的 bug 症状是什么（卡顿、锯齿）？在什么操作下出现？ -->
- dual-anchor的意义：我们想要维护2套系统，即follow-mode和Inspect-mode，inspect-mode下我们希望允许用户在向左拖动的同时能够在右边streaming，那么因此我们需要有在维护最右端的rawdatabuf的同时维护一个当前左拖后视窗的chart和viewport
- 现在的bug：当我在streaming时先左移动然后右移动时，equity呈现锯齿状 & price完全不Update -> price突然update一大段 & 上一部分的锯齿状 -> 下一段锯齿状开始。


## 系统里的三层东西

- **rawBarsRef**（数据层）: 纯数据，也就是一个list，里面是所有的bars数据，比如
```
[{
    time: 1712000000,
    open: 100, high: 102, low: 99, close: 101, volume: 500,
    equity: 10500,    // ← ASOF JOIN 嵌入的
    position: 3       // ← ASOF JOIN 嵌入的
  },{
    time: 1712000001,
    open: 100, high: 102, low: 99, close: 101, volume: 500,
    equity: 10500,    // ← ASOF JOIN 嵌入的
    position: 3       // ← ASOF JOIN 嵌入的
  },...]
```
- **chart**（显示层）: 是lightweight-charts自己创建的一个图表的对象，内部有自己的数据副本，我们通过调用 series.setData()（全局更新）或者series.update()（append更新）来改变图表
- **viewport**（窗口）：chart上我们能看到的那一段，比如chart有1000根bar的数据，而屏幕上显示的100根就构成了viewport，**注意viewport本身并不是一个独立存在的对象，而只是作为chart的一个参数存在，scrollPosition()、getVisibleLogicalRange()、setVisibleLogicalRange() 这些 API 操作的都是这个范围参数。**
```
  rawBarsRef (数据层):  [============================###]
                         bar 1                       bar 150 (SSE 最新推到这)

  chart (显示层):       [====================]
                         bar 1              bar 100 (最后一次 setData/update 到这)

  viewport (窗口):            [-------]
                              你正在看的这一段
```
## Lazy Load 的触发链路

<!-- 从用户拖动开始，到 fetch 发出去，经过了哪些步骤？守卫过滤了什么？debounce 的作用？updateFollowingFromScroll 怎么判断 follow/inspect？lazyLoadIfNeeded 怎么判断方向？ -->
- 从用户拖动开始，到 fetch 发出去，经过了哪些步骤：
	0. 首先要明确，是否Lazy load的检查是在每次图表更新的时候做
	1. 守卫先过滤状态，如果图表的更新，只是由于follow mode的时候不断向右更新和滑动或者用户正在拖着不放（有其他对应的Handler处理），那么直接跳过lazy load的检查； 除此之外，debounce确保是200ms才检查一次是否，如果一直检查有可能导致发很多的lazy load 数据的请求，导致混乱
	2. updateFollowingFromScroll
		- scrollPos >= 0? scrollPos是chart右边缘到 viewport 最后一根bar的距离，如果 < 0，那么 viewport 一定还没有接触到 chart 的右端；如果 >= 0，那么 viewport 已经接触到了右端
		- hasChartDataGapToLive 检查 chart上的最右边的bar是否落后于rawBarsRef里最新的bar
		- 如果以上2个条件都满足（viewport 已经接触到了右端 &&  chart上的最右边的bar落后于rawBarsRef里最新的bar）= viewport 已经是在follow的情况，切换为follow
	3. lazyLoadIfNeeded
		1. 判定lazyload的方向
			- 需要lazy load左端：logicalRange.from < 1 — viewport 的左边缘已经到了 chart 数据的第一根 bar && !lazyNoMoreRef.current
			- 需要lazy load右端： 
				- chartRightEdge 存在（chartRightEdge是整个chart的最右端）
				- !isFollowingRef.current（在inspect 模式）
				- hasRightGapToLive()（chart 落后于 rawBarsRef）
				- visibleTimeRange.to > chartRightEdge - 600（viewport 右边缘距离 chart 数据右边缘不到 600 秒）
		2. 保存viewport的snapshot（logicalRange和barSpacing），方便等会数据回来之后和当前的数据进行融合
			- logicalRange: 当前viewport的可见bar是从哪个到哪个(e.g. \[50,100])
			- barSpacing: 每根bar在屏幕上占据的单位像素

## Fetch 回来后发生了什么

<!-- dedup 怎么做的？merge 到哪些 ref？resample 是什么？最后怎么更新到 chart 上？ -->
- **dedup**: 
	``` javascript
	// 1. Dedup
	const existingTimes = new Set(bars.map(b => b.time))
	const newBars = result.bars.filter(b => !existingTimes.has(b.time))
	```
	- 把返回来的数据和fetch之前存的rawdatabuf里面的数据进行归并（因为有可能有重复）
- **Merge** 到三个 ref（1421-1434）(主要是为了之后backfill做图)
	- 从 newBars 提取 equity/position 快照 → merge 进 rawEquityRef 和 rawPositionRef
	- rawBarsRef.current = \[...newBars, ...bars].sort(...) — 新旧 bars 合并、按时间排序
	然后 **resample**：
	- pricePs.bars = resampleBars(rawBarsRef.current, priceTf) — 按 price panel 的 TF 聚合
	- equityPs.bars = resampleBars(rawBarsRef.current, equityTf) — 按 equity panel 的 TF 聚合
- **Price chart 更新**（1457-1493）
	- setData(bars) 全量重画
	- 更新 chartDataRightEdgeRef（chart 画到了哪）
	- viewport 恢复：
		- 左向：logicalRange 整体右移 addedPriceBarsLeft（因为左边插入了新 bar，序号全部偏移了）
		- 右向：保持原来的 logicalRange 不动
- **Equity chart 更新**（1497-1529）
	- buildOverlaySeriesForBars → carry-forward 构建 equity/position 线
	- setData 全量重画
	- viewport 恢复同 price
	```
	setData 后 chart 里有:  [新fetch的bars][旧inspect区域][...gap(deleted)...][live zone]
	viewport 恢复到:              [------你看这里------]   
	```
## 左向 vs 右向的关键差异

左向右向唯一的差别应该在于和正在streaming的部分的数据融合。但是我发现的bug并非如此，而是远远未到streaming的部分就呈现锯齿状，并且是equity呈现锯齿状 & price完全不Update -> price突然update一大段 & 上一部分的锯齿状 -> 下一段锯齿状开始。


## Equity 的 carry-forward 机制

  const { normalizedEquity, normalizedPosition } = buildOverlaySeriesForBars(
    equityPs.bars,           // resample 后的 bar 时间轴（骨架）
    getPanelTf('equity'),
    rawEquityRef.current,    // ← 这里
    rawPositionRef.current,  // ← 这里
    lastEquityValueRef.current,
    lastPositionValueRef.current
  )

  buildOverlaySeriesForBars 做的事情是：

  1. 拿 equityPs.bars 的时间轴作为骨架——每根 bar 都需要一个 equity 值
  2. 拿 rawEquityRef 里的稀疏数据点做 carry-forward 填充——有值的时间点用真实值，没值的时间点用上一个已知值往前填

  画出来就是：

  equityPs.bars 时间轴:    t1   t2   t3   t4   t5   t6   t7
  rawEquityRef 数据点:     100       105            110
  carry-forward 结果:      100  100  105  105  105  110  110

  所以 rawEquityRef / rawPositionRef 的作用是给 equity chart 提供实际的 equity/position 值，而 equityPs.bars（resample 后的
  bars）只提供时间骨架。


## 我对 Bug 根因的假设

<!-- 你觉得锯齿和卡顿的原因是什么？写下你的猜测，哪怕不确定。 -->

我觉得我们需要通过我人为的看console.log才行，因为playwright的测试好像无法准确的去测试我的行为



```
  [----------老 chart---------]                                   ← 旧的 chart 窗口 (BAR_CAP 大小)
  [------------旧区域---------][---新 fetch 区域---][...gap(已淘汰)...][buf]
                                                                        ← ref 状态
          [----旧 viewport----]                                       ← 用户原本看的位置
                  [----新 viewport----]                                ← 右拖后用户的位置
      [---------- 新 chart -----------]                              ← 重新计算的 chart 窗口 (BAR_CAP 大小)
```