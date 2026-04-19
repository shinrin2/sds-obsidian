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

# Background: vLLM 和 LMCache 的 KVCache 单位（以及这版架构的组织方式）

### vLLM

- 最小计量单位：**1 Full Block**
- 在 Llama-3.1-8B / bf16 / per-layer 的典型假设下：

$$
16\ tokens \times 2 (K/V) \times 8\ kv\_heads \times 128\ head\_size \times 2\ bytes = 64KB
$$

也就是：

- **1 full block = 16 tokens / per-layer / 64KB**
- 映射到底层：
  - `64KB = 2 × 32KB slots`

---

### LMCache

- 最小计量单位：**1 Full Chunk**
- 在同样的典型假设下：

$$
256\ tokens \times 2 (K/V) \times 8\ kv\_heads \times 128\ head\_size \times 2\ bytes = 1MB
$$

也就是：

- **1 full chunk = 256 tokens / per-layer / 1MB**
- 映射到底层：
  - `1MB = 32 × 32KB slots`

---

### 这版新架构的关键点

这版不再把 KVCache 当成：

- “全局 key-value store + 单 open cursor”

而是把 **request-private KV** 组织成：

> **一个 request = 一条 append-only 的 segment deque**
>
> - 从 **head** 顺序读
> - 在 **tail** 继续写
> - 从 **tail** 开始删

所以：

- **block / chunk**：仍然是对象单位
- **request**：变成组织与回收单位
- **segment**：变成 request-owned 的物理段节点

下面的 API 示例都基于：

- `segment_size = 8MB`
- `slot_size = 32KB`
- `slots_per_segment = 256`
- `lba_size = 4KB`
- `slot_lba_count = 8`
- `segment_lba_count = 2048`

---

# 启动

启动和旧版一样：Host 先把某个 namespace 的一段 LBA 范围交给卡管理。

假设：

- `ssd_id = 2`
- `nsid = 1`
- `lba_size = 4096`
- `total_lbas = 1000000000`
- `data_region_base_lba = 262144`
- `data_region_lba_count = 900000000`

---

## Phase 1: Host 探测 SSD 几何信息

1. Host 用 SPDK probe namespace，得到：

```c
uint32_t lba_size        = 4096;
uint64_t total_lbas      = 1000000000;
uint32_t nsid            = 1;
uint16_t ssd_id          = 2;
```

2. Host 决定由卡管理的 LBA 区间：

```c
uint64_t data_region_base_lba  = 262144;
uint64_t data_region_lba_count = 900000000;
```

3. Host 计算固定几何：

```c
uint32_t segment_size_bytes = 8 * 1024 * 1024;   // 8MB
uint32_t slot_size_bytes    = 32 * 1024;         // 32KB

uint32_t slot_lba_count     = slot_size_bytes / lba_size;     // 8
uint32_t segment_lba_count  = segment_size_bytes / lba_size;  // 2048
uint32_t slots_per_segment  = segment_size_bytes / slot_size_bytes; // 256
```

---

## Phase 2: Host 向卡注册 namespace

4. Host 发送 `REGISTER_NAMESPACE`

```c
RegisterNamespaceCmdV1 cmd = {
    .ssd_id               = 2,
    .reserved0            = 0,
    .nsid                 = 1,

    .lba_size_bytes       = 4096,
    .segment_size_bytes   = 8 * 1024 * 1024,  // 8MB
    .slot_size_bytes      = 32 * 1024,        // 32KB
    .reserved1            = 0,

    .total_lbas           = 1000000000,
    .data_region_base_lba = 262144,
    .data_region_lba_count= 900000000,
};
```

5. 卡收到后，计算并初始化：

```c
slot_lba_count    = 8;
segment_lba_count = 2048;
slots_per_segment = 256;
max_segments      = 900000000 / 2048; // 439453
```

6. 卡初始化所有 segment 为 FREE

```c
for (uint32_t seg_id = 0; seg_id < 439453; seg_id++) {
    segment_directory[seg_id].state          = SEG_FREE;
    segment_directory[seg_id].owner_req_id   = 0;
    segment_directory[seg_id].prev_seg_id    = INVALID_SEG_ID_V1;
    segment_directory[seg_id].next_seg_id    = INVALID_SEG_ID_V1;
    segment_directory[seg_id].next_free_slot = 0;
    segment_directory[seg_id].live_slots     = 0;
    segment_directory[seg_id].object_count   = 0;
    segment_directory[seg_id].allocated_bytes= 0;
    segment_directory[seg_id].live_bytes     = 0;
    memset(segment_directory[seg_id].allocated_bitmap, 0, sizeof(uint64_t) * 4);
    memset(segment_directory[seg_id].valid_bitmap,     0, sizeof(uint64_t) * 4);
}
```

