---
created: 2026-04-09
tags:
  - 0🌲
  - kvdpu
  - sizing
categories:
  - "[[Evergreen]]"
projects:
  - "[[KVDPU]]"
status: draft
sources:
  - "[[kvdpu_request_segment_session_architecture_schema]]"
  - "[[KVDPU_API实例_request_deque]]"
related:
  - "[[KVDPU 里 segment 的三层计数模型]]"
  - "[[KVDPU 基本假设 -- 用REQUEST换掉完整索引]]"
---

# 目的

回答一个具体问题：**KVDPU 卡管理 1 PB 裸盘（32 × 32 TB NVMe）时，卡上需要多少 SRAM？**

> 所有结构定义都来自 `[[kvdpu_request_segment_session_architecture_schema]]` §4。  
> 所有几何参数都来自 `[[KVDPU_API实例_request_deque]]` "启动" 一节。

---

# 0. 目标规模

| 参数 | 值 |
|---|---|
| 盘数 | 32 |
| 单盘容量 | 32 TB |
| 裸容量 | **1 PB = 2⁵⁰ B** |
| segment 尺寸 | **1 GB = 2³⁰ B** |
| **总 segment 数** | **N_seg = 2²⁰ ≈ 1 M**（1 048 576） |


---

# 1. 固定1 PB 

| 参数 | 值 |
|---|---|
| `lba_size` | 4 KB |
| `slot_size` | **1 MB**（对齐 LMCache full chunk） |
| `segment_size` | **1 GB** |
| `slots_per_segment` | **1024** |
| `segment_lba_count` | 262 144 |

---

# 2. 单条记录的字节代价

下面所有数字按 schema 里的 C struct 直接相加，不算编译器 padding（padding 估算 +5%）。

## 2.1 SegmentEntryV2（§4.9，每个 segment 一份）

按 1 GB segment / 1024 slot 的几何重算 bitmap 尺寸：

| 字段 | bytes |
|---|---|
| ssd_id + reserved0 + nsid | 8 |
| seg_id + state | 8 |
| owner_req_id + prev_seg_id + next_seg_id | 16 |
| base_lba + total_slots + next_free_slot | 12 |
| live_slots + record_count | 4 |
| allocated_bytes + live_bytes | 8 |
| **owner_ref + pin_count + access_count**（三层计数模型） | 12 |
| generation | 4 |
| first_key_digest + last_key_digest | 32 |
| **valid_bitmap (1024 bit) + allocated_bitmap (1024 bit)** | 256 |
| flags + reserved1 | 8 |
| **小计** | **368 B**，对齐取 **384 B / segment** |

> 比 8 MB segment 版本（180 B）大约 ×2，主要来自 bitmap 从 64 B → 256 B；但 segment 数从 134 M → 1 M，缩了 128×，净结果 segment dir 总量缩 ~64×。

## 2.2 SegmentRecordArrayV2（§4.10，每个 segment 一份，最多 1024 条）

每条 SegRecordV2 字段不变（与 segment 大小无关）：

| 字段 | bytes |
|---|---|
| key_digest | 16 |
| version | 4 |
| start_slot + slot_count | 4 |
| logical_len + physical_len | 8 |
| lba_start + lba_count + flags | 16 |
| **小计** | **48 B / record** |

整段 array：`16 (header) + 1024 × 48 = 49 168 B ≈ 48 KB / segment`

## 2.3 HeadKeyIndexEntryV2（§4.11，每个 sealed segment 一份）

`16 + 4 + 4 + 4 + 4 = 32 B / entry`

如果用开放寻址 hash 表，按 0.7 装填率算 → **~46 B / segment** 摊销。

## 2.4 ReqCtxV2（§4.8，每个活跃 PUT 请求一份）

字段加和约 **76 B**，按 padding 取 **80 B / req**。

## 2.5 PendingAppendTxnV2（§4.12，每条 in-flight append 一份）

| 块 | bytes |
|---|---|
| 头部 (txn_id + state + flags) | 16 |
| req_id + key_digest | 24 |
| logical/physical/checksum/reserved | 16 |
| seg_id + record_idx + reserved | 8 |
| ValueDescV1 | 40 |
| PlacementRefV1 | 20 |
| ts_prepare | 8 |
| **小计** | **132 B / txn** |

## 2.6 GetSessionV2（§4.13，每个活跃 GET 请求一份）

| 字段 | bytes |
|---|---|
| get_req_id + state + flags | 16 |
| ssd_id + nsid 等 | 8 |
| cur_seg_id + cur_record_idx + window_open | 8 |
| prev/cur/next_expected key digest × 3 | 48 |
| window_lba_* + logical_len | 16 |
| pinned_seg_id + generation | 8 |
| **小计** | **104 B / session** |

---

# 3. 容量轴：1 PB 全量元数据

直接代入 N_seg = 1 M（1 048 576）：

| 表 | 单位 cost | 全量 | 性质 |
|---|---|---|---|
| Segment Directory (`SegmentEntryV2`) | 384 B / seg | **384 MB** | 任何 GET/PUT/DEL/eviction 都要查 |
| HeadKeyIndex (`HeadKeyIndexEntryV2`) | 46 B / seg (hash 摊销) | **48 MB** | GET 第一跳必查 |
| Record Array (`SegmentRecordArrayV2`) | 48 KB / seg | **48 GB** | 只在正在扫这个 segment 时用 |
| **合计** | | **~48.4 GB** | |

