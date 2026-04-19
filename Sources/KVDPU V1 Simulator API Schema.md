---
type:
source:
generated_date: 2026-04-16
generator:
prompt_gist: " KVDPU V1 simulator 的精简 API schema"
created: 2026-04-16
tags:
  - kvdpu
projects:
  - "[[KVDPU]]"
status: raw
sources:
  - "[[kvdpu_request_segment_session_architecture_schema]]"
  - "[[KVDPU_API实例_request_deque]]"
  - "[[LMCache 存储侧阅读笔记 -- 关键数据结构与 PUT GET 流向]]"
  - "[[vLLM 存储侧接口阅读笔记 -- PUT GET Prefix]]"
  - "[[KVDPU 基本假设 -- 用REQUEST换掉完整索引]]"
---
# KVDPU V1 Simulator — 精简 API Schema

> 本文档是 [[kvdpu_request_segment_session_architecture_schema]] 的 V1 精简版。
> 只保留 PUT / GET / lookup 核心路径，砍掉 DEL、GC、prefix caching 驱逐、事务回滚、merge window 等。
> 目标是作为 simulator 的实现规格，可以用在 KVDPU 基础上在 SSD 跑通 PUT/GET 全流程。

---

# 1. 范围与假设

## 1.1 V1 范围

本文档覆盖：
- 单 namespace 初始化
- request-owned PUT / append
- HeadKeyIndex 稀疏索引
- session-based GET（cursor 顺序扫）
- `batched_contains`（prefix caching lookup）

本文档**不覆盖**：
- DEL_REQ / 空间回收 / GC
- SEG_SEALED_CACHED / 驱逐策略
- ABORT_APPEND / 事务回滚
- merge window / LBA coalescing
- checkpoint / stride 加速
- 多 namespace / 多 SSD
- bitmap tracking

## 1.2 物理几何

```
segment_size     = 1GB
slot_size        = 1MB
slots_per_segment = 1024
```

V1 复用现有的 pwrite/pread 基础设施。开发时用普通文件（如 `/tmp/kvdpu_test.dat`）模拟 SSD，部署时换成裸分区（如 `/dev/nvme1n1p2`），代码不变。segment 的物理位置 = `seg_id × segment_size` 的字节偏移。

## 1.3 对象粒度

对齐 LMCache 的 chunk 粒度：
- 1 chunk = 256 tokens / per-layer
- LMCache 的 `CacheEngineKey.chunk_hash`（rolling prefix hash）即为本系统中的 `key_digest`

## 1.4 核心假设

> **访问模式是 request-ordered 的。**
> 写：同一个 request 的 chunk 按顺序 append。
> 读： 同一个lookup 中的chunk 按顺序扫request（从某个segment的首key开始）
> 读（prefix caching）：从某个 segment 的首 key 开始顺序扫描。
> 读（PD 分离）：从 request 的 head segment 开始顺序读取全部数据。

---

# 2. 数据结构

## 2.1 Segment state

```c
typedef enum {
    SEG_FREE   = 0,
    SEG_OPEN   = 1,   // 正在被某个 request 写入
    SEG_SEALED = 2,   // 写满，不可再写
} SegmentStateV1;
```

相比 full schema 去掉了 `SEG_SEALED_CACHED` 和 `SEG_RECLAIMING`。

## 2.2 Segment Directory Entry

```c
typedef struct {
    uint32_t seg_id;
    uint32_t state;            // SegmentStateV1

    uint64_t owner_req_id;     // 创建该 segment 的 request
    uint32_t prev_seg_id;      // 链表前驱（INVALID 表示 head）
    uint32_t next_seg_id;      // 链表后继（INVALID 表示 tail）

    uint16_t record_count;     // 已写入的 record 数（原子更新，并发安全的关键）
    uint16_t max_records;      // segment 能容纳的最大 record 数

    uint8_t  first_key_digest[16];  // 首条 record 的 chunk_hash

    // V1 去掉 ref_cnt（不做 DEL，segment 不会被释放，不需要 pin 保护）。
    // V1 去掉 generation（不做 DEL，seg_id 不会被复用）。
    // 未来做 DEL 时两者都需要加回来。
} SegmentEntryV1;
```