7. `Req Table` 为空：

```c
req_table_count = 0;
```

8. `Pending Append Txn Table` 为空：

```c
pending_txn_count = 0;
```

9. 卡返回：

```c
RegisterNamespaceRespV1 resp = {
    .status             = KVDPU_OK,
    .reserved0          = 0,
    .max_segments       = 439453,
    .slots_per_segment  = 256,
    .slot_lba_count     = 8,
    .segment_lba_count  = 2048,
};
```

---

# OPEN_REQUEST

在新架构里，request 变成一个显式生命周期对象。Host 先打开 request，再往这条 request 链里 append object。

假设：

- `req_id = 66`
- `kv_layout_id = 1001`
- 其含义是：`LMCache-style per-layer full chunk, token_count=256, object_size=1MB`

---

## Phase 1: Host 发送 OPEN_REQUEST

1. Host 发送：

```c
OpenRequestCmdV1 cmd = {
    .ssd_id       = 2,
    .reserved0    = 0,
    .nsid         = 1,

    .req_id       = 66,
    .kv_layout_id = 1001,
    .flags        = 0,
};
```

---

## Phase 2: 卡创建 ReqCtx

2. 卡检查 `req_id = 66` 是否已存在  
   - 不存在，允许创建

3. 卡插入一条 `ReqCtxV1`

```c
ReqCtxV1 req = {
    .req_id              = 66,
    .kv_layout_id        = 1001,
    .state               = REQ_OPEN,

    .head_seg_id         = INVALID_SEG_ID_V1,
    .tail_seg_id         = INVALID_SEG_ID_V1,

    .total_objects       = 0,
    .next_object_ordinal = 0,

    .total_logical_bytes = 0,
    .total_physical_bytes= 0,

    .checkpoint_stride   = 16,
    .flags               = 0,
};
```

注意：

- **这一步不分配 segment**
- 第一个 segment 采用 **lazy allocation**
- 也就是第一次 `PREPARE_APPEND` 时才真正从 free list 拿一个 segment

4. 卡返回：

```c
OpenRequestRespV1 resp = {
    .status    = KVDPU_OK,
    .reserved0 = 0,
    .req_id    = 66,
    .state     = REQ_OPEN,
    .flags     = 0,
};
```

---

# PUT

下面的 PUT 示例都以：

- `req_id = 66`
- `kv_layout_id = 1001`
- object 粒度 = `1MB = 32 slots`

为例。

为了便于展示，我们先写入一个 object，再补一个“第 9 个 object 跨 segment”的例子。

---

## Phase 1: PREPARE_APPEND（第一次写入 1MB object）

### 输入对象

假设 Host 当前要写的是：

- `layer_id = 3`
- `token_start = 0`
- `token_count = 256`
- `logical_len = 1048576`
- `physical_len = 1048576`
- `object_digest = hash(req66/layer3/tokens0..255)`

1. Host 发送：

```c
PrepareAppendCmdV1 cmd = {
    .ssd_id       = 2,
    .reserved0    = 0,
    .nsid         = 1,

    .req_id       = 66,
    .kv_layout_id = 1001,
    .flags        = 0,

    .layer_id     = 3,
    .token_start  = 0,
    .token_count  = 256,
    .logical_len  = 1048576,

    .physical_len = 1048576,
    .checksum32   = 0x12345678,
    .reserved1    = 0,
    .reserved2    = 0,

    .object_digest = {0xAA, 0xBB, 0xCC, 0xDD, ...},
};
```

---

## Phase 2: 卡处理 PREPARE_APPEND

2. 卡查 `ReqCtx[66]`

```c
req = req_table_lookup(66);

// 当前状态：
req->head_seg_id = INVALID_SEG_ID_V1;
req->tail_seg_id = INVALID_SEG_ID_V1;
req->next_object_ordinal = 0;
```

3. 因为还没有 tail segment，卡做 lazy allocation  
   假设拿到 `seg_id = 0`

