---
created: 2026-04-09
tags:
  - 0🌲
  - kvdpu
  - proposal
categories:
  - "[[Evergreen]]"
projects:
  - "[[KVDPU]]"
status: proposal
sources:
  - "[[kvdpu_request_segment_session_architecture_schema]]"
---

- 我们在这篇笔记中探究的问题：我们什么时候可以放心的删除一个segment
- 删除判定的3维坐标：生命周期 vs 安全 vs 策略
---
## 三层各自回答什么问题

|            | owner_ref                                     | pin_count                            | access_count                      |
| ---------- | --------------------------------------------- | ------------------------------------ | --------------------------------- |
| 回答的问题      | owner_ref，数据是否还显式存在？（我们有没有对这个segment进行DEL操作？） | pin_count，有没有其他的request正在读这个segment？ | access_count，这个segment在历史上有多少次访问？ |
| 何时 +1      | 新建 owner                                      | OPEN_GET_REQUEST开始扫这个SEGMENT         | OPEN_GET_REQUEST开始扫这个SEGMENT      |
| 何时 -1(或不减) | 显式删除这个SEGMENT，即DEL_SEG                        | CLOSE_GET_REQUEST                    | 不减                                |
| 归零意味着什么    | 显式触发删除这个SEGMENT                               | 没有人正在使用这个SEGMENT                     | 冷数据                               |
| 断电后保留吗     | 保留，以便起来后知道是否是被触发了删除操作                         | 不保留，断电后GET相当于自动CLOSE                 | 保留，这是单调递增的数字，象征历史上被触达多少次，用于驱逐判定   |
|            |                                               |                                      |                                   |
- 问题：如果owner_ref归零，是否有可能还没有触发真正的删除动作？
	- 答：有可能，如果owner_ref归零，只是证明显式触发了删除动作，但是这个SEGMENT本身其实还是可以被检索到，只有当真正LFU动作触发的时候，这个SEGMENT的数据才会开始被换成下一条数据

---

## 为什么3者不能合并成一个字段

- 问：为什么这3个坐标是必须的？
	- 答：这3个坐标代表的是不同的指标，owner_ref代表我们有没有对这个segment进行DEL操作，pin_count代表有没有其他的request正在读这个segment，而只有这2个都为0的时候，我们才能确定一个SEGMENT被删除了而且没有人在引用他，那么这个时候我们才可以根据access_count排序决定是否evict。
- 例子：假设GET_REQUEST_X 正在扫描 segment S,session 当前停在 cur_seg_id=S, cur_record_idx=5(还没读完)。与此同时,后台 eviction 线程触发,它扫access_count,发现 S 的 access_count=1(刚被 X 打开,是全 vault 里最冷的SEGMENT),于是把 S 标记为驱逐目标。
	1. 如果没有pin_count，那么可能发生：eviction thread 看不到 X 正在读 S,直接把 S 扔进 SEG_FREE, 那这个 SEGMENT 可能被 PUT_REQ_Y 覆盖写。X 的下一条 GET_STEP 读到的是 Y 的数据 → 错误数据。
	2. 如果没有owner_ref，那么可能发生：PUT_REQ_A 正在往 tail segment T 上 append。eviction 线程发现 T 的 access_count=0(从没被 GET 过), 就要驱逐 T → PUT_REQ_A 的下一条 COMMIT_APPEND 写进一块被别人回收的物理区域 → 物理区域被 PUT_REQ_B 的数据覆盖 → 链断裂,数据永久丢失。
	3. 如果没有access_count，那么我们无法得知SEGMENT谁被触达的最少，从而无法进行LFU eviction。

---

## Free 决策的逻辑

可以 free ⟺ owner_ref == 0  ∧  pin_count == 0  ∧  被 eviction 策略选中（解释如上）

---

## Eviction 策略: tail-first + LFU 排序

(a) tail-only eviction (sliding tail)
- 每条 sealed chain 的 candidate 集合只有当前 tail 一个
- tail 被 evict 后,倒数第二个自动替补成新 tail,加入 candidate 集合
- 理由: 保持 head-prefix 的物理连贯性。未来 GET 一定从链头进入,越靠尾的 segment 越少被复用,越该先被驱逐。

(b) LFU 排序
- 在所有 candidate 之间,按 access_count 从低到高排序
- 最冷的先被驱逐

---

## 已知局限

**LFU without decay: stale hot segments**
- 一个月前被 benchmark hit 100 万次的 segment 会一直活着,挡住新的、有用的 segment。
- 真实 LFU 系统(TinyLFU、ARC)都有 decay 机制(周期性把 count 减半,或滑动窗口)。我们的 proposal 暂时没有,留作后续优化。

---

## Feature, not bug

我们这里不显式建立分岔，而是让分岔这个行为自动 fallback 到“去找对应SEGMENT” 这个行为，这样避免了建立分岔的复杂性（可能会有一个巨大的分岔set，然后我们需要去里面寻找目标分岔）

---

## Related

- `[[KVDPU]]` —— 项目中枢
- `[[KVDPU 基本假设 -- 用访问契约换掉完整索引]]` —— 本 proposal 的前置(request 契约让这一切成立)
- `[[request-owned segment chain]]` —— owner_ref 所依附的结构
- `[[HeadKeyIndex 稀疏首 key 索引]]` —— pin_count 和 access_count 在 GET 路径上的对接点
- `[[DEL_REQ tail-first 释放语义]]` —— owner_ref 的消费者
- `[[SEG_SEALED_CACHED 让弃养数据继续可见]]` —— owner=0 但 access_count 仍然活的中间状态
- `[[prefix caching 在 KVDPU 中的落点]]` —— 这一整套模型服务的使用场景
- `[[LFU vs LRU vs TinyLFU (future)]]` —— decay 机制的 open question

## Sources

- `[[kvdpu_request_segment_session_architecture_schema]]` §4.9 (原版 ref_cnt 定义), §8 (DEL 路径), §9 (prefix caching 落点), §3.3 (SEG_SEALED_CACHED)
哦