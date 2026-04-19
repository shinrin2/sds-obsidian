---
type: ai-draft
source: AI 一次性生成
generated_date: unknown  # TODO: 填入大致生成日期
generator: unknown       # TODO: 哪个模型/工具生成的
prompt_gist: unknown     # TODO: 当时让 AI 做什么的简述
project:
  - "[[KVDPU]]"
status: raw              # 只读原料,不是我写的
tags:
  - ai-drafts
  - kvdpu
---

> ⚠️ **这是 AI 一次性生成的草稿,不是我写的。** 只作参考原料。我的理解应体现在 root 里的 evergreen/project notes 中,那些 notes 会 `[[link]]` 回到本文件。详见 `[[笔记原则与 AI 协作准则]]` Part 2。

# KVDPU Request-Segment + GET-Session 架构 Schema（修订版）

> 本文档是在 `kvdpu_v1_architecture_schema_fixed.md` 的基础上重写的 request-scoped 版本。  
> 目标不是继续强化“全局 key -> LBA”的随机查找路径，而是让：
>
> 1. **PUT** 按 request 组织写入；
> 2. **GET** 在卡端显式看见“我正在从 request 开头顺序扫”；
> 3. **DEL_REQ** 能按 request 的 segment 链做 tail-first 释放；
> 4. **prefix caching** 通过 `HeadKeyIndex + GET_SESSION + ref_cnt` 支持，而不引入更重的 global object store / span 机制。

---

# 设计结论

这版设计相较于旧版 v1，做了 6 个核心变化：

1. **去掉 namespace 级单 `OpenSegmentCursorV1` 主路径**  
   旧版中，一个 `(ssd_id, nsid)` 只有一个全局 OPEN segment，所有 `PREPARE_PUT` 都往同一个 `current_open_seg_id` 里 append。  
   新版中，**每个 `PUT_REQ` 自己拥有一条 request-owned segment 链**：
   - 从 **head** 顺序读
   - 在 **tail** 继续 append
   - 从 **tail** 开始删 / 回收

2. **GET 改成 stateful `GET_REQUEST`**  
   旧版的 `LOOKUP_BATCH([digest])` 是 stateless random lookup。  
   新版里，卡维护一个 `GetSessionV2`：
   - 记住当前在扫描哪个 `segment`
   - 记住当前的 `record_idx`
   - 记住当前 merge window
   - 记住 `next_expected_key`

3. **只保留稀疏索引 `HeadKeyIndex`，不做全量 `key -> record` 索引**  
   `HeadKeyIndex` 只索引**每个 segment 的首 key**。  
   进入 segment 后，卡不再做 hash lookup，而是只靠 `record_idx` 顺序走。

4. **prefix caching 用“可缓存的 sealed segment + ref_cnt”支持**  
   新 request 的 PUT **仍然写自己的新 segment**，不会直接接到旧 request 的物理链上。  
   但旧 request 的 sealed segment 可以在 `DEL_REQ` 之后继续以 `SEG_SEALED_CACHED` 状态留在卡上，被后续 `GET_REQUEST` 当作 prefix source 使用。

5. **LBA 合并只在“逻辑相邻 + 物理相邻”时发生**  
   `target_key == next_expected_key` 只是逻辑连续；只有再满足：

   ```text
   next_record.lba_start == current_window.lba_end
   ```

   才允许在同一个 `GET_REQUEST` 里继续合并。

6. **不引入 span**  
   如果共享 prefix 在 segment 中途结束，当前 `GET_REQUEST` 的策略不是预先维护 span，而是：
   - 先把当前 segment 内已经连续命中的部分 flush 出去
   - 然后重新回到 `HeadKeyIndex` 做 reseek

也就是说：

> **segment 内顺扫是优化路径；`HeadKeyIndex` fallback 是 correctness 路径。**

---

# 1. 范围与假设

## 1.1 范围

本文档覆盖：

- namespace 几何注册
- request-owned PUT / append
- stateful `GET_REQUEST`
- `DEL_REQ` tail-first 释放
- cached segment 的保留与后续复用

