---
type: ai-draft
source: AI 一次性生成
generated_date: 2026-04-16
generator: Claude Opus 4.6
prompt_gist: 苏格拉底式对话后整理 LMCache 存储侧 PUT/GET 关键数据结构与流向
created: 2026-04-16
tags:
  - ai-drafts
  - kvdpu
  - lmcache
  - interfaces
projects:
  - "[[KVDPU]]"
status: raw
sources:
  - "[[vLLM 存储侧接口阅读笔记 -- PUT GET Prefix]]"
  - "[[KVDPU 基本假设 -- 用REQUEST换掉完整索引]]"
related:
  - "[[KVDPU 基本假设 -- 用REQUEST换掉完整索引]]"
  - "[[vLLM 存储侧接口阅读笔记 -- PUT GET Prefix]]"
daily:
  - "[[2026-04-16]]"
---

> ⚠️ **这是 AI 一次性生成的草稿,不是我写的。** 只作参考原料。我的理解应体现在 root 里的 evergreen/project notes 中,那些 notes 会 `[[link]]` 回到本文件。详见 `[[笔记原则与 AI 协作准则]]` Part 2。

# 0. LMCache 在整体架构中的位置

在 [[vLLM 存储侧接口阅读笔记 -- PUT GET Prefix]] 里我们搞清楚了 vLLM 的三明治回调把 `(layer_name, kv_cache, attn_metadata)` 交给 connector。LMCache 就是这个 connector 的实现者。但 LMCache **并不直接用 `attn_metadata` 里 flat 的 `slot_mapping`**，而是在 adapter 层自己从 `RequestTracker.allocated_block_ids` 重建了 per-request 的 `slot_mapping`。

整体分三层，每层职责不同：

| 层         | 文件                   | 职责                                       | 是否知道 request |
| --------- | -------------------- | ---------------------------------------- | ------------ |
| Adapter 层 | `vllm_v1_adapter.py` | 面向 vLLM 的接口，per-request 状态追踪与拆分          | ✅ 知道         |
| Engine 层  | `cache_engine.py`    | 切 chunk 算 key → GPU↔CPU 搬运 → 路由到 backend | ❌ 不关心        |
| Storage 层 | `storage_backend/`   | 纯 key-value 存取                           | ❌ 不知道        |

**这三层的分界线决定了 [[KVDPU 基本假设 -- 用REQUEST换掉完整索引|KVDPU]] 的切入点：request 身份在哪里消失，就在哪里改。**

---

# 1. 核心转换：request 身份如何消失

这是理解 LMCache 架构最关键的一个点，后面所有设计选择都从这里展开。

Adapter 层按 request 拆分，每次调用 `LMCacheEngine.store()` 只处理一个 request。但 `store()` 内部第一步就是 `TokenDatabase.process_tokens()`：

```
token_ids → 按 chunk_size(256) 切块 → 对每个 chunk 做 rolling prefix hash → CacheEngineKey
```

### 1.1 CacheEngineKey — content-addressed 的对象 ID

`lmcache/utils.py:339`

```python
@dataclass(slots=True)
class CacheEngineKey:
    model_name: str
    world_size: int
    worker_id: int
    chunk_hash: int    # rolling prefix hash
    dtype: torch.dtype
```

`chunk_hash` 的生成方式（`token_database.py:329-336`）：

```python
def _prefix_hash(self, token_chunks):
    prefix_hash = NONE_HASH  # 固定初始值
    for token_chunk in token_chunks:
        prefix_hash = hash_func((prefix_hash, tokens_tuple, extra_keys))
        yield prefix_hash
```

- `tokens_tuple`：当前 chunk 的 token ID 序列
- `extra_keys`：多模态输入的附加信息，普通文本请求下为空 `()`
- hash 输入 = **（前一个 chunk 的 hash, 当前 chunk 的 tokens, 空 tuple）**

**关键性质：没有 `req_id`。两个不同 request，如果 tokens 相同，生成的 key 完全一样。**

从这一步开始，数据变成了一组独立的、content-addressed 的 key-value 对。request 身份消失了，后续的 MemoryObj 分配、GPU→CPU 搬运、StorageBackend 写入，都不知道这些 chunk 属于哪个 request。

子类 `LayerCacheEngineKey` 多一个 `layer_id: int` 字段，用于 layerwise 模式下为每层生成独立的 key。

### 1.2 Content-addressed 的优劣

**优势**：prefix dedup 天然免费——相同内容 = 相同 key = storage 里只存一份