**例子**：segment_size=1GB, chunk_size=1MB, max_records=1024。Request A 写了 100 个 chunk 后 close（不 seal），Request B 写了 1200 个 chunk（跨 2 个 segment）：

```
SegmentDirectory:
  seg0: { seg_id=0, state=SEG_OPEN,        ← A 关闭了但没 seal，仍可被未来 append 复用
          owner_req_id=A,
          prev_seg_id=INVALID,              ← 链表头，没有前驱
          next_seg_id=INVALID,              ← A 只有一个 segment
          record_count=100, max_records=1024, ← 写了 100 条，还有大量空间（924 条可用）
          first_key_digest=h0 }              ← 首条 record 的 chunk_hash

  seg1: { seg_id=1, state=SEG_SEALED,      ← 剩余空间不足被 seal
          owner_req_id=B,
          prev_seg_id=INVALID,              ← B 的链表头
          next_seg_id=2,                    ← 链到 seg2
          record_count=1024, max_records=1024, ← 写满了 1024 条（1GB）
          first_key_digest=h0' }

  seg2: { seg_id=2, state=SEG_OPEN,        ← B 的 tail，还在写
          owner_req_id=B,
          prev_seg_id=1,                    ← 前一个是 seg1
          next_seg_id=INVALID,              ← 链表尾
          record_count=176, max_records=1024, ← 溢出的 176 条（1200 - 1024）
          first_key_digest=h1024' }
```

相比 full schema 去掉了 bitmap、live_bytes/allocated_bytes 等字段。segment 的物理位置通过 `seg_id × segment_size` 计算字节偏移，直接 pwrite/pread。

## 2.3 Segment 内部 Record

```c
typedef struct {
    uint8_t  key_digest[16];   // chunk_hash（LMCache 的 rolling prefix hash）
    uint32_t data_offset;      // 数据在 segment 内的偏移（segment 起始字节偏移 + data_offset = 文件/设备上的绝对偏移）
    uint32_t data_size;        // 数据大小（bytes）
} SegRecordV1;
```

**例子**：seg0 包含 Request A 的前 4 个 chunk（每个 1MB），segment 大小 1GB（共可容纳 1024 条 record）：

```
seg0 的 record 数组：
  records[0] = { key_digest=h0, data_offset=0,        data_size=1MB }
               含义：chunk_hash 为 h0 的数据，在 seg0 的 [0, 1MB) 偏移处
  records[1] = { key_digest=h1, data_offset=1MB,      data_size=1MB }
               含义：chunk_hash 为 h1 的数据，在 seg0 的 [1MB, 2MB) 偏移处
  records[2] = { key_digest=h2, data_offset=2MB,      data_size=1MB }
  records[3] = { key_digest=h3, data_offset=3MB,      data_size=1MB }

seg0 在文件/设备上的布局（seg0 起始偏移 = 0 × 1GB = 0）：
  文件偏移 [0      ...  1MB) = chunk0 的 KV 数据（256 tokens × 1 layer 的 K+V）
  文件偏移 [1MB    ...  2MB) = chunk1 的 KV 数据
  文件偏移 [2MB    ...  3MB) = chunk2 的 KV 数据
  文件偏移 [3MB    ...  4MB) = chunk3 的 KV 数据
  文件偏移 [4MB    ... 1GB)  = 空闲

读取 seg0 的 record[2] 的数据：
  abs_offset = seg_id(0) × segment_size(1GB) + data_offset(2MB) = 2MB
  pread(fd, staging_buf, 1MB, 2MB)
```

key_digest 用于 GET 时的顺序比对：reader 逐条检查 `records[i].key_digest == 我要找的 chunk_hash`。
data_offset + data_size 用于定位实际数据：`pread(fd, buf, data_size, seg_id * segment_size + data_offset)`。