---

# 4. 并发

| 资源 | 上限假设 | 单个 cost | 总 |
|---|---|---|---|
| 活跃 PUT_REQ (`ReqCtxV2`) | 1024 | 80 B | 80 KB |
| 活跃 GET_REQUEST (`GetSessionV2`) | 1024 | 104 B | 104 KB |
| In-flight `PendingAppendTxnV2` | 4096 | 132 B | 528 KB |
| Namespace Table (`NamespaceDesc`) | 16 | 64 B | 1 KB |
| **小计（核心 hot table）** | | | **~720 KB** |


---

# 5. 1 PB 的三层内存分配方案

48 GB 总元数据的量级下，三层方案变成 **SSD (持久化) → DDR (容量层) → SRAM (延迟层)**，但每层装什么发生了变化。

## Tier 2 — SSD（持久化层）

- 全量元数据持久化镜像（断电恢复）：~48 GB
- 全量 KV 数据本体：~1 PB

## Tier 1 — 卡外 DRAM（DDR4/DDR5，容量层）

| 结构                   | 大小                            |
| -------------------- | ----------------------------- |
| Segment Directory 全量 | 384 MB                        |
| HeadKeyIndex 全量      | 48 MB                         |
| Record Array 全量      | 48 GB                         |
| **DDR 小计**           | **~48.4 GB**，推荐 **64 GB DDR** |


## Tier 0 — 卡上 SRAM

### 方案 ：

只在 SRAM 里放并发表和必要的 cache，全量key元数据走 DDR：

| 结构                                                               | 算式                               | 大小           |
| ---------------------------------------------------------------- | -------------------------------- | ------------ |
| 并发热表（§4）                                                         | 见下方分项                            | **~713 KB**  |
| &nbsp;&nbsp;&nbsp;ReqCtxV2                                       | 1024 × 80 B                      | 80 KB        |
| &nbsp;&nbsp;&nbsp;GetSessionV2                                   | 1024 × 104 B                     | 104 KB       |
| &nbsp;&nbsp;&nbsp;PendingAppendTxnV2                             | 4096 × 132 B                     | 528 KB       |
| &nbsp;&nbsp;&nbsp;NamespaceDesc                                  | 16 × 64 B                        | 1 KB         |
| **Segment Directory Cache** (1 K 热 entry × 384 B)（可调整）           | 32 768 × 384 B = 12 582 912 B    | **~12 MB**   |
| **HeadKeyIndex Way Cache** (1 K 热 HeadKeyIndexentry × 46 B)（可调整） | 32 768 × 46 B = 1 507 328 B      | **~1.44 MB** |
| **Hot Record Array Cache** (2 K pinned segment × 48 KB)（可调整）     | 2 048 × 49 168 B = 100 695 064 B | **~96 MB**   |
| **Tier 0 合计**                                                    |                                  | **~110 MB**  |


| 数字                            | 含义                                        | 推导                                                                                                                                                                                                           |
| ----------------------------- | ----------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| **1024 ReqCtxV2**             | 同时存活的 PUT_REQ 上限                          | vLLM/LMCache runtime 典型单卡并发 prefill 在几百量级，1024 给 ~2× 余量。如果是多 host 共享一张卡才可能更高。                                                                                                                                |
| **1024 GetSessionV2**         | 同时存活的 GET_REQUEST 上限                      | 同上。每个正在恢复 KVCache 的 request 对应一个 session。decode 阶段 batch size 典型 32–256，加上流水并发留余量到 1024。                                                                                                                     |
| **4096 PendingAppendTxnV2**   | in-flight append 上限                       | 每个活跃 PUT_REQ 最多 ~4 条 `PREPARE_APPEND` 没 `COMMIT`（host 流水深度）。1024 PUT × 4 = 4096。本质是"单卡 NVMe write queue depth × request 并发"。                                                                                 |
| **32 K 热 Seg Dir entry**      | Segment Dir cache 能装多少 segment 的 metadata | 目标：覆盖所有**可能被下一批 GET/PUT/eviction 短期内摸到**的 segment。推导：1024 并发 req × 平均 chain 长度 ~16 seg = 16 K 活跃 seg，再 × 2 覆盖 prefix cache 的 `SEG_SEALED_CACHED` 候选 ≈ 32 K。这个 32 K 是 1 M 全量的 3%，按 working set 局部性命中率应 > 95%。 |
| **32 K HeadKeyIndex 热 entry** | first_key → seg_id cache 能装多少             | 同样用 32 K 对齐上面的 Seg Dir cache；一个 segment 一个 HeadKey，覆盖范围基本对齐。                                                                                                                                                 |
| **2 K pinned segment**        | Hot Record Array cache 装多少段               | 只需覆盖**当前正在顺扫的** segment，不是整个活跃 chain。推导：1024 并发 GET × (当前正扫的 1 段 + 预取的下 1 段) = 2 K。PUT 侧每个 req 只有 1 个 tail segment 需要 hot，最多 1024 段，但 PUT 往往和 GET 不同时热，所以不叠加。                                                |
