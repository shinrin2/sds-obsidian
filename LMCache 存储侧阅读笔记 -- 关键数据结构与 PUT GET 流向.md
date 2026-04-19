---
created: 2026-04-16
tags:
  - 0🌱
  - kvdpu
  - lmcache
  - interfaces
categories:
  - "[[Evergreen]]"
projects:
  - "[[KVDPU]]"
status: draft
sources:
  - "[[LMCache 存储侧阅读笔记 -- 关键数据结构与 PUT GET 流向 (AI draft)]]"
  - "[[vLLM 存储侧接口阅读笔记 -- PUT GET Prefix]]"
  - "[[KVDPU 基本假设 -- 用REQUEST换掉完整索引]]"
related:
  - "[[KVDPU 基本假设 -- 用REQUEST换掉完整索引]]"
  - "[[vLLM 存储侧接口阅读笔记 -- PUT GET Prefix]]"
  - "[[kvdpu_request_segment_session_architecture_schema]]"
daily:
  - "[[2026-04-16]]"
---
# 0. LMCache 在整体架构中的位置

在[[vLLM 存储侧接口阅读笔记 -- PUT GET Prefix]]里面我们看到vLLM通过`connector.save_kv_layer(layer_name, kv_cache, attn_metadata)` 把 (layer_name, kv_cache, attn_metadata) 交给 connector，而LMCache就是这个connector的实现方，但是注意，LMCache 在 adapter 层（和vllm的连接层，主要作用是适配vllm提供的API）里面重建了 per-request 的 slot_mapping，但是LMCache 的 StorageBackend 并不维护 每个request_id 的 slot_mapping。

我们可以把 LMCache 分为 3层：

| 层         | 文件                   | 职责                                       | 是否和request mapping有关 |
| --------- | -------------------- | ---------------------------------------- | -------------------- |
| Adapter 层 | `vllm_v1_adapter.py` | 面向 vLLM 的接口，per-request 状态追踪与拆分          | 有关                   |
| Engine 层  | `cache_engine.py`    | 切 chunk 算 key → GPU↔CPU 搬运 → 路由到 backend | 无关                   |
| Storage 层 | `storage_backend/`   | 纯 key-value 存取                           | 无关                   |

**这三层的分界线决定了 [[KVDPU 基本假设 -- 用REQUEST换掉完整索引]] 的切入点：request 身份在哪里消失，就在哪里改。**

# req_id的最后出现

```python
# vllm_v1_adapter.py:1175: 
  self.lmcache_engine.store(
      token_ids,
      ...
      req_id=request.req_id,   # ← req_id实际上在adapter中被传给下一步了
  )
```

# 1. 核心转换：request 如何消失

- store()会调用self.token_database.process_tokens：
	``` python
	for start, end, key in self.token_database.process_tokens(
	                tokens,
	                hashes,
	                offsets,
	                mask,
	                request_configs=request_configs,
	            )
	```
	- 但是我们可以看到，process_tokens() 并没有调用req_id
	- request_configs 是 request 中对于该request的一些要求，比如：
		``` python
		  response = client.chat.completions.create(                                          
		      ...,                                                                            
		      extra_body={                                                                    
		          "kv_transfer_params": {                                                     
		              "lmcache.tag.tenant": "user_A",     # → 不同租户的 KV 隔离
		              "lmcache.tag.lora": "code_assist",   # → 不同 LoRA 种类的 KV 隔离             
		          }                                   
		      }                                                                               
		  )  
		```
		- 通过这种方式可以生成不同的key，和我们的req_id无关
- 在process_tokens()中，input是直接根据input的token进行hash计算的，只要token一样，那么hash输出就一样
	- process_tokens()中的过程：token_ids → 按 chunk_size(256) 切块 → 对每个 chunk 做 rolling prefix hash → CacheEngineKey
## 1.1 CacheEngineKey — content-addressed 的对象 ID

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
- hash 输入 = **（前一个 chunk 的 hash, 当前 chunk 的 tokens）**

**关键性质：没有 `req_id`。两个不同 request，如果 tokens 相同，生成的 key 完全一样。**