**代价**：放弃了 LBA 级别的顺序性，依赖 filesystem/Redis 等后端做 key → 物理位置 的检索。如果要跳过 filesystem 直接管 SSD，每个 key 散落在 LBA 空间，需要自建全量 key→LBA 索引。

→ 这正是 [[KVDPU 基本假设 -- 用REQUEST换掉完整索引|KVDPU "用 request 换掉完整索引"]] 要挑战的地方。KVDPU 通过 `SEGMENT Linkedlist` 也能实现 prefix dedup：lookup 命中旧 request 的 segment → 新 request 只存新 chunk → GET session 通过 `HeadKeyIndex` reseek 跳转。

---

# 2. PUT 路径：从 GPU 到 Storage 的完整数据流

PUT 需要解决三个子问题：**搬什么（slot_mapping 定位）、搬到哪（CPU pinned memory）、怎么搬（DMA）**。但在搬之前，还有 adapter 层的 per-request 拆分。

## 2.0 Adapter 层：per-request 的拆分与 slot_mapping 重建

### Scheduler 侧：`build_connector_meta()`

遍历所有 scheduled request，为每个 request 做三件事：

**① 维护 `RequestTracker`**（`vllm_v1_adapter.py:106`）

```python
@dataclass
class RequestTracker:
    req_id: str
    prompt_len: int
    token_ids: list[int]             # 已调度的 token
    allocated_block_ids: list[int]   # vLLM 分配的 block
    num_saved_tokens: int = 0        # 已存了多少 token
    num_lmcache_cached_tokens: int = 0
```

**② 从 `block_ids` 重建 per-request 的 `slot_mapping`**（`vllm_v1_adapter.py:396-403`）

```python
block_ids = torch.tensor(tracker.allocated_block_ids, dtype=torch.long)
block_offsets = torch.arange(0, block_size, dtype=torch.long)
slot_mapping = (
    block_offsets.reshape((1, block_size))
    + block_ids.reshape((num_blocks, 1)) * block_size
)
slot_mapping = slot_mapping.flatten()[: len(token_ids)]
```

注意：LMCache **不用 vLLM `attn_metadata` 里 flat 的 `slot_mapping`**，而是自己从 `allocated_block_ids` 重建。这样每个 request 天然有独立的 `slot_mapping`。

**③ 计算 `SaveSpec`**

```python
@dataclass
class SaveSpec:
    skip_leading_tokens: int   # 跳过已存的前缀
    can_save: bool
```

`skip_leading_tokens = tracker.num_saved_tokens`，对齐到 `chunk_size` 边界。这避免了重复存储已经 PUT 过的 chunk。

最终打包成 `ReqMeta`（`vllm_v1_adapter.py:272`），序列化给 worker：

```python
@dataclass
class ReqMeta:
    req_id: str
    token_ids: list[int]
    slot_mapping: torch.Tensor
    save_spec: Optional[SaveSpec]
    load_spec: Optional[LoadSpec]
    disagg_spec: Optional[DisaggSpec]
    request_configs: Optional[dict]
```

### Worker 侧：`save_kv_layer()` / `wait_for_save()`

```python
for request in connector_metadata.requests:    # 逐 request 遍历
    ...
    lmcache_engine.store_layer(   # 或 store()
        token_ids,                # 这个 request 的 tokens
        mask=store_mask,          # skip_leading_tokens 以前标 False
        kvcaches=kvcaches,        # 整个 GPU paged buffer
        slot_mapping=slot_mapping, # 这个 request 的 slot_mapping
        req_id=request.req_id,    # ← req_id 传了进去，但目前只用于 logging
    )
```

**每次 `store()` 调用只处理一个 request。所以传给 StorageBackend 的那批 key 天然属于同一个 request。**

## 2.1 Engine 层第一步：切 chunk 算 key

`LMCacheEngine.store()` 内部（`cache_engine.py:458-466`）：

```python
for start, end, key in self.token_database.process_tokens(
    tokens, hashes, offsets, mask, request_configs=request_configs,
):
    # key 是 CacheEngineKey，content-addressed
    # start, end 是这个 chunk 在 token 序列中的位置
```

`ChunkedTokenDatabase.process_tokens()`（`token_database.py:338-400`）：
1. 按 `chunk_size`（默认 256）切块
2. 对每个 chunk 做 rolling prefix hash
3. 用 hash 构造 `CacheEngineKey`
4. 返回 `(start_idx, end_idx, CacheEngineKey)` 的迭代器