```c
ReqSegNodeV1 *seg = &segment_directory[0];

seg->ssd_id          = 2;
seg->nsid            = 1;
seg->seg_id          = 0;
seg->state           = SEG_REQ_OPEN;
seg->owner_req_id    = 66;
seg->prev_seg_id     = INVALID_SEG_ID_V1;
seg->next_seg_id     = INVALID_SEG_ID_V1;
seg->base_lba        = 262144 + 0 * 2048; // 262144
seg->total_slots     = 256;
seg->next_free_slot  = 0;
seg->live_slots      = 0;
seg->object_count    = 0;
seg->first_object_ordinal = 0;
seg->last_object_ordinal  = 0;
seg->live_bytes      = 0;
seg->allocated_bytes = 0;
memset(seg->allocated_bitmap, 0, sizeof(uint64_t) * 4);
memset(seg->valid_bitmap,     0, sizeof(uint64_t) * 4);
```

4. 更新 `ReqCtx`

```c
req->head_seg_id = 0;
req->tail_seg_id = 0;
```

5. 计算 object 需要的 slot 数：

```c
slot_count = physical_len / 32768; // 1048576 / 32768 = 32
start_slot = seg->next_free_slot;  // 0
```

6. 在 `seg0.slot 0..31` 预留空间

```c
// allocated_bitmap 的 bit 0~31 置 1
segment_directory[0].allocated_bitmap[0] |= 0xFFFFFFFFULL;

segment_directory[0].allocated_bytes += 1048576; // 1MB
segment_directory[0].next_free_slot  += 32;      // 32
```

7. 计算 LBA：

```c
base_lba  = 262144;
lba_start = 262144 + 0 * 8;   // 262144
lba_count = 32 * 8;           // 256
```

8. 生成 `ValueDescV1`

```c
ValueDescV1 new_value = {
    .ssd_id       = 2,
    .reserved0    = 0,
    .nsid         = 1,
    .lba_start    = 262144,
    .lba_count    = 256,
    .logical_len  = 1048576,
    .physical_len = 1048576,
    .slot_count   = 32,
    .version      = 1,
    .flags        = 0x01,
};
```

9. 生成 `PlacementRefV1`

```c
PlacementRefV1 new_place = {
    .ssd_id     = 2,
    .reserved0  = 0,
    .nsid       = 1,
    .seg_id     = 0,
    .start_slot = 0,
    .slot_count = 32,
    .flags      = 0,
};
```

10. 创建 `PendingAppendTxnRecordV1`

```c
PendingAppendTxnRecordV1 txn = {
    .txn_id          = 1,
    .state           = TXN_PREPARED,
    .flags           = 0,

    .req_id          = 66,
    .object_ordinal  = 0,
    .kv_layout_id    = 1001,

    .layer_id        = 3,
    .token_start     = 0,
    .token_count     = 256,
    .reserved0       = 0,

    .object_digest   = {0xAA, 0xBB, 0xCC, 0xDD, ...},

    .logical_len     = 1048576,
    .physical_len    = 1048576,
    .checksum32      = 0x12345678,
    .reserved1       = 0,

    .new_value       = new_value,
    .new_place       = new_place,
    .ts_prepare      = now_ns(),
};
```

11. 卡返回：

```c
PrepareAppendRespV1 resp = {
    .txn_id         = 1,
    .status         = KVDPU_OK,
    .reserved0      = 0,
    .object_ordinal = 0,
    .tail_seg_id    = 0,
    .new_value      = new_value,
};
```

---

## Phase 3: Host 数据写入（SPDK NVMe Write）

12. Host 收到 `ValueDescV1` 后，直接发一次顺序 write：

```c
spdk_nvme_ns_cmd_write(ns, qpair,
    obj.data_ptr,     // Host buffer
    262144,           // lba_start
    256,              // lba_count
    write_cb, ctx, 0);
```

13. SSD 把 `obj.data_ptr[0..1MB)` 写到：

- `seg0.slot 0..31`
- 对应的 LBA 区间 `[262144, 262399]`

14. completion 到达 Host

---

## Phase 4: COMMIT_APPEND

15. Host 发送：

```c
CommitAppendCmdV1 cmd = {
    .ssd_id       = 2,
    .reserved0    = 0,
    .nsid         = 1,

    .txn_id       = 1,
    .status_code  = KVDPU_OK,
    .flags        = 0,
};
```