本文档**不覆盖**：

- 全局对象级 de-dup store
- span / extent 级共享引用
- 后台 GC / 压缩迁移细节
- 多 SSD / 多 namespace 并发策略

## 1.2 物理几何保持不变

- `slot_size = 32KB`
- `segment_size = 8MB`
- `slots_per_segment = 8MB / 32KB = 256`

假设 LBA 大小为 `4KB`：

- `slot_lba_count = 32KB / 4KB = 8`
- `segment_lba_count = 8MB / 4KB = 2048`

## 1.3 对象粒度与组织粒度分离

- **对象粒度**：由 `kv_layout_id` 决定
  - 例如 vLLM-style full block（典型 64KB / per-layer）
  - 例如 LMCache-style full chunk（典型 1MB / per-layer）
- **组织粒度**：由 request 决定

也就是说：

- block/chunk 决定“一个 object 多大”
- request segment chain 决定“这些 object 怎么写、怎么读、怎么删”

## 1.4 key 的语义

为了让 prefix caching 正确，本文档中的 `key_digest` 默认是**上层已经 canonicalize 好的 prefix-aware key** 的摘要，例如：

```text
key = H(model_id, kv_layout_id, layer_id, token_range, parent_prefix, extra_hashes)
```

系统不要求卡知道这些字段的具体内容；卡只消费 128-bit / 256-bit digest。

## 1.5 GET 行为契约

这是本设计成立的关键前提：

> **恢复一个 request 的 KV 时，Host 一定从这个 request 的第一个 key 开始读。**

因此 `GET_REQUEST` 内部的 target key 只允许两类情况：

1. **逻辑连续**：`target_key == next_expected_key`
2. **fallback reseek**：`target_key` 是另一个 segment 的**首 key**，卡通过 `HeadKeyIndex` 重新定位

不允许 Host 在一个 `GET_REQUEST` 内随意跳到 segment 中间某个非首 key。

---

# 2. 高层架构

```mermaid
flowchart LR
  subgraph Host["Host / Runtime"]
    direction TB
    API["REGISTER_NAMESPACE / OPEN_PUT_REQ / PREPARE_APPEND / COMMIT_APPEND / OPEN_GET_REQUEST / GET_STEP / FLUSH_GET_REQUEST / CLOSE_GET_REQUEST / DEL_REQ"]
    OBJ["Objectizer\n按 kv_layout 切分 full block / full chunk"]
    IO["SPDK Workers\nNVMe READ / WRITE"]
    API --> OBJ
    API --> IO
  end

  subgraph Card["Accelerator Card"]
    direction TB
    NS["Namespace Table"]
    REQ["Req Table\nreq_id -> ReqCtxV2"]
    SEG["Segment Directory\nowner_req_id / prev / next / ref_cnt / first_key"]
    REC["Per-Segment Record Array\nSegRecordV2[]"]
    HEAD["HeadKeyIndex\nfirst_key_digest -> candidate segments"]
    TXN["PendingAppendTxnV2"]
    GETS["GetSessionTable\nget_req_id -> GetSessionV2"]
  end

  subgraph SSD["SSD"]
    direction TB
    DEV["Managed LBA Region\n8MB segments / 32KB slots"]
  end

  API -.ctrl cmds.-> Card
  Card -.ValueDesc windows.-> IO
  IO -->|payload I/O| SSD
```

---

# 3. 核心思路

## 3.1 PUT 路径：request-owned segment chain

每个 `PUT_REQ(req_id)` 拥有一条自己的 segment 链：

```mermaid
flowchart LR
  H["ReqCtx(req_id)"] --> S1["seg A\nhead"]
  S1 <--> S2["seg B"]
  S2 <--> S3["seg C\ntail"]
```

- 只有 `tail` segment 可写
- 当前 tail 放不下时：seal + append new segment
- segment 内部只维护 append-only record array

## 3.2 GET 路径：session cursor + HeadKeyIndex