**这一步是 request → content-addressed 的转换点。**

## 2.2 Engine 层第二步：分配 CPU 侧容器（MemoryObj）

每个 chunk 对应一个 `MemoryObj`，从 CPU pinned memory pool 按需分配。

```python
memory_obj = self.storage_manager.allocate(
    kv_shapes, kv_dtypes, fmt=self.fmt, busy_loop=...
)
```

### 为什么是 pinned memory

GPU→CPU DMA 是硬件直接写物理地址，要求目标页不能被 OS 换出（swap）。如果 DMA 过程中目标页被 OS 换走，数据会写到错误的物理位置。所以目标内存必须是 **pinned memory**（页锁定内存），即告诉 OS "这段内存不许换页，钉死在物理地址上"。

### 为什么预分配池子

pin 操作本身很贵——需要修改 OS 页表、锁定物理页。不能每次 `store()` 都临时 `malloc + pin`，用完再 unpin。

### 两层设计

| 层级 | 做法 | 原因 |
|---|---|---|
| 物理层 | 启动时预分配 pinned memory pool（`PagedTensorMemoryAllocator`） | 避免反复 pin/unpin 的系统开销 |
| 逻辑层 | 每次 store 时从 pool 里按需分配 MemoryObj | 灵活应对不同大小的 chunk |

→ 和 vLLM GPU paged buffer **同一个思路**，只是一个在 GPU 上，一个在 CPU 上。vLLM 预分配 GPU paged buffer 的原因也类似：`cudaMalloc/cudaFree` 涉及 CPU-GPU sync 开销，不能每次 forward 都动态分配。

### MemoryObj 的关键 metadata

`lmcache/v1/memory_management.py:101`

```python
@dataclass
class MemoryObjMetadata:
    shape: torch.Size       # 逻辑形状
    dtype: Optional[torch.dtype]
    address: int            # 物理地址
    phy_size: int           # 物理大小 bytes
    ref_count: int          # 引用计数
    pin_count: int          # pin 计数（防止被驱逐）
    fmt: MemoryFormat       # KV 布局格式
```

### MemoryFormat — KV 在 CPU 上的布局

```python
class MemoryFormat(Enum):
    KV_2LTD  # [2, num_layers, num_tokens, hidden_dim]  — 非 layerwise，所有层打包
    KV_T2D   # [num_tokens, 2, hidden_dim]              — layerwise，单层
    KV_MLA_FMT  # [1, num_layers, num_tokens, aligned_head_size]  — MLA 架构
```

## 2.3 Engine 层第三步：GPU → CPU 搬运

```python
self.gpu_connector.batched_from_gpu(memory_objs, starts, ends, **kwargs)
# kwargs 里有 kvcaches=（GPU paged buffer）和 slot_mapping=（定位 GPU 上的数据）
```

- 用 CUDA kernel 按 `slot_mapping` 从 vLLM 的 GPU paged buffer 把 KV 拷到 `MemoryObj`
- 在 `store_stream`（独立 CUDA stream）上执行，不阻塞 forward

### layerwise vs 非 layerwise

| 模式 | 方法 | 行为 |
|---|---|---|
| 非 layerwise | `store()` | 一次把所有层搬完 |
| layerwise | `store_layer()` | generator 模式，每次 yield 搬一层 |