16. 卡查回 `PendingAppendTxnRecordV1(txn_id=1)`，确认为 `TXN_PREPARED`

17. 卡把这次写入正式插入 `seg0` 的 object directory

```c
SegObjectRecordV1 rec = {
    .req_id         = 66,
    .object_ordinal = 0,
    .layer_id       = 3,
    .token_start    = 0,
    .token_count    = 256,
    .object_digest  = {0xAA, 0xBB, 0xCC, 0xDD, ...},
    .value          = new_value,
    .place          = new_place,
    .flags          = 0x01, // committed
    .reserved0      = 0,
};

segment_object_directory[0].records[0] = rec;
segment_object_directory[0].record_count = 1;
```

18. 卡更新 `seg0.valid_bitmap / live_bytes / object_count`

```c
segment_directory[0].valid_bitmap[0] |= 0xFFFFFFFFULL; // slot 0..31 置 1
segment_directory[0].live_slots      += 32;
segment_directory[0].live_bytes      += 1048576;
segment_directory[0].object_count    += 1;
segment_directory[0].first_object_ordinal = 0;
segment_directory[0].last_object_ordinal  = 0;
```

19. 卡更新 `ReqCtx`

```c
req_table[66].total_objects        += 1;        // 1
req_table[66].next_object_ordinal  += 1;        // 1
req_table[66].total_logical_bytes  += 1048576;  // 1MB
req_table[66].total_physical_bytes += 1048576;  // 1MB
```

20. 卡把 `txn.state = TXN_COMMITTED`

---

## Phase 5: PUT 完成后的卡状态

此时卡内部状态：

```text
ReqCtx[66]:
  state               = REQ_OPEN
  head_seg_id         = 0
  tail_seg_id         = 0
  total_objects       = 1
  next_object_ordinal = 1
  total_logical_bytes = 1048576
  total_physical_bytes= 1048576
```

```text
segment_directory[0]:
  state               = SEG_REQ_OPEN
  owner_req_id        = 66
  prev_seg_id         = INVALID
  next_seg_id         = INVALID
  next_free_slot      = 32
  live_slots          = 32
  object_count        = 1
  allocated_bytes     = 1048576
  live_bytes          = 1048576
  allocated_bitmap    = slot 0..31 为 1
  valid_bitmap        = slot 0..31 为 1
```

```text
segment_object_directory[0]:
  record_count        = 1
  records[0]          = object_ordinal 0, layer 3, tokens 0..255
```

---

## 补充例子：第 9 个 object 触发新的 segment

为了说明 segment 链如何增长，我们再假设 request `66` 后续又连续写入了 8 个 `1MB` object。

### 写入前状态

假设 `seg0` 已经写满 8 个对象：

```text
segment_directory[0]:
  state          = SEG_REQ_OPEN
  next_free_slot = 256
  live_slots     = 256
  object_count   = 8
```

现在来了第 9 个 object（`object_ordinal = 8`）：

- `layer_id = 3`
- `token_start = 2048`
- `token_count = 256`
- `physical_len = 1MB`

### PREPARE_APPEND 时

1. 卡发现 `seg0` 放不下新的 32 个 slot
2. 把 `seg0` seal：

```c
segment_directory[0].state = SEG_REQ_SEALED;
```

3. 从 free list 分配 `seg1`
4. 建立链表关系：

```c
segment_directory[0].next_seg_id = 1;

segment_directory[1].state        = SEG_REQ_OPEN;
segment_directory[1].owner_req_id = 66;
segment_directory[1].prev_seg_id  = 0;
segment_directory[1].next_seg_id  = INVALID_SEG_ID_V1;
segment_directory[1].base_lba     = 262144 + 1 * 2048; // 264192
segment_directory[1].next_free_slot = 0;
```

5. 更新 `ReqCtx.tail_seg_id = 1`

6. 在 `seg1.slot 0..31` 分配这次 object

### 结果

request `66` 的 segment deque 变成：

```mermaid
flowchart LR
    R["Req 66"] --> S0["seg0<br/>obj0..7<br/>SEALED"]
    S0 <--> S1["seg1<br/>obj8..?<br/>OPEN tail"]
```

这就是新架构最核心的“按 request 组织”的样子。

---

# GET

在新架构里，GET 的主路径是 **按 request 扫描**。

下面假设 request `66` 现在已经有 `10` 个 object：

- `seg0`：object `0..7`
- `seg1`：object `8..9`

---