从这一步开始，数据变成了一组独立的、content-addressed 的 key-value 对。request 身份消失了，后续的 MemoryObj 分配、GPU→CPU 搬运、StorageBackend 写入，都不知道这些 chunk 属于哪个 request。

子类 `LayerCacheEngineKey` 多一个 `layer_id: int` 字段，用于 layerwise 模式下为每层生成独立的 key。

## 1.2 Content-addressed 的优劣

**优势**：prefix dedup 天然免费——相同内容 = 相同 key = storage 里只存一份

**代价**：放弃了 LBA 级别的顺序性，依赖 filesystem/Redis 等后端做 key → 物理位置 的检索。如果要跳过 filesystem 直接管 SSD，每个 key 散落在 LBA 空间，需要自建全量 key→LBA 索引。

→ 这正是我们 [[KVDPU 基本假设 -- 用REQUEST换掉完整索引|KVDPU "用 request 换掉完整索引"]] 要改变的地方。KVDPU 通过 `SEGMENT Linkedlist` 也能实现 prefix dedup：lookup 命中旧 request 的 segment → 新 request 只存新 chunk → GET session 通过 `HeadKeyIndex` reseek 跳转。


# 2. PUT 路径：从 GPU 到 Storage 的完整数据流

PUT 需要解决三个子问题：**搬什么（slot_mapping 定位）、搬到哪（CPU pinned memory）、怎么搬（DMA）**。但在搬之前，还有 adapter 层的 per-request 拆分。
## 2.0 Adapter 层：per-request 的拆分与 slot_mapping 重建

- 这一步分为4个小步骤：
	- 每个request都有一个tracker来维护状态 -> 
	- ReqMeta.from_request_tracker() 从 block_ids 重建 slot_mapping ->  
	- SaveSpec 和 skip_leading_tokens ->  
	- Worker 侧**逐 request 调 store()**，每次只处理一个 request
- 其中SaveSpec和skip_leading_tokens需要额外说一下：
	- SaveSpec中存的就是skip_leading_tokens，这让我们可以跳过已经被算出来并且存储的tokens

## 2.1 切 chunk 算 key

`ChunkedTokenDatabase.process_tokens()`（`token_database.py:338-400`）：
1. 按 `chunk_size`（默认 256）切块
2. 对每个 chunk 做 rolling prefix hash
3. 用 hash 构造 `CacheEngineKey`
4. 返回 `(start_idx, end_idx, CacheEngineKey)` 的迭代器
## 2.2 分配 CPU 侧容器（MemoryObj）

每个 chunk 对应一个 `MemoryObj`，从 **CPU pinned memory pool** 按需分配。

```python
memory_obj = self.storage_manager.allocate(
    kv_shapes, kv_dtypes, fmt=self.fmt, busy_loop=...
)
```

### 为什么是 pinned memory

GPU→CPU DMA 是硬件直接写物理地址，要求目标页不能被 OS 换出。如果 DMA 过程中目标页被 OS 换走，数据会写到错误的物理位置。所以目标内存必须是 **pinned memory**

### 预分配池子

pin 操作本身很贵——需要修改 OS 页表、锁定物理页。不能每次 `store()` 都临时 `malloc + pin`，用完再 unpin。

### 两层设计

| 层级  | 做法                                                      | 原因                   |
| --- | ------------------------------------------------------- | -------------------- |
| 物理层 | 启动时预分配 pinned memory pool（`PagedTensorMemoryAllocator`） | 避免反复 pin/unpin 的系统开销 |
| 逻辑层 | 每次 store 时从 pool 里按需分配 MemoryObj                        | 灵活应对不同大小的 chunk      |

和 vLLM GPU paged buffer **同一个思路**，只是一个在 GPU 上，一个在 CPU 上。vLLM 预分配 GPU paged buffer 的原因也类似：`cudaMalloc/cudaFree` 涉及 CPU-GPU sync 开销，不能每次 forward 都动态分配。