`GET_REQUEST` 第一次用 `start_key` 在 `HeadKeyIndex` 找一个候选 segment；进入这个 segment 后：

- 用 `record_idx` 顺序走
- 如果 `target_key == next_expected_key` 且物理连续，则继续 merge
- 如果不连续，则 flush 当前 window，并回 `HeadKeyIndex` 重定位

## 3.3 prefix caching：cached sealed segment

为了支持 prefix reuse：

- `DEL_REQ` **不会默认把 sealed segment 立刻物理清零**
- 它先 tail-first 地释放 owner reference
- `ref_cnt` 归零后，segment 进入 `SEG_SEALED_CACHED`
- 仍可通过 `HeadKeyIndex` 被未来 `GET_REQUEST` 使用
- 只有后续空间压力触发 reclaim 时，才从 `HeadKeyIndex` 删除并变 `SEG_FREE`

---

# 4. 数据结构

## 4.1 Namespace Table（基本沿用旧版）

```c
typedef struct {
    uint16_t ssd_id;
    uint16_t reserved0;

    uint32_t nsid;
    uint32_t lba_size_bytes;

    uint64_t total_lbas;
    uint64_t data_region_base_lba;
    uint64_t data_region_lba_count;

    uint32_t segment_size_bytes;   // 固定 8MB
    uint32_t slot_size_bytes;      // 固定 32KB

    uint32_t segment_lba_count;    // 2048 (for 4KB LBA)
    uint16_t slots_per_segment;    // 256
    uint16_t slot_lba_count;       // 8

    uint32_t max_segments;
    uint32_t flags;
} NamespaceDesc;
```

## 4.2 Host-facing descriptor（沿用旧版）

```c
typedef struct {
    uint16_t ssd_id;
    uint16_t reserved0;

    uint32_t nsid;

    uint64_t lba_start;
    uint32_t lba_count;
    uint32_t logical_len;

    uint32_t physical_len;
    uint32_t slot_count;

    uint32_t version;
    uint32_t flags;            // bit0=valid, bit1=prepared, bit2=merged_window, ...
} ValueDescV1;
```

## 4.3 PlacementRef（卡内 placement metadata）

```c
typedef struct {
    uint16_t ssd_id;
    uint16_t reserved0;

    uint32_t nsid;
    uint32_t seg_id;

    uint16_t start_slot;
    uint16_t slot_count;
    uint32_t flags;
} PlacementRefV1;
```

## 4.4 Segment 状态

```c
typedef enum {
    SEG_FREE          = 0,
    SEG_OPEN          = 1,
    SEG_SEALED_ACTIVE = 2,   // 仍属于活跃 req 的链
    SEG_SEALED_CACHED = 3,   // owner 已释放，但可被 HeadKeyIndex 复用
    SEG_RECLAIMING    = 4
} SegmentStateV2;
```

## 4.5 Request 状态

```c
typedef enum {
    REQ_OPEN    = 0,
    REQ_CLOSING = 1,
    REQ_CLOSED  = 2
} ReqStateV2;
```

## 4.6 Append 事务状态

```c
typedef enum {
    TXN_PREPARED  = 0,
    TXN_COMMITTED = 1,
    TXN_ABORTED   = 2
} TxnState;
```

## 4.7 GET session 状态

```c
typedef enum {
    GET_IDLE          = 0,
    GET_ACTIVE        = 1,
    GET_MERGING       = 2,
    GET_FLUSH_PENDING = 3,
    GET_MISS          = 4,
    GET_DONE          = 5
} GetSessionStateV2;
```

## 4.8 Request Context

```c
typedef struct {
    uint64_t req_id;

    uint16_t ssd_id;
    uint16_t reserved0;
    uint32_t nsid;

    uint32_t kv_layout_id;
    uint32_t state;               // ReqStateV2

    uint32_t head_seg_id;
    uint32_t tail_seg_id;

    uint64_t total_objects;
    uint64_t total_logical_bytes;
    uint64_t total_physical_bytes;

    uint8_t  start_key_digest[16];
    uint32_t flags;
} ReqCtxV2;
```