## Phase 1: LOOKUP_REQ_SCAN（取前 4 个 object）

1. Host 发送：

```c
LookupReqScanCmdV1 cmd = {
    .ssd_id               = 2,
    .reserved0            = 0,
    .nsid                 = 1,

    .req_id               = 66,
    .start_object_ordinal = 0,
    .max_objects          = 4,
    .flags                = 0,
};
```

---

## Phase 2: 卡处理 LOOKUP_REQ_SCAN

2. 卡查 `ReqCtx[66]`

```c
ReqCtxV1 *req = &req_table[66];

// 当前：
req->head_seg_id   = 0;
req->tail_seg_id   = 1;
req->total_objects = 10;
```

3. `start_object_ordinal = 0`，直接从 `head_seg_id = 0` 开始扫  
   不需要 checkpoint

4. 卡顺序读取 `segment_object_directory[0].records`

找到：

- `records[0] -> object_ordinal = 0`
- `records[1] -> object_ordinal = 1`
- `records[2] -> object_ordinal = 2`
- `records[3] -> object_ordinal = 3`

5. 卡把这 4 条组织成 `ReqObjectViewV1[]`

```c
LookupReqScanRespV1 resp = {
    .found_count         = 4,
    .eof                 = 0,
    .reserved0           = 0,
    .next_object_ordinal = 4,
    .flags               = 0,

    .objects = {
        // object 0
        {
            .req_id         = 66,
            .object_ordinal = 0,
            .layer_id       = 3,
            .token_start    = 0,
            .token_count    = 256,
            .flags          = 1,
            .reserved0      = 0,
            .object_digest  = { ... },
            .value = {
                .ssd_id       = 2,
                .nsid         = 1,
                .lba_start    = 262144,
                .lba_count    = 256,
                .logical_len  = 1048576,
                .physical_len = 1048576,
                .slot_count   = 32,
                .version      = 1,
                .flags        = 1,
            },
        },

        // object 1
        {
            .req_id         = 66,
            .object_ordinal = 1,
            .layer_id       = 3,
            .token_start    = 256,
            .token_count    = 256,
            .flags          = 1,
            .reserved0      = 0,
            .object_digest  = { ... },
            .value = {
                .ssd_id       = 2,
                .nsid         = 1,
                .lba_start    = 262400, // seg0.slot 32..63
                .lba_count    = 256,
                .logical_len  = 1048576,
                .physical_len = 1048576,
                .slot_count   = 32,
                .version      = 1,
                .flags        = 1,
            },
        },

        // object 2, 3 省略
    },
};
```

---

## Phase 3: Host 数据读取（SPDK NVMe Read）

6. Host 对 `resp.objects[0..3]` 逐条发 SSD read：

```c
for (int i = 0; i < resp.found_count; i++) {
    spdk_nvme_ns_cmd_read(ns, qpair,
        dst_buf[i],
        resp.objects[i].value.lba_start,
        resp.objects[i].value.lba_count,
        read_cb, ctx, 0);
}
```

7. SSD 把这 4 个 1MB object 依次读回

---

## Phase 4: 返回上层

8. Host 上层可以按：

- `object_ordinal`
- `layer_id`
- `token_start / token_count`

恢复这些对象在 request 中的语义顺序。

---

## 补充例子：跨 segment 读取 object 8..9

如果 Host 现在想读 request `66` 的最后两个对象，则发：

```c
LookupReqScanCmdV1 cmd = {
    .ssd_id               = 2,
    .reserved0            = 0,
    .nsid                 = 1,

    .req_id               = 66,
    .start_object_ordinal = 8,
    .max_objects          = 4,
    .flags                = 0,
};
```

卡会：

1. 用 checkpoint（如果有）或顺序跳到 `object_ordinal = 8`
2. 找到 `seg1.records[0]` 和 `seg1.records[1]`
3. 返回：

```text
object 8 -> seg1.slot 0..31  -> lba_start = 264192
object 9 -> seg1.slot 32..63 -> lba_start = 264448
```

此时 `resp.eof = 1`，因为 request 已经扫到末尾。

---

# DELETE

在新架构里，DELETE 的主语义变成：

- `DEL_REQ(req_id)`

删除时不再去全局 key index 里找某一个 key，而是直接从 request 的 **tail** 开始回收整条 segment 链。

---

## 为什么 DELETE 是这版 request-private 架构的核心操作