layerwise 的 generator 模式可以和 vLLM 三明治的 layer 循环流水线重叠：layer i 的 GPU→CPU 搬运和 layer i+1 的 attention compute 并行。这和 [[vLLM 存储侧接口阅读笔记 -- PUT GET Prefix#1.1 关键: vLLM 并不会主动声明"我现在要驱逐这个 REQ",而是逐渐把新产生的 KVCache 驱逐出去|vLLM 笔记中分析的 layer-by-layer 重叠机制]] 对应。

## 2.4 Engine 层第四步：异步提交给 StorageBackend

```python
self.storage_manager.batched_put(keys, memory_objs, transfer_spec=..., location=...)
```

### StorageBackend 接口

`lmcache/v1/storage_backend/abstract_backend.py`

```python
class StorageBackendInterface:
    def contains(self, key: CacheEngineKey) -> bool
    def batched_submit_put_task(self, keys, objs: List[MemoryObj]) -> None   # 异步
    def get_blocking(self, key: CacheEngineKey) -> Optional[MemoryObj]       # 同步
    def batched_get_blocking(self, keys) -> List[Optional[MemoryObj]]        # 同步
```

**纯 key-value 接口：只有 `CacheEngineKey` 和 `MemoryObj`，没有 `req_id`，没有 `slot_mapping`，没有 `layer_name`。**

PUT 是异步的（`submit_put_task`，名字里有"submit"和"task"），写下去不需要等完成。GET 是同步阻塞的（`get_blocking`），因为读完才能往 GPU 搬。

### StorageManager 的角色 — 编排层

`lmcache/v1/storage_backend/storage_manager.py`

StorageManager 不是 backend 本身，而是管理多个 backend 的编排层：

- **PUT 时**：同时写入所有启用的 backend
- **GET 时**：按优先级搜索各 backend（LocalCPUBackend → Remote → ...），命中后自动 write-back 到 `LocalCPUBackend`（热缓存）

```
StorageManager
  ├── allocator_backend (LocalCPUBackend) — CPU pinned memory 分配器 + L1 热缓存
  └── storage_backends (OrderedDict)
      ├── "LocalCPUBackend" — CPU 内存，最快
      ├── "RemoteBackend" — 走 RemoteConnector（Redis / S3 / FS / ...）
      ├── "GDSBackend" — GPU Direct Storage
      └── ...
```

### RemoteConnector — Storage 层的底层接口

`lmcache/v1/storage_backend/connector/base_connector.py`

```python
class RemoteConnector:
    async def exists(self, key: CacheEngineKey) -> bool
    async def put(self, key: CacheEngineKey, memory_obj: MemoryObj)
    async def get(self, key: CacheEngineKey) -> Optional[MemoryObj]
    async def batched_async_contains(self, lookup_id, keys, pin) -> int
```

同样是纯 key-value，没有 `req_id`。`batched_async_contains` 返回从头开始连续命中了几个 key（前缀匹配语义）。

## 2.5 PUT 路径总结

```
Adapter 层 (per-request):
  RequestTracker 维护状态 → ReqMeta 重建 slot_mapping → 逐 request 调 engine
    ↓
Engine 层: process_tokens 切 chunk 算 key (★ request 身份在这里消失)
    ↓
Engine 层: 从 CPU pinned pool 分配 MemoryObj
    ↓
Engine 层: GPU→CPU DMA (slot_mapping 定位, store_stream 上异步执行)
    ↓
Storage 层: batched_submit_put_task(keys, memory_objs) 异步写入
```

→ **KVDPU 改动点**：`req_id` 已经在 `store()` 的 kwargs 里（目前只用于 logging），只需让它穿透到 `StorageBackend.batched_submit_put_task()`，让 backend 按 request segment chain 组织存储。key 的计算方式不动（仍然 content-addressed），只是存储组织从"per-key 散落"变成"per-request segment chain"。

---

# 3. GET 路径：从 Storage 到 GPU 的完整数据流

GET 分两个阶段：**scheduler 侧协商**（决定"要不要搬、搬多少"）+ **worker 侧执行**（真正搬数据）。和 [[vLLM 存储侧接口阅读笔记 -- PUT GET Prefix#2.1 关键: load 需要先 scheduler 先协商 + worker 再执行的两阶段|vLLM 笔记中描述的 GET 两阶段]] 对应。

## 3.1 Scheduler 侧：lookup 协商

```
get_num_new_matched_tokens(request, num_computed_tokens)
  ↓
lookup_client.lookup(token_ids=request.all_token_ids, lookup_id=req_id)
  ↓
LMCacheEngine.lookup(tokens)
  ↓
process_tokens(tokens) → CacheEngineKey 列表（和 PUT 完全一样的 hash）
  ↓
storage_manager.batched_contains(keys) → 连续命中的 chunk 数
  ↓
换算成 token 数返回给 vLLM scheduler
```

### `batched_async_contains` 的调用保证

`batched_async_contains(lookup_id, keys: List[CacheEngineKey], pin)` 一次性收到整个 key 列表。两个保证：

1. **单 request**：`get_num_new_matched_tokens` 是 per-request 调用的
2. **按 prefix 顺序**：`process_tokens` 从头到尾切 chunk，`keys[0]` 一定是第一个 chunk

→ KVDPU 的实现：用 `keys[0]` 查 `HeadKeyIndex` → 进入 segment → 顺序比对后续 key → 返回连续命中数。不需要每个 key 独立做 HeadKeyIndex 查找，**顺序扫优势在此处生效**。

### lookup 的结果如何影响 PUT

lookup 返回的命中 token 数会影响后续 PUT 的 `skip_leading_tokens`。例如 lookup 命中了 1024 个 token（4 个 chunk），后续 `store()` 就会跳过前 4 个 chunk，只存新的 chunk。这是 KVDPU 实现 prefix dedup 的关键路径：旧 request 的 segment 已经有这些数据，新 request 不再重复存储。

## 3.2 Scheduler 侧：打包 connector metadata

```python
build_connector_meta(scheduler_output)
```

对每个 request 构建 `ReqMeta`（和 PUT 共用同一个数据结构）：

- `LoadSpec(vllm_cached_tokens, lmcache_cached_tokens, can_load)` — 告诉 worker 要 load 多少
- `SaveSpec(skip_leading_tokens, can_save)` — 告诉 worker 要 save 多少
- `token_ids`, `slot_mapping` — 从 `RequestTracker` 重建

打包成 `LMCacheConnectorMetadata`（含 `List[ReqMeta]`），序列化给 worker 进程。

## 3.3 Worker 侧：执行 retrieve

```python
start_load_kv(forward_context)
```

遍历 `metadata.requests`，逐 request 处理：

```python
for request in metadata.requests:
    if request.load_spec is None or not request.load_spec.can_load:
        continue

    tokens = request.token_ids[:lmcache_cached_tokens]
    slot_mapping = request.slot_mapping.to(device)

    # token_mask: vllm_cached_tokens 以前标 False（跳过 vLLM 本地已有的）
    token_mask = torch.ones(len(tokens), dtype=torch.bool)
    token_mask[:masked_token_count] = False
```

### 非 layerwise 模式

```python
ret_mask = lmcache_engine.retrieve(tokens, mask, kvcaches=kvcaches, slot_mapping=slot_mapping)
```

内部流程：
1. `process_tokens` → `CacheEngineKey` 列表
2. `storage_manager.batched_get(keys)` → 按优先级搜索各 backend → 返回 `MemoryObj` 列表（如果从 Remote 拿到，自动 write-back 到 LocalCPUBackend）
3. `gpu_connector.batched_to_gpu(memory_objs)` → CPU→GPU DMA 写入 vLLM 的 paged buffer

### layerwise 模式

```python
layerwise_retriever = lmcache_engine.retrieve_layer(tokens, mask, kvcaches=, slot_mapping=)
```

generator 模式，每次 yield 取一层 + 搬一层到 GPU。可以和 vLLM 三明治的 `wait_for_layer_load` 流水线重叠。首次进入时会触发 `process_tokens` + 从 storage 取第一层。

---

# 4. 设计分析：对 KVDPU 的意义

## 4.1 碎片化风险与承重假设

prefix caching 场景下，prefix 被增量延长（每个新 request 只多几个 chunk），会导致 segment 碎片化，每个 segment 只有少量 record，reseek 次数逼近 chunk 数，退化成 per-key 随机查找。

**承重假设**：实际 workload 中 prefix 命中主要发生在共享前缀（system prompt / template），之后各 request 独立增长（比如 coding agent：system prompt 能 match，写代码后群魔乱舞）。此假设下，第一个 request 的 segment chain 包含完整 system prompt，后续 request 一次 HeadKeyIndex 查找 + 一段长顺序扫，碎片化不严重。

**如果此假设被打破**（如大量 request 共享一个不断增长的 RAG context），需要重新评估碎片化影响，可能需要后台 compaction。

## 4.2 KVDPU 的两条 GET 路径

| 路径             | 场景                                 | 方式                                                    | 是否需要新接口               |
| -------------- | ---------------------------------- | ----------------------------------------------------- | --------------------- |
| prefix caching | 新 request，不知道谁的数据能匹配               | `batched_async_contains` → HeadKeyIndex + segment 顺序扫 | 不需要，复用现有接口            |
| PD 分离          | prefill 节点存完，decode 节点只知道 `req_id` | 直接按 `req_id` 找到 segment chain，从 head 到 tail 顺序读       | 需要新增 request-level 接口 |

## 4.3 KVDPU 在 LMCache 中的改动总结

| 层                 | 改动                                              |
| ----------------- | ----------------------------------------------- |
| Adapter 层         | 不动（已经是 per-request 的）                           |
| Engine 层          | 让 `req_id` 穿透到 StorageBackend 调用（目前只用于 logging） |
| key 计算            | 不动（仍然 content-addressed，lookup 需要）              |
| StorageBackend 接口 | `put` 加 `req_id` 参数；新增 request-level 的 GET 接口   |
| 存储组织              | 从 per-key 散落 → per-request segment chain        |