相比 full schema 去掉了 version、slot 映射、LBA 信息、flags。V1 用 `seg_id × segment_size + data_offset` 计算字节偏移，直接 pwrite/pread。

## 2.4 Request Context

```c
typedef struct {
    uint64_t req_id;
    uint32_t state;            // REQ_OPEN / REQ_CLOSED

    uint32_t head_seg_id;      // segment chain 的头（读从这里开始）
    uint32_t tail_seg_id;      // segment chain 的尾（写往这里 append）

    uint64_t total_objects;    // 已写入的 record 总数
} ReqCtxV1;
```

**例子**：承接上面，Request A 有 100 个 chunk 在 1 个 segment 里，Request B 有 1200 个 chunk 跨 2 个 segment：

```
ReqTable:
  "A": { req_id=A, state=REQ_CLOSED,       ← close_put_req 后
         head_seg_id=0, tail_seg_id=0,      ← 只有一个 segment，head == tail
         total_objects=100 }                ← 写了 100 条 record（100MB / 1GB segment，空间充裕）

  "B": { req_id=B, state=REQ_OPEN,         ← 还在写
         head_seg_id=1, tail_seg_id=2,      ← chain: seg1 → seg2
         total_objects=1200 }               ← 1024(seg1) + 176(seg2)
```

head_seg_id 是 GET 的入口（PD 分离场景下从 head 开始顺序读全部数据）。
tail_seg_id 是 PUT 的写入点（新 record append 到 tail segment）。

相比 full schema 去掉了 kv_layout_id、bytes 统计、checkpoint 相关字段。

## 2.5 HeadKeyIndex

```c
typedef struct {
    uint8_t  first_key_digest[16];  // segment 首 key 的 chunk_hash
    uint32_t seg_id;
    // V1 去掉 generation，seg_id 不会被复用。
} HeadKeyIndexEntryV1;
```

V1 实现为简单的 HashMap<chunk_hash, HeadKeyIndexEntryV1>（单条映射）。
正常流程下不会出现同一个 chunk_hash 对应多个 segment——因为 lookup + skip_leading_tokens 机制保证了新 request 不会重复存已命中的 prefix。并发写 race condition 可能导致覆盖，V1 接受这个代价。未来可在 PUT 路径加写前检查来兜底。

**例子**：承接上面的 Request A（seg0, first_key=h0）和 Request B（seg1 first_key=h0', seg2 first_key=h1024'）：

```
HeadKeyIndex (HashMap):
  h0     → { first_key_digest=h0,     seg_id=0 }    ← 查 h0 能找到 A 的 seg0
  h0'    → { first_key_digest=h0',    seg_id=1 }    ← 查 h0' 能找到 B 的 seg1
  h1024' → { first_key_digest=h1024', seg_id=2 }    ← 查 h1024' 能找到 B 的 seg2（第 1025 个 chunk 开始新 segment）
```

lookup 时：新 request 拿自己的第一个 chunk_hash 查这个 HashMap，O(1) 找到候选 segment 的入口，然后进入 segment 顺序扫描比对后续 key。这就是"只需一次稀疏查找 + 顺序比对"的实现方式。

**索引时机**：segment 的第一条 record 写入时，立即将 `first_key_digest` 插入 HeadKeyIndex。不需要等 seal。这样 OPEN 的 segment 也能被别的 request 通过 HeadKeyIndex 查到，用于 prefix caching。

**并发安全**：OPEN segment 可以同时被 writer append 和 reader scan。安全条件是 `record_count` 在 record 完全写入之后才原子更新。Reader 进入 segment 时读一次 `record_count` 作为本次扫描的上界，不会读到写了一半的 record。

## 2.6 GET Session

```c
typedef struct {
    uint64_t session_id;       // 唯一标识（对应 LMCache 的 lookup_id）
    uint32_t state;            // GET_IDLE / GET_ACTIVE / GET_DONE

    uint32_t cur_seg_id;       // 当前扫描的 segment
    uint16_t cur_record_idx;   // 当前 record 位置（cursor）

    uint8_t  next_expected_key[16];  // 下一个预期的 chunk_hash
    // V1 不做 DEL，去掉 ref_cnt / pin 相关逻辑。未来做 DEL 时需要加 pin/unpin 防止读写冲突。
} GetSessionV1;
```