### 作用

- 定位这条 request 的 head / tail segment
- 保存起始 key（第一个 committed object 的 key）
- 支持 `DEL_REQ` 从 tail 往前释放

## 4.9 Segment Directory Entry

```c
typedef struct {
    uint16_t ssd_id;
    uint16_t reserved0;
    uint32_t nsid;

    uint32_t seg_id;
    uint32_t state;               // SegmentStateV2

    uint64_t owner_req_id;        // 创建该 segment 的 req
    uint32_t prev_seg_id;
    uint32_t next_seg_id;

    uint64_t base_lba;
    uint16_t total_slots;         // 256
    uint16_t next_free_slot;

    uint16_t live_slots;
    uint16_t record_count;

    uint32_t allocated_bytes;
    uint32_t live_bytes;

    uint32_t ref_cnt;             // owner_ref + active GET pin refs
    uint32_t generation;

    uint8_t  first_key_digest[16];
    uint8_t  last_key_digest[16];

    uint64_t valid_bitmap[4];     // 256 bits
    uint64_t allocated_bitmap[4]; // 256 bits

    uint32_t flags;               // bit0=head_indexed, bit1=evictable, ...
    uint32_t reserved1;
} SegmentEntryV2;
```

### `ref_cnt` 定义

`ref_cnt` 的含义必须明确：

- `+1`：segment 仍属于其原始 `PUT_REQ` 的逻辑链（owner ref）
- `+1`：有活跃 `GET_REQUEST` 正在扫描 / pin 住这个 segment

因此：

- 活跃 request 的 segment，通常 `ref_cnt >= 1`
- `DEL_REQ` 会先 `owner_ref--`
- `GET_REQUEST` 打开 / 关闭时会对应地 `pin++ / pin--`

当 `ref_cnt == 0` 时：

- 如果策略是保留 prefix cache：进入 `SEG_SEALED_CACHED`
- 如果策略是立即释放：进入 `SEG_FREE`

## 4.10 Segment 内部记录数组

```c
typedef struct {
    uint8_t  key_digest[16];
    uint32_t version;

    uint16_t start_slot;
    uint16_t slot_count;

    uint32_t logical_len;
    uint32_t physical_len;

    uint64_t lba_start;
    uint32_t lba_count;
    uint32_t flags;               // committed / hole / tombstone / ...
} SegRecordV2;
```

```c
typedef struct {
    uint16_t ssd_id;
    uint16_t reserved0;
    uint32_t nsid;

    uint32_t seg_id;
    uint16_t record_count;
    uint16_t reserved1;

    SegRecordV2 records[256];
} SegmentRecordArrayV2;
```

### 设计说明

- **segment 内部不做 hash table**
- **segment 内部不做对象级链表**
- 进入 segment 以后只靠 `record_idx++` 顺序走

这就是“**HeadKeyIndex 只负责找到 segment 头；segment 内靠 session cursor 顺扫**”。

## 4.11 HeadKeyIndex（稀疏首 key 索引）

```c
typedef struct {
    uint8_t  first_key_digest[16];
    uint32_t seg_id;
    uint32_t generation;
    uint32_t flags;               // active/cached candidate
    uint32_t reserved0;
} HeadKeyIndexEntryV2;
```

### 设计说明

- 一个 `first_key_digest` 可能对应多个候选 segment
- 这些候选 segment 按 MRU / policy 排序
- `GET_REQUEST` 只通过它定位**segment 的起点**
- 不支持用它直接跳到 segment 中间的 record

### 为什么只索引首 key 就够

因为 `GET_REQUEST` 的契约是：

- 第一个 target 一定是 request 的起始 key
- 后续 target 要么是 `next_expected_key`
- 要么是在 mismatch 之后，另一个 segment 的**首 key**

因此没必要维护全量 `key -> every record` 重索引。