### MemoryObj metadata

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
    # 这个地方其实和我之前想的在disk上的pin_count 和 ref_count类似
    fmt: MemoryFormat       # KV 布局格式
```

## 2.3 GPU → CPU 搬运

```python
self.gpu_connector.batched_from_gpu(memory_objs, starts, ends, **kwargs)
# kwargs 里有 kvcaches=（GPU paged buffer）和 slot_mapping=（定位 GPU 上的数据）
```

- 用 CUDA kernel 按 `slot_mapping` 从 vLLM 的 GPU paged buffer 把 KV 拷到 `MemoryObj`
## 2.4 异步提交给 StorageBackend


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

## 2.5 PUT 路径总结

```
Adapter 层 (per-request):
  RequestTracker 维护状态 → ReqMeta 重建 slot_mapping → 逐 request 调 engine
    ↓
Engine 层: process_tokens 切 chunk 算 key (request 在这里消失)
    ↓
Engine 层: 从 CPU pinned pool 分配 MemoryObj
    ↓
Engine 层: GPU→CPU DMA
    ↓
Storage 层: batched_submit_put_task(keys, memory_objs) 异步写入
```

- **KVDPU 改动点**：`req_id` 已经在 `store()` 的 kwargs 里（目前只用于 logging），只需让它穿透到 `StorageBackend.batched_submit_put_task()`，让 backend 按 request segment chain 组织存储。key 的计算方式不动（仍然 content-addressed），只是存储组织从"per-key 散落在LBA里面变成per-request segment chain。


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

`batched_async_contains(lookup_id, keys: List[CacheEngineKey], pin)` 一次性收到整个 key 的个数，这个个数代表的key列表有2个性质：

1. **单 request**：`get_num_new_matched_tokens` 是 per-request 调用的
2. **按 prefix 顺序**：`process_tokens` 从头到尾切 chunk，`keys[0]` 一定是第一个 chunk

-  KVDPU 的实现：用 `keys[0]` 查 `HeadKeyIndex` → 进入 segment → 顺序比对后续 key → 返回连续命中数。不需要每个 key 独立做 HeadKeyIndex 查找，**顺序扫优势就在这个地方**。

### lookup 的结果会影响 PUT

lookup 返回的命中 token 数会影响后续 PUT 的 `skip_leading_tokens`。例如 lookup 命中了 1024 个 token（4 个 chunk），后续 `store()` 就会跳过前 4 个 chunk，只存新的 chunk。这是 KVDPU 实现 prefix dedup 的关键路径：旧 request 的 segment 已经有这些数据，新 request 不再重复存储。

## 3.2 Scheduler 侧：打包 connector metadata

- 打包ReqMeta， 含 LoadSpec / SaveSpec，发送给 worker
	- LoadSpec中会告诉vLLM我们的存储侧有多少tokens
	- SaveSpec会记录这个request在storage有多少token，然后更新一次request的数据库，这样下次PUT就会跳过已经被PUT的部分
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

    # token_mask: 对已经cache了的tokens标 False（跳过本地已有的）
    token_mask = torch.ones(len(tokens), dtype=torch.bool)
    token_mask[:masked_token_count] = False
```
### layerwise retrieve

```python
layerwise_retriever = lmcache_engine.retrieve_layer(tokens, mask, kvcaches=, slot_mapping=)
```

### layerwise 模式下 KVDPU 的 session 问题

layerwise 模式下，同一个 request 的读取被按层拆开：先读 layer 0 的所有 chunk，再读 layer 1 的所有 chunk... 而且中间可能被别的 request 的读打断。

问题在于：KVDPU 的 segment chain 里数据是按写入顺序排列的（layer-major：`[c0_L0, c1_L0, c0_L1, c1_L1, ...]`），`HeadKeyIndex` 只索引 segment 首 key（`c0_L0`）。读完 layer 0 之后，layer 1 的数据（`c0_L1`）在 segment 中间，HeadKeyIndex 查不到。

**如果不保持 cursor 状态，回来读 layer 1 时就找不到数据**

这正是 [[kvdpu_request_segment_session_architecture_schema|schema]] 中 `GetSessionV2` 存在的原因：