**例子**：layerwise 模式下，GPU server 1 正在分层读取 Request A 的数据（seg0 有 8 条 record：2 chunks × 4 layers，layer-major 排列）。已经读完 layer 0（2 条 record）正准备读 layer 1：

```
GetSessionTable:
  "gpu1_sess": { session_id="gpu1_sess",
                 state=GET_ACTIVE,
                 cur_seg_id=0,            ← 正在扫 seg0
                 cur_record_idx=2,        ← cursor 停在 record 2（layer 1 的起始位置）
                 next_expected_key=h0_L1  ← 下次 get 应该匹配 layer 1 的第一个 chunk
               }
```

下次 `batched_get("gpu1_sess", [h0_L1, h1_L1])` 调用时：
- 不查 HeadKeyIndex（session 已有 cursor）
- 直接从 cur_record_idx=2 开始扫
- records\[2].key == h0_L1 ✓ → cursor=3
- records\[3].key == h1_L1 ✓ → cursor=4
- 更新 session: cur_record_idx=4, next_expected_key=h0_L2

中间如果被别的 request 的 GET 打断（比如 gpu2 在读另一个 request），回来时 cursor 仍然在 4，不受影响。

---

# 3. API

## 3.1 PUT 路径

### `open_put_req(req_id) → ReqCtxV1`

创建一个 request context。不分配 segment（lazy allocation）。

```
前置条件：req_id 不存在于 ReqTable
后置条件：ReqTable[req_id] = ReqCtxV1{head=INVALID, tail=INVALID, total_objects=0}
```

### `append_records(req_id, records: List<key_digest, data, size>) → success/fail`

将一批 record 追加到 request 的 tail segment。

```
流程：
1. 查 ReqTable[req_id] → 获取 tail_seg_id
2. 如果 tail_seg_id == INVALID（首次写入）：
   - 从 free list 分配一个 segment
   - 设为 SEG_OPEN，owner = req_id
   - 更新 ReqCtx.head_seg_id = ReqCtx.tail_seg_id = new_seg_id
3. 对每条 record：
   a. 如果 tail segment 剩余空间 < 当前 record 的 data_size → seal tail → 分配新 segment → 链接 → 更新 tail
   b. 将 (key_digest, data) 写入 tail segment 的 record 数组
   c. 如果是该 segment 的第一条 record：
      - 记录 first_key_digest
      - 立即插入 HeadKeyIndex（不等 seal）
   d. record_count++（原子操作，必须在 b/c 之后）
   e. ReqCtx.total_objects++
4. 返回 success

Seal 操作（剩余空间不足时触发）：
- segment.state = SEG_SEALED
- （HeadKeyIndex 已经在首条 record 写入时插入过了，此处不需要再插入）
```

**对齐 LMCache**：`batched_submit_put_task(req_id, keys, objs)` 直接映射为 `append_records`。每个 `CacheEngineKey` 的 `chunk_hash` 就是 `key_digest`，`MemoryObj` 的数据就是 `data`。

### `close_put_req(req_id)`

关闭 request。tail segment 保持 OPEN，不强制 seal。

```
流程：
1. ReqCtx.state = REQ_CLOSED
   （tail segment 不 seal——避免浪费空间。
    HeadKeyIndex 已在首条 record 写入时插入，
    别的 request 已经能查到这个 segment 做 prefix caching。）
```

> 注：只有当 segment 剩余空间放不下下一条 record 时才 seal（在 `append_records` 里触发）。`close_put_req` 不 seal。
> 未来如果需要回收空间（DEL_REQ），可以在那时再 seal。

## 3.2 GET 路径 — lookup（prefix caching）

### `batched_contains(session_id, keys: List<key_digest>) → hit_count: int`

从第一个 key 开始，返回连续命中了几个 key。