## 4.12 Pending Append Txn Table

```c
typedef struct {
    uint64_t txn_id;
    uint32_t state;               // TxnState
    uint32_t flags;

    uint64_t req_id;
    uint8_t  key_digest[16];

    uint32_t logical_len;
    uint32_t physical_len;
    uint32_t checksum32;
    uint32_t reserved0;

    uint32_t seg_id;
    uint16_t record_idx;
    uint16_t reserved1;

    ValueDescV1    new_value;
    PlacementRefV1 new_place;

    uint64_t ts_prepare;
} PendingAppendTxnV2;
```

## 4.13 GET Session Table

```c
typedef struct {
    uint64_t get_req_id;
    uint32_t state;               // GetSessionStateV2
    uint32_t flags;

    uint16_t ssd_id;
    uint16_t reserved0;
    uint32_t nsid;

    uint32_t cur_seg_id;
    uint16_t cur_record_idx;
    uint16_t window_open;

    uint8_t  prev_key_digest[16];
    uint8_t  cur_key_digest[16];
    uint8_t  next_expected_key[16];

    uint64_t window_lba_start;
    uint32_t window_lba_count;
    uint32_t window_logical_len;

    uint32_t pinned_seg_id;
    uint32_t generation;
} GetSessionV2;
```

### `GetSessionV2` 的关键语义

- `cur_seg_id + cur_record_idx`：当前扫描位置
- `next_expected_key`：下一次 Host 合法请求的 key
- `window_*`：当前 merge window
- `window_open=1` 表示 Host 还没有收到这段 window，需要后续 `GET_STEP` 或 `FLUSH_GET_REQUEST` 才吐出去

---

# 5. 不变量与正确性规则

## 5.1 PUT 侧不变量

1. 每个 `PUT_REQ` 只有一个 `tail_seg_id`
2. 一个 object 必须完整落在一个 segment 内的连续 slot
3. `PREPARE_APPEND` 成功后：
   - `allocated_bitmap` 先置位
   - `valid_bitmap` 要等 `COMMIT_APPEND` 才置位
4. `ABORT_APPEND` 不回填 hole

## 5.2 GET 侧不变量

1. `HeadKeyIndex` 只索引每个 segment 的 `first_key_digest`
2. 进入 segment 后只允许按 `record_idx` 顺扫
3. 只有当：

   ```text
   target_key == next_expected_key
   ```

   才允许走顺扫路径
4. 只有当：

   ```text
   target_key == next_expected_key
   &&
   next_record.lba_start == window_lba_start + window_lba_count
   ```

   才允许继续合并
5. 一旦 mismatch：
   - 先 flush 当前 window
   - 再回 `HeadKeyIndex` 做 reseek

## 5.3 DEL 侧不变量

1. `DEL_REQ` 必须从 `tail_seg_id` 开始向前走
2. 每走过一个 segment，先释放 owner ref
3. `ref_cnt == 0` 后不能直接假设物理清除：
   - 若保留 prefix cache：`SEG_SEALED_CACHED`
   - 若立即回收：`SEG_FREE`
4. `SEG_FREE` 前必须从 `HeadKeyIndex` 删除对应 entry

---

# 6. PUT 路径

## 6.1 PUT 路径概念步骤

1. Host 发 `OPEN_PUT_REQ(req_id, kv_layout_id)`
2. Host 发 `PREPARE_APPEND(req_id, key_digest, logical_len, physical_len)`
3. 卡在 tail segment 末尾分配 slot；不够则 seal + append 新 segment
4. 卡返回 `txn_id + ValueDescV1`
5. Host 用 `ValueDescV1` 直接写 SSD
6. Host 发 `COMMIT_APPEND(txn_id)`
7. 卡：
   - 置 `valid_bitmap`
   - 追加 `SegRecordV2`
   - 更新 `ReqCtxV2`
   - 如是该 segment 的首 record，则写 `first_key_digest`
   - 如果 segment 后续 seal，则把它插入 `HeadKeyIndex`