因为这版设计的收益，正体现在这里：

- PUT：不再受全局单 open cursor 混写影响
- GET：天然按 request 顺序 scan
- **DELETE：可以直接按 request 删除整个 deque**

也就是说，旧版架构想要达到的“尽量让一起死的数据放一起”，在这版架构里被提升成了**基本组织原则**。

---

## 场景：request 66 有 10 个 1MB object

假设当前状态：

- `seg0`：object `0..7`
- `seg1`：object `8..9`

也就是：

```mermaid
flowchart LR
    R["Req 66"] --> S0["seg0<br/>obj0..7<br/>SEALED"]
    S0 <--> S1["seg1<br/>obj8..9<br/>OPEN tail"]
```

并且：

```text
ReqCtx[66]:
  head_seg_id   = 0
  tail_seg_id   = 1
  total_objects = 10
```

---

## Phase 1: Host 发送 DEL_REQ

1. Host 发送：

```c
DelReqCmdV1 cmd = {
    .ssd_id    = 2,
    .reserved0 = 0,
    .nsid      = 1,

    .req_id    = 66,
    .mode      = 0,   // full delete
    .arg0      = 0,
};
```

---

## Phase 2: 卡处理 DEL_REQ

2. 卡查 `ReqCtx[66]`

```c
ReqCtxV1 *req = &req_table[66];
```

3. 卡把 request 状态标为 deleting

```c
req->state = REQ_DELETING;
```

4. 先从 `tail_seg_id = 1` 开始处理

### 释放 seg1

```c
ReqSegNodeV1 *seg1 = &segment_directory[1];

// 因为 seg1 完全属于 req 66，所以不需要逐 object 清理 live bits 后再等 GC
// 直接整体回收

seg1->state           = SEG_FREE;
seg1->owner_req_id    = 0;
seg1->prev_seg_id     = INVALID_SEG_ID_V1;
seg1->next_seg_id     = INVALID_SEG_ID_V1;
seg1->next_free_slot  = 0;
seg1->live_slots      = 0;
seg1->object_count    = 0;
seg1->first_object_ordinal = 0;
seg1->last_object_ordinal  = 0;
seg1->live_bytes      = 0;
seg1->allocated_bytes = 0;
memset(seg1->allocated_bitmap, 0, sizeof(uint64_t) * 4);
memset(seg1->valid_bitmap,     0, sizeof(uint64_t) * 4);
seg1->generation++;
```

5. `tail = seg1.prev_seg_id = 0`

### 释放 seg0

6. 卡继续释放 `seg0`

```c
ReqSegNodeV1 *seg0 = &segment_directory[0];

seg0->state           = SEG_FREE;
seg0->owner_req_id    = 0;
seg0->prev_seg_id     = INVALID_SEG_ID_V1;
seg0->next_seg_id     = INVALID_SEG_ID_V1;
seg0->next_free_slot  = 0;
seg0->live_slots      = 0;
seg0->object_count    = 0;
seg0->first_object_ordinal = 0;
seg0->last_object_ordinal  = 0;
seg0->live_bytes      = 0;
seg0->allocated_bytes = 0;
memset(seg0->allocated_bitmap, 0, sizeof(uint64_t) * 4);
memset(seg0->valid_bitmap,     0, sizeof(uint64_t) * 4);
seg0->generation++;
```

7. `tail = seg0.prev_seg_id = INVALID_SEG_ID_V1`

8. 卡删除：

- `ReqCtx[66]`
- `ReqCheckpoint[66]`
- request-local 的所有 object directory records

---

## Phase 3: 卡返回结果

9. 卡返回：

```c
DelReqRespV1 resp = {
    .status               = KVDPU_OK,
    .reserved0            = 0,

    .freed_segments       = 2,
    .freed_objects        = 10,

    .freed_logical_bytes  = 10ULL * 1024 * 1024,
    .freed_physical_bytes = 10ULL * 1024 * 1024,
};
```

DELETE 完成。

---

## DELETE 完成后的状态

此时：

```text
ReqCtx[66]:
  不存在（已删除）
```

```text
segment_directory[1]:
  state           = SEG_FREE
  owner_req_id    = 0
  next_free_slot  = 0
  live_slots      = 0
  object_count    = 0
  allocated_bytes = 0
  live_bytes      = 0
```