```
流程：
1. 用 keys[0] 查 HeadKeyIndex → 获取候选 segment 列表
2. 如果无候选 → 返回 0
3. 选择一个候选 segment（MRU 或 best-match 策略）
4. 进入该 segment：
   a. 从 record_idx=0 开始
   b. 比对 records[record_idx].key_digest == keys[i]
   c. 匹配 → i++, record_idx++，继续
   d. 不匹配 → 停止
   e. 到达 segment 末尾 → 如果有 next_seg_id，跳到下一个 segment 继续
      → 如果没有 next_seg_id，用 keys[i] 在 HeadKeyIndex reseek
5. 返回 i（连续命中的 key 数量）

可选：打开一个 GetSession 保存 cursor 位置，用于后续 batched_get。
```

**对齐 LMCache**：`batched_async_contains(lookup_id, keys, pin)` 直接映射为 `batched_contains`。`lookup_id` 就是 `session_id`。返回值（连续命中 key 数）可直接换算成 token 数。

### `batched_get(session_id, keys: List<key_digest>) → List<data>`

从 session 的 cursor 位置开始，顺序读取数据。

```
流程：
1. 查 GetSessionTable[session_id]
2. 如果不存在（首次 get）：
   - 用 keys[0] 查 HeadKeyIndex → 找到 segment
   - 创建 GetSession{cur_seg_id, cur_record_idx=0}
3. 如果已存在（继续上次的位置）：
   - 直接从 cursor 继续
4. 对每个 key：
   a. 比对 records[cur_record_idx].key_digest == key
   b. 匹配 → 读取 data，cur_record_idx++
   c. 到达 segment 末尾 → 跳到 next_seg_id，更新 cur_seg_id
   d. 不匹配 → 停止（异常情况，不应发生在正常流程中）
5. 返回读取到的 data 列表
```

### `close_get_session(session_id)`

关闭 GET session，释放资源。

```
流程：
1. 从 GetSessionTable 中删除 session
   （V1 不做 pin/unpin。未来做 DEL 时需要在此处 ref_cnt--）
```

## 3.3 完整 API 总结

| API                                  | 对齐 LMCache 接口                                 | 说明                 |
| ------------------------------------ | --------------------------------------------- | ------------------ |
| `open_put_req(req_id)`               | 隐式（首次 batched_submit_put_task 时）              | 创建 request context |
| `append_records(req_id, records)`    | `batched_submit_put_task(keys, objs, req_id)` | 追加到 segment chain  |
| `close_put_req(req_id)`              | `request_finished()` 回调时                      | 关闭 request（不 seal） |
| `batched_contains(session_id, keys)` | `batched_async_contains(lookup_id, keys)`     | HeadKeyIndex + 顺序扫 |
| `batched_get(session_id, keys)`      | `batched_get_non_blocking(lookup_id, keys)`   | 从 cursor 继续读       |
| `close_get_session(session_id)`      | retrieve 完成后                                  | 释放 session         |

---

# 4. 不变量（V1）

## 4.1 PUT 侧

1. 每个 request 只有一个 OPEN 的 tail segment
2. 一条 record 必须完整落在一个 segment 内
3. 当 tail segment 剩余空间 < 待写入 record 的 data_size 时，seal 该 segment 再开新的
4. **首条 record 写入时**插入 HeadKeyIndex（不等 seal）
5. `record_count` 在 record 完全写入之后才原子更新（并发安全的保证）
6. 同一 segment chain 的 segment 通过 prev/next 双向链接
7. `close_put_req` 不 seal tail segment（避免空间浪费）

## 4.2 GET 侧

1. HeadKeyIndex 索引所有 segment（包括 OPEN 的）的首 key
2. 进入 segment 后只允许按 record_idx 顺序扫描
3. Reader 进入 segment 时读一次 `record_count` 作为扫描上界（不会读到写了一半的 record）
4. 每个 GetSession 有独立的 cursor，互不干扰
5. 多个 session 可以并发读同一个 segment
6. OPEN segment 可以同时被 writer append 和 reader scan（并发安全）
7. V1 不做 DEL，segment 不会被释放（未来做 DEL 时需要 ref_cnt 保护）