## 6.2 PUT FSM

```mermaid
stateDiagram-v2
    [*] --> NEW_REQ

    NEW_REQ --> REQ_OPEN: OPEN_PUT_REQ
    REQ_OPEN --> ALLOCATE_TAIL: PREPARE_APPEND

    ALLOCATE_TAIL --> APPEND_IN_CUR_SEG: tail 有空间
    ALLOCATE_TAIL --> SEAL_AND_ALLOC_NEW: tail 空间不足

    SEAL_AND_ALLOC_NEW --> APPEND_IN_CUR_SEG: append 新 segment 后重试

    APPEND_IN_CUR_SEG --> PREPARED: 写 PendingAppendTxn / 返回 ValueDesc
    PREPARED --> HOST_IO: Host NVMe WRITE
    HOST_IO --> COMMITTED: COMMIT_APPEND
    HOST_IO --> ABORTED: ABORT_APPEND / Host I/O fail

    COMMITTED --> REQ_OPEN: 还有后续 object
    ABORTED --> REQ_OPEN: hole 保留，继续后续 append

    REQ_OPEN --> [*]: CLOSE / IDLE
```

## 6.3 PUT 关键说明

### 为什么不再有 namespace 级单 cursor

因为这会把不同 request 混写到同一个 OPEN segment 中，导致：

- request 边界丢失
- GET 无法顺着 request 的物理链走
- DEL 无法按 req tail-first 简化

新版中 cursor 的含义变成：

> **`tail_seg_id + next_free_slot` 属于某个 req，而不是整个 namespace。**

---

# 7. GET 路径

## 7.1 GET 路径概念步骤

### 打开 session

1. Host 发 `OPEN_GET_REQUEST(start_key)`
2. 卡用 `HeadKeyIndex(start_key)` 找到一个候选 segment
3. pin 这个 segment：`ref_cnt++`
4. 用 `record_idx=0` 建立 session
5. 把第一个 record 作为当前 merge window

### 继续 GET_STEP

当 Host 发 `GET_STEP(target_key)` 时，卡只做三件事：

1. 如果 `target_key == next_expected_key`，尝试在当前 segment 内顺扫
2. 如果逻辑连续且物理连续，扩展 window，不立即返回给 Host
3. 如果 mismatch 或物理不连续：
   - flush 当前 window
   - 用 `HeadKeyIndex(target_key)` reseek
   - 从新的 segment 头开始新的 window

### 结束

- `FLUSH_GET_REQUEST(get_req_id)`：把最后尚未吐出的 window 返回给 Host
- `CLOSE_GET_REQUEST(get_req_id)`：`pin_ref--`，销毁 session

## 7.2 GET FSM

```mermaid
stateDiagram-v2
    [*] --> IDLE

    IDLE --> SEEK_HEAD: OPEN_GET_REQUEST(start_key)
    SEEK_HEAD --> ACTIVE: HeadKeyIndex 命中 candidate segment
    SEEK_HEAD --> MISS: HeadKeyIndex miss

    ACTIVE --> MERGING: 建立第一个 merge window

    MERGING --> MERGING: target == next_expected && physical_adjacent
    MERGING --> FLUSH_AND_RESEEK: target != next_expected
    MERGING --> FLUSH_AND_RESEEK: target == next_expected && !physical_adjacent

    FLUSH_AND_RESEEK --> SEEK_HEAD: flush 当前 window 后回 HeadKeyIndex reseek
    SEEK_HEAD --> ACTIVE: reseek 成功
    SEEK_HEAD --> MISS: reseek miss

    MERGING --> DONE: FLUSH_GET_REQUEST / END
    MISS --> DONE
    DONE --> [*]
```

## 7.3 为什么 mismatch 后回 global 是对的

因为本设计明确不做 span。  
因此一旦 segment 内顺扫发现：

```text
next_key != target_key
```

就意味着：

- 当前 segment 中能连续命中的部分已经结束
- correctness 不能再依赖当前 segment
- 必须回到 `HeadKeyIndex` 做新的精确起点定位