```c
typedef struct {
    uint64_t get_req_id;        // 每个 reader 独立的 session id
    uint32_t cur_seg_id;        // 当前 segment
    uint16_t cur_record_idx;    // 当前 record 位置（cursor）
    ...
} GetSessionV2;
```

**解法：用 `lookup_id` 做 session key。** LMCache 的 `batched_get_non_blocking` 已经有 `lookup_id` 参数（目前传的是 `"fake_lookup_id"`），只需改成真正的 session id：

```
LMCache 侧                            DPU 侧
──────────────────                     ──────────────────
batched_get_non_blocking               GetSessionV2
  lookup_id = "session_xxx"      →      get_req_id = "session_xxx"
  keys = [c0_L1, c1_L1]         →      从 cursor 继续扫，比对 key
  返回 MemoryObj 列表             ←      返回数据，cursor 推进到下一个位置
```

### 多 session 并发读同一个 request

多个 GPU server 可能同时读同一个 request 的 segment chain（比如热门 system prompt 的 prefix caching）：

```
GetSessionV2 (session_1): cur_record_idx=2    ← GPU server 1 扫到 layer 1
GetSessionV2 (session_2): cur_record_idx=6    ← GPU server 2 扫到 layer 3
GetSessionV2 (session_3): cur_record_idx=0    ← GPU server 3 刚开始
```

三个 session 各有独立 cursor，读同一条 chain，互不干扰。

**关键约束：`lookup_id` 对每个 session 必须唯一（不是对每个 request 唯一，而是对每个"读取会话"唯一）。** 不同 GPU server 对同一个 request 发起的 lookup 是不同的 session，需要不同的 `lookup_id`。

# 4. 设计分析：对 KVDPU 的意义

## 4.1 碎片化风险与承重假设

prefix caching 场景下，prefix 被增量延长（每个新 request 只多几个 chunk），会导致 segment 碎片化，每个 segment 只有少量 record，reseek 次数逼近 chunk 数，退化成 per-key 随机查找。

**任务假设**：实际 workload 中 prefix 命中主要发生在共享前缀（system prompt / template），之后各 request 独立增长（比如 coding agent：system prompt 能 match，写代码后每个人写的不一样）。此假设下，第一个 request 的 segment chain 包含完整 system prompt，后续 request 一次 HeadKeyIndex 查找 + 一段长顺序扫，碎片化不严重。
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

### req_id 透传的具体改动

`req_id` 目前在 `store()` 里被取出但只用于 logging，断裂在 `storage_manager.batched_put()` 调用处。要让它穿透到 StorageBackend，需要改 3 个现有文件的函数签名（加 `req_id=None` 默认参数）：

```
① cache_engine.py: store() / store_layer()
   self.storage_manager.batched_put(keys, memory_objs, ..., req_id=req_id)

② storage_manager.py: batched_put()
   def batched_put(self, keys, memory_objs, ..., req_id=None):
       backend.batched_submit_put_task(ks, objs, ..., req_id=req_id)

③ abstract_backend.py: StorageBackendInterface
   def batched_submit_put_task(self, keys, objs, ..., req_id=None):

④ KVDPUBackend（新实现）
   def batched_submit_put_task(self, keys, objs, ..., req_id=None):
       # 用 req_id 做 OPEN_PUT_REQ → PREPARE_APPEND → COMMIT_APPEND
```

不破坏现有 backend（Redis、FS 等不用 `req_id`，默认值 `None` 即可）。

GET 侧：`lookup` 路径已有 `lookup_id`（就是 `req_id`）一路传到 `batched_async_contains`，不需要改。`retrieve` 路径的改法和 `store` 对称。

注意 `req_id` 和 `request_configs` 是两个不同的东西：
- `req_id`：vLLM 的 request identifier，目前只用于 logging，**不参与 key 生成**
- `request_configs`：request 的 `lmcache.tag.*` 参数，**参与 CacheEngineKey 的 hash 和比较**，用于租户隔离 / LoRA 隔离等