```text
segment_directory[0]:
  state           = SEG_FREE
  owner_req_id    = 0
  next_free_slot  = 0
  live_slots      = 0
  object_count    = 0
  allocated_bytes = 0
  live_bytes      = 0
```

和旧版相比，这里最大的区别是：

- **不需要 `DEL_KEY`**
- **不需要 `Global KV Index` tombstone**
- **不需要 `Segment Reverse Map` 扫描**
- **不需要等 `live_bytes == 0` 才判断能否回收**
- 因为 segment 本来就只属于这一个 request

---

# GC

在这版 request-owned segment deque 架构里，GC 的角色被明显削弱。

换句话说：

> **正常回收的主路径不再是 GC，而是 `DEL_REQ`。**

---

## 为什么 GC 不再是主角

旧版里，segment 经常会混很多不同 key / 不同 request：

- 一个 key 删了，segment 里还有别的 live key
- `live_bytes` 很难归零
- 所以只能依赖后台 GC 搬迁

而这版里：

- segment 是 request 私有的
- request 结束时直接 tail-first 删整条链
- **绝大多数 segment 都能在 `DEL_REQ` 里直接 free**

因此：

- GC 不再负责“正常生命周期删除”
- GC 只负责少量异常 hole 和未来扩展场景

---

## 场景 A：主回收路径就是 DEL_REQ（零搬迁）

上面的 `DEL_REQ(req_id=66)` 已经展示了最典型的主回收路径：

1. `seg1` 直接 FREE
2. `seg0` 直接 FREE
3. 不涉及任何 SSD read/write
4. 不涉及 live object 搬迁

这是这版架构最理想、也是最常见的空间回收方式。

---

## 场景 B：后台 GC（只处理稀有 hole）

下面演示一个稀有场景：`PREPARE_APPEND` 成功，但 Host 写失败，留下 hole。

### 背景

假设 `req 77` 正在写入 `seg12`：

- object 0..5 已成功
- 第 6 个 object `PREPARE_APPEND` 成功，预留了 `slot 192..223`
- 但 Host write 失败，于是 `COMMIT_APPEND(status=ABORTED)`

此时 `seg12` 的状态可能是：

```text
allocated_bitmap:
  slot 0..223 = 1     // 因为 object 0..6 都预留过

valid_bitmap:
  slot 0..191 = 1     // object 0..5 committed
  slot 192..223 = 0   // object 6 aborted，留下 hole

next_free_slot = 224
```

### 这个 hole 的性质

- 它不是 live data
- 但它占住了 segment 尾部之前的一段空间
- request 77 如果还要继续活很久，这个 hole 不会立刻被 `DEL_REQ` 消掉

---

## 后台 GC 的思路

如果系统 free segments 太少，而 `seg12` 又有较大 hole，后台 GC 可以：

1. 选择 `seg12` 为 victim
2. 扫描其 `SegObjectRecordV1[]`
3. 找出仍然 committed 的 live objects（object 0..5）
4. 把它们重新 append 到 `req77` 的新 tail segment
5. 更新新的 object directory / ReqCtx
6. 释放旧的 `seg12`

### 流程图

```mermaid
flowchart TD
A["后台检测 free_segments 低"] --> B["选择 live_bytes 少 / hole 多 的 victim"]
B --> C["扫描 victim 的 SegObjectRecordV1[]"]
C --> D["把 committed live object 重新 append 到所属 request 的新 tail"]
D --> E["更新新旧 segment metadata"]
E --> F["victim -> SEG_FREE"]
```

### 这和旧版 GC 的关键区别

旧版 GC 的痛点是：

- 不同 request 的 live object 混在一个 segment
- GC 需要跨 key / 跨 request 搬迁

而这版里，victim segment 原本就只属于一个 request：

- victim 内 live object 仍然属于同一个 `req_id`
- 搬迁目标自然就是这个 request 的新 tail
- 元数据更新更简单

---

# 最后一句总结

这两份 API 例子背后的核心变化，其实就是：

> **PUT 不再是“全局 open cursor 上的 PREPARE_PUT”，而是“某个 request 的 tail 上的 PREPARE_APPEND”；GET 不再是“全局 key lookup”，而是“按 request 顺序 scan”；DELETE 不再是“删某个 key”，而是“删整条 request deque”。**

如果把它再压缩成一句更工程的话，就是：

> **旧版是“key-value store 风格的卡上元数据管理”；新版是“request-private append log / deque 风格的卡上元数据管理”。**