也就是说：

> **segment 内顺扫是 best-effort；HeadKeyIndex fallback 是 correctness guarantee。**

---

# 8. DEL 路径

## 8.1 DEL 的语义

`DEL_REQ(req_id)` 的动作不是“把 request 所有 segment 立刻擦掉”，而是：

1. 从 tail 开始释放 owner reference
2. 若 segment 仍被 `GET_REQUEST` pin 住，则不能 free
3. 若 `ref_cnt == 0`：
   - 若缓存策略开启：转 `SEG_SEALED_CACHED`
   - 若缓存策略关闭：从 `HeadKeyIndex` 删除并转 `SEG_FREE`

### 为什么要这样

因为 prefix caching 的需求说明：

- 旧 request 结束后，其 prefix 仍可能被未来 request 读取
- 所以 `DEL_REQ` 不能简单“整链物理删除”
- 必须把“owner 生命周期结束”和“物理数据是否还能被复用”分开

## 8.2 DEL FSM

```mermaid
stateDiagram-v2
    [*] --> READY

    READY --> TAIL_RELEASE: DEL_REQ(req_id)

    TAIL_RELEASE --> DROP_OWNER_REF: 进入当前 tail segment
    DROP_OWNER_REF --> CHECK_REF: owner ref--

    CHECK_REF --> KEEP_CACHED: ref_cnt == 0 且 keep_cached = 1
    CHECK_REF --> FREE_SEG: ref_cnt == 0 且 keep_cached = 0
    CHECK_REF --> MOVE_PREV: ref_cnt > 0

    KEEP_CACHED --> MOVE_PREV: state = SEG_SEALED_CACHED
    FREE_SEG --> MOVE_PREV: remove HeadKeyIndex + state = SEG_FREE

    MOVE_PREV --> TAIL_RELEASE: 还有 prev_seg_id
    MOVE_PREV --> DONE: 没有 prev_seg_id

    DONE --> [*]
```

---

# 9. Prefix caching 在这版中的真实落点

这版没有引入 global object store，也没有引入 span。  
prefix caching 的落点只有两个：

## 9.1 `HeadKeyIndex`

它让卡能够回答：

> “如果你从某个 request 的起始 key 开始恢复，我这里有哪些 cached segment 可以作为候选起点？”

## 9.2 `GET_SESSION`

它让卡能够回答：

> “既然你已经从某个 cached segment 起头了，那我能不能继续顺着这个 segment / 这个链多吃一点连续前缀？”

这意味着 prefix caching 的实际效果是：

- 命中一个 cached segment 头
- 在 segment 内尽量顺扫
- 失配就 flush + reseek
- 不试图提前建模“segment 中哪一半会被未来复用”

这正是“**不要 span，按你原来办法处理 mismatch**”的版本。

---

# 10. 关键实现准则（必须同时成立）

1. **HeadKeyIndex 只索引首 key**  
   不做全量 `key -> record` 索引。

2. **GET_SESSION 必须保存 `record_idx`**  
   进入 segment 后只顺序推进，不再反复查 hash。

3. **LBA 合并必须同时满足逻辑和物理相邻**  
   不能只看 `next_expected_key`。

4. **mismatch 后必须先 flush，再 reseek**  
   不能一边保留旧 window，一边跨到新 segment。

5. **ref_cnt 是 prefix caching 与 DEL_REQ 共存的关键**  
   没有它就无法既保留 cached prefix，又支持 request 级释放。

6. **cached segment 的 reclaim 必须先删 HeadKeyIndex entry**  
   否则会留下 stale head pointer。

---

# 11. 最精炼的一句话

> **这版架构把写路径组织成 request-owned segment chain，把读路径组织成 stateful GET session，把 prefix caching 组织成“cached sealed segment + HeadKeyIndex + ref_cnt”的组合；segment 内不做全量 key 索引，只做顺序 record scan，失配时回到 HeadKeyIndex 重新定位。**