## 4.3 跨 segment 的顺序扫描

当 cursor 到达 segment 末尾时，有两种继续方式：

1. **沿 chain 继续**：如果 next_seg_id 有效，直接跳到下一个 segment（同一个 request 的 chain）
2. **HeadKeyIndex reseek**：如果 next_seg_id 无效（chain 结束），但 keys 列表还有未匹配的 key，用该 key 在 HeadKeyIndex 中查找（可能命中另一个 request 的 segment，包括 OPEN 的，即 prefix caching 场景）

---

# 5. 与现有代码的映射

## 5.1 替换关系

| 现有 V0 组件 | V1 替换 |
|---|---|
| `SlotTable`（chunk_hash → slot_idx 全量索引） | `HeadKeyIndex`（稀疏首 key 索引）+ `SegmentDirectory` |
| `KVCacheStore.put(key, data)` 无 request | `open_put_req` + `append_records` |
| `KVCacheStore.get(key)` 单 key 随机查 | `batched_get(session_id, keys)` cursor 顺序扫 |
| `KVCacheStore.contains(key)` 逐 key 查 | `batched_contains(session_id, keys)` HeadKeyIndex + 顺序比对 |

## 5.2 保留组件

| 组件 | 保留原因 |
|---|---|
| `StagingBufferPool` | O_DIRECT 对齐仍需要（V1 simulator 可选跳过） |
| `pwrite/pread` 底层 | SSD I/O 不变，segment 寻址从 slot_idx × slot_size 改为 seg_id × segment_size + data_offset |
| LMCache backend adapter 模式 | 接口模式不变，只是内部逻辑替换 |

## 5.3 LMCache 接口改动

```
需要改的（3 个文件加 req_id=None 默认参数）：
  ① cache_engine.py: store() / store_layer()
  ② storage_manager.py: batched_put()
  ③ abstract_backend.py: batched_submit_put_task()

需要改的（1 个文件把 fake_lookup_id 换成真正的 session_id）：
  ④ storage_manager.py: layerwise_batched_get() 的 lookup_id 参数
```

---

# 6. Simulator 实现

## 6.1 内存布局

```
fd: 文件描述符（O_DIRECT 打开的文件或裸分区）
  segment 数据区：fd 上的 [seg_id × segment_size, (seg_id+1) × segment_size) 区间
  
segment_directory[MAX_SEGMENTS]:  SegmentEntryV1 数组（内存中）
segment_records[MAX_SEGMENTS]:    SegRecordV1[max_records] 数组（内存中）

req_table: HashMap<uint64_t, ReqCtxV1>
head_key_index: HashMap<[u8; 16], HeadKeyIndexEntryV1>
session_table: HashMap<uint64_t, GetSessionV1>
free_list: Vec<uint32_t>  # 空闲 segment ID 列表
```

## 6.2 V1 复用 / 不需要的

复用现有基础设施：
- O_DIRECT + StagingBufferPool（已有）
- pwrite/pread（已有，寻址逻辑从 slot 改为 segment）
- 文件 / 裸分区两用模式（已有）

不需要：
- bitmap
- 事务回滚（V1 假设写不会失败）
- LBA 级别的精细计算（用 `seg_id × segment_size + data_offset` 的字节偏移即可）

## 6.3 场景

1. **基本 PUT/GET**：写一个 request 的 N 个 chunk，然后用 session 读回来，验证数据一致
2. **segment chain 增长**：写满一个 segment，触发 seal + 新 segment 分配，验证 chain 完整
3. **batched_contains**：写入 request A，用 A 的 key 列表 lookup，验证连续命中数
4. **prefix caching**：写入 request A，然后用 request B（共享前缀）的 key 做 lookup，验证能命中 A 的 sealed segment
5. **多 session 并发**：两个 session 同时读同一个 request 的 chain，各自 cursor 独立
6. **layerwise GET**：layerwise 写入（layer-major 顺序），然后分层读取，验证 session cursor 正确恢复
