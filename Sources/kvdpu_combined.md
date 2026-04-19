# 目录 {#目录}

1. [全流程对比](#全流程对比)
2. [vLLM 存储侧接口阅读笔记](#vllm-存储侧接口阅读笔记)
3. [LMCache 存储侧阅读笔记](#lmcache-存储侧阅读笔记)
4. [KVDPU V1 API Schema](#kvdpu-v1-api-schema)
5. [KVDPU V1 API 实例](#kvdpu-v1-api-实例)
6. [KVDPU 基本假设](#kvdpu-基本假设)

---


\hfill [↑ 回到目录](#目录){.toc-back}

---

# 全流程对比


\hfill [↑ 回到目录](#目录){.toc-back}

---

# KVDPU 全流程对比：vLLM + LMCache（传统）vs KVDPU

---

## 场景设定

```
模型：Llama-3.1-8B, 32 layers
chunk_size = 256 tokens, chunk_data_size = 1MB (per-layer)
segment_size = 1GB, max_records = 1024

Request A：100 chunks（25600 tokens），全新，无缓存
Request B：150 chunks（38400 tokens），前 100 个 chunk 和 A 共享 prefix（同一个 system prompt）
```

---

## 第一幕：Request A 的 PUT

Request A 是第一个请求，prefill 完成后要把 KV cache 存下来。

### Step 1: vLLM 的PUT相关步骤：wait_for_layer_load -> model.execute -> save_layer

| 阶段                   | 行为                                                                                  | 详见                                                                                             |
| -------------------- | ----------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------- |
| vLLM attention 每层计算完 | 调用 `connector.save_kv_layer(layer_name, kv_cache, attn_metadata)`                   | [vLLM 存储侧接口阅读笔记 -- PUT GET Prefix#1.1 关键: vLLM 并不会主动声明"我现在要驱逐这个 REQ",而是逐渐把新产生的 KVCache 驱逐出去](#11-关键-vllm-并不会主动声明我现在要驱逐这个-req而是逐渐把新产生的-kvcache-驱逐出去) |
| 传给 connector 的三样东西   | `layer_name`（层 ID）、`kv_cache`（整层 GPU tensor）、`attn_metadata`（含 flat `slot_mapping`） | [vLLM 存储侧接口阅读笔记 -- PUT GET Prefix#1.1.1 喂给 connector 的三个关键数据结构](#111-喂给-connector-的三个关键数据结构)                              |

**两边一样**：vLLM 侧的行为不变，KVDPU 不改 vLLM。

### Step 2: LMCache adapter 层拆分

| 阶段 | 行为 | 详见 |
|---|---|---|
| 重建 slot_mapping | LMCache **不用** vLLM 的 flat `slot_mapping`，而是从 `RequestTracker.allocated_block_ids` 自己重建 per-request 的 `slot_mapping` | [LMCache 存储侧阅读笔记 -- 关键数据结构与 PUT GET 流向#2.0 Adapter 层：per-request 的拆分与 slot_mapping 重建](#20-adapter-层per-request-的拆分与-slot_mapping-重建) |
| 逐 request 调 engine | `for request in metadata.requests: lmcache_engine.store(token_ids, slot_mapping, req_id=...)` | [LMCache 存储侧阅读笔记 -- 关键数据结构与 PUT GET 流向#req_id的最后出现](#req_id的最后出现) |

**两边一样**：adapter 层不改。`req_id` 已经在 kwargs 里传给了 engine。

### Step 3: engine 层处理

| 阶段 | 传统 LMCache | KVDPU | 详见 |
|---|---|---|---|
| 切 chunk 算 key | `process_tokens` → 100 个 `CacheEngineKey`，每个含 `chunk_hash`（rolling prefix hash）。**request 身份在这里消失。** | **完全一样。** key 计算不动，仍然 content-addressed。 | [LMCache 存储侧阅读笔记 -- 关键数据结构与 PUT GET 流向#1. 核心转换：request 如何消失](#1-核心转换request-如何消失) |
| 分配 CPU 容器 | 从 CPU pinned memory pool 按需分配 100 个 `MemoryObj` | **完全一样。** | [LMCache 存储侧阅读笔记 -- 关键数据结构与 PUT GET 流向#2.2 分配 CPU 侧容器（MemoryObj）](#22-分配-cpu-侧容器memoryobj) |
| GPU→CPU 搬运 | `gpu_connector.batched_from_gpu()`，按 `slot_mapping` 从 GPU paged buffer DMA 到 `MemoryObj` | **完全一样。** | [LMCache 存储侧阅读笔记 -- 关键数据结构与 PUT GET 流向#2.3 GPU → CPU 搬运](#23-gpu-cpu-搬运) |
| 提交给 storage | `storage_manager.batched_put(keys, objs)` | `storage_manager.batched_put(keys, objs, req_id="A")` ← **多传一个 `req_id`** | [LMCache 存储侧阅读笔记 -- 关键数据结构与 PUT GET 流向#4.3 KVDPU 在 LMCache 中的改动总结](#43-kvdpu-在-lmcache-中的改动总结) |

### Step 4: storage 层写入 — **核心差异**

| | 传统 LMCache（如 Redis/FS） | KVDPU |
|---|---|---|
| 数据组织 | 100 个独立的 key-value 对，散落在 Redis/文件系统中 | 100 条 record 追加到 Request A 的 **segment chain**（seg0） |
| 索引 | 每个 key 在后端有独立的索引（Redis hash table / filesystem inode） | 只有 1 条 HeadKeyIndex 记录：`hA0 → seg0` |
| 物理布局 | key 散落，物理位置由后端决定 | 100MB 连续存储在 `seg0` 的 `[0, 100MB)` 偏移处 |
| 接口 | `put(key, obj)` × 100（独立调用） | `append_records("A", [100 条 record])` |
| 详见 | [LMCache 存储侧阅读笔记 -- 关键数据结构与 PUT GET 流向#2.4 异步提交给 StorageBackend](#24-异步提交给-storagebackend) | [KVDPU V1 Simulator API Schema#3.1 PUT 路径](#31-put-路径)、[KVDPU V1 Simulator API 实例#例 1：基本 PUT — 一个 request 写 100 个 chunk](#例-1基本-put-一个-request-写-100-个-chunk) |

---

## 第二幕：Request B 的 lookup（prefix caching 协商）

Request B 来了，前 100 个 chunk 和 A 共享 prefix。scheduler 需要问存储侧"你有多少数据能给 B"。

### Step 5: scheduler 侧 lookup

| 阶段 | 传统 LMCache | KVDPU |
|---|---|---|
| 调用 | `get_num_new_matched_tokens(request_B, 0)` | **一样** |
| hash 计算 | `process_tokens` → 150 个 `CacheEngineKey`。前 100 个的 hash 和 A 完全相同（content-addressed） | **一样**（key 计算不动） |
| 查存在性 | `batched_async_contains(keys)` → 后端逐 key 查 hash table / 文件是否存在 → 命中前 100 个 → 返回 100 | `batched_async_contains(keys)` → `keys[0]` 查 HeadKeyIndex → 命中 seg0 → **顺序扫 seg0 比对** 100 个 key → 全部匹配 → 返回 100 |
| 索引查找次数 | **100 次**（每个 key 查一次后端索引） | **1 次** HeadKeyIndex 查找 + **100 次**顺序比对（不需要索引，只需 memcmp） |
| 结果 | `num_external_hit_tokens = 25600`（100 chunks × 256 tokens） | **一样** |
| 详见 | [LMCache 存储侧阅读笔记 -- 关键数据结构与 PUT GET 流向#3.1 Scheduler 侧：lookup 协商](#31-scheduler-侧lookup-协商) | [KVDPU V1 Simulator API Schema#3.2 GET 路径 — lookup（prefix caching）](#32-get-路径-lookupprefix-caching)、[KVDPU V1 Simulator API 实例#例 3：prefix caching lookup — 新 request 匹配旧 request 的前缀](#例-3prefix-caching-lookup-新-request-匹配旧-request-的前缀) |

### Step 6: skip_leading_tokens 的效果

| 阶段 | 行为 | 详见 |
|---|---|---|
| SaveSpec 设置 | `RequestTracker.num_saved_tokens = 25600`（lookup 命中的 token 数当作"已存过"） → `skip_leading_tokens = 25600` | [LMCache 存储侧阅读笔记 -- 关键数据结构与 PUT GET 流向#lookup 的结果会影响 PUT](#lookup-的结果会影响-put) |
| B 的 PUT | `store()` 只存 chunk 100~149（50 个新 chunk），跳过前 100 个（和 A 共享的 prefix） | [KVDPU V1 Simulator API 实例#例 6：prefix caching + PUT（skip_leading_tokens 的效果）](#例-6prefix-caching-putskip_leading_tokens-的效果) |

|              | 传统 LMCache                           | KVDPU                                                   |
| ------------ | ------------------------------------ | ------------------------------------------------------- |
| B 存了什么       | 50 个独立 key-value 对                   | 50 条 record 追加到 B 的 segment chain（seg3），首 key 是 `hC100` |
| HeadKeyIndex | N/A（无此概念）                            | 新增 `hC100 → seg3`                                       |
| prefix dedup | 天然去重（content-addressed，A 的数据 B 不重复存） | 一样天然去重（`skip_leading_tokens` + segment 分离）              |
| 详见           | —                                    | [KVDPU 基本假设 -- 用REQUEST换掉完整索引#KVDPU 能多假设了一件事：Request](#kvdpu-能多假设了一件事request) |

---

## 第三幕：Request B 的 GET（layerwise retrieve）

scheduler 决定让 B 从 LMCache 加载 prefix 的 KV cache 到 GPU。

### Step 7: scheduler 打包 metadata

| 阶段          | 行为                                                                           | 详见                                                                              |
| ----------- | ---------------------------------------------------------------------------- | ------------------------------------------------------------------------------- |
| 构建 LoadSpec | `LoadSpec(vllm_cached_tokens=0, lmcache_cached_tokens=25600, can_load=True)` | [LMCache 存储侧阅读笔记 -- 关键数据结构与 PUT GET 流向#3.2 Scheduler 侧：打包 connector metadata](#32-scheduler-侧打包-connector-metadata) |
| 序列化给 worker | `ReqMeta(req_id="B", token_ids, slot_mapping, load_spec, save_spec)`         | 同上                                                                              |

**两边一样**。

### Step 8: worker 执行 retrieve（layerwise）

| 阶段 | 传统 LMCache | KVDPU |
|---|---|---|
| 第一层 (L0) | `batched_get_non_blocking("fake_id", [hA0_L0, ..., hA99_L0])` → 后端逐 key 查 → 返回 100 个 MemoryObj | `batched_get_non_blocking("session_B", [hA0_L0, ..., hA99_L0])` → HeadKeyIndex 查 `hA0_L0` → 进入 seg0 → **顺序扫 100 条** → 建立 session cursor=100 |
| 中间被打断 | 无状态，每次独立查 | **session cursor 保持在 record 100** |
| 第二层 (L1) | `batched_get_non_blocking("fake_id", [hA0_L1, ..., hA99_L1])` → 又逐 key 查 100 次 | `batched_get_non_blocking("session_B", [hA0_L1, ..., hA99_L1])` → 同一个 session → **从 cursor=100 继续扫**，不查 HeadKeyIndex |
| 32 层总计 | 32 × 100 = **3200 次**独立 key 查找 | **1 次** HeadKeyIndex 查找 + 32 × 100 = **3200 次**顺序 memcmp（但无索引查找开销） |
| `lookup_id` | `"fake_lookup_id"`（每层一样但后端不用它） | 改成 `"session_B"`（KVDPU 后端用它找回 session cursor） |
| 详见 | [LMCache 存储侧阅读笔记 -- 关键数据结构与 PUT GET 流向#layerwise retrieve](#layerwise-retrieve) | [LMCache 存储侧阅读笔记 -- 关键数据结构与 PUT GET 流向#layerwise 模式下 KVDPU 的 session 问题](#layerwise-模式下-kvdpu-的-session-问题)、[KVDPU V1 Simulator API 实例#例 4：session-based GET — layerwise 模式](#例-4session-based-get-layerwise-模式) |

### Step 9: CPU→GPU 搬运

| 阶段 | 行为 | 详见 |
|---|---|---|
| 每层 | `gpu_connector.batched_to_gpu(memory_objs)` → 按 `slot_mapping` 写入 GPU paged buffer | [LMCache 存储侧阅读笔记 -- 关键数据结构与 PUT GET 流向#2.3 GPU → CPU 搬运](#23-gpu-cpu-搬运)（反方向） |

**两边一样。** KVDPU 只改了 storage 层的数据组织，GPU↔CPU 搬运不变。

---

## 总结对比

| 维度 | 传统 LMCache | KVDPU | 详见 |
|---|---|---|---|
| **存储组织** | per-key 散落（content-addressed key-value store） | per-request segment chain | [KVDPU 基本假设 -- 用REQUEST换掉完整索引](#kvdpu-基本假设) |
| **索引** | 全量索引（每个 key 独立索引条目） | 稀疏索引（HeadKeyIndex 只索引 segment 首 key） | [KVDPU V1 Simulator API Schema#2.5 HeadKeyIndex](#25-headkeyindex) |
| **PUT 路径** | `put(key, obj)` × N 次独立调用 | `append_records(req_id, records)` 顺序追加 | [KVDPU V1 Simulator API Schema#3.1 PUT 路径](#31-put-路径) |
| **lookup** | 逐 key 查后端索引 | HeadKeyIndex O(1) + 顺序 memcmp | [KVDPU V1 Simulator API Schema#3.2 GET 路径 — lookup（prefix caching）](#32-get-路径-lookupprefix-caching) |
| **layerwise GET** | 每层每 key 独立查（无状态） | session cursor 跨层保持（有状态） | [LMCache 存储侧阅读笔记 -- 关键数据结构与 PUT GET 流向#layerwise 模式下 KVDPU 的 session 问题](#layerwise-模式下-kvdpu-的-session-问题) |
| **prefix dedup** | content-addressed 天然免费 | `skip_leading_tokens` + `SEG_SEALED` 留存 | [KVDPU V1 Simulator API 实例#例 6：prefix caching + PUT（skip_leading_tokens 的效果）](#例-6prefix-caching-putskip_leading_tokens-的效果) |
| **物理顺序性** | 无保证（依赖 filesystem） | segment 内物理连续 | [KVDPU 基本假设 -- 用REQUEST换掉完整索引#KVDPU 机制](#kvdpu-机制) |
| **key 计算** | content-addressed rolling prefix hash | **不变** | [LMCache 存储侧阅读笔记 -- 关键数据结构与 PUT GET 流向#1.1 CacheEngineKey — content-addressed 的对象 ID](#11-cacheenginekey-content-addressed-的对象-id) |
| **vLLM 侧改动** | — | **无** | — |
| **LMCache adapter 改动** | — | **无** | — |
| **LMCache engine 改动** | — | `req_id` 穿透到 StorageBackend；`fake_lookup_id` 改为真正的 session_id | [LMCache 存储侧阅读笔记 -- 关键数据结构与 PUT GET 流向#req_id 透传的具体改动](#req_id-透传的具体改动) |
| **承重假设** | 无特殊假设 | prefix 命中主要在共享前缀（system prompt），之后各 request 独立增长 | [LMCache 存储侧阅读笔记 -- 关键数据结构与 PUT GET 流向#4.1 碎片化风险与承重假设](#41-碎片化风险与承重假设) |


\newpage


\hfill [↑ 回到目录](#目录){.toc-back}

---

# vLLM 存储侧接口阅读笔记


\hfill [↑ 回到目录](#目录){.toc-back}

---

# 1. Q1 — vLLM 如何向存储 Connector(如LMCache) 写 KVCache? PUT

## 1.1 关键: vLLM 并不会主动声明"我现在要驱逐这个 REQ",而是逐渐把新产生的 KVCache 驱逐出去

vLLM 里没有"请驱逐 request X 的 KV"这样一条命令。它的做法是:**每算完一层 attention,就顺手把这一层在本 forward step 里新写出来的 KV 交给 connector**。驱逐动作不是 request 生命周期结束时的一个集中事件,而是 **沿着 forward pass 的层循环流出去的**。

具体机制是把每一层 attention 的 compute 用 `wait_for_layer_load → compute → save_kv_layer` 包起来(装饰器在 `vllm/model_executor/layers/attention/kv_transfer_utils.py:14`)。之所以要分三段而不是"整个 forward 结束后再整批 save",是因为这样才能让 **layer i 的 save 和 layer i+1 的 compute 在 GPU 上重叠**——KV 拷贝不占用 forward 的关键路径。

``` python
	# Wait for KV layer on entry
	connector.wait_for_layer_load(layer_name)
	# Execute the function(model execution)
	result = func(*args, **kwargs)
	# Save KV cache layer on exit
	connector.save_kv_layer(layer_name, kv_cache, attn_metadata) # save到connector，这一步需要connector自己实现
```

### 1.1.1 喂给 connector 的三个关键数据结构

每次三明治的 save 段,connector 被调用的形式都是:

```
connector.save_kv_layer(layer_name, kv_cache, attn_metadata)
```

其中 `attn_metadata` 里对 connector 真正有意义的只有一个字段:`slot_mapping`。所以 connector 实际拿到的信息是三样:

- **`layer_name`** —— 一个字符串
- **`kv_cache`** —— 一个巨大的 tensor
- **`slot_mapping`** —— 一个一维 int64 tensor

---

#### (1) `layer_name` —— 模型层的unique_id

**是什么**. 一个全局唯一的字符串,例如 `"model.layers.0.self_attn.attn"`、`"model.layers.15.self_attn.attn"`。Llama-3.1-8B 的 32 个 attention 层对应 32 个这样的字符串,**在 `Attention.__init__` 时固定,整个进程生命周期不变**。

**为什么必须存在**. connector 背后可能挂着任意后端(LMCache / NIXL / KVDPU),它必须能回答最基本的问题: 即这份 kvcache 属于第几层

- "我刚才收到的这份 KV 属于第几层?"(save 时)
- "我现在要把数据写进哪一层的 paged buffer?"(load 时)

---

#### (2) `kv_cache` tensor —— 整个一层的 kvcache 在 GPU上的对象

1. 一层有一个1GB的pool： (2, num_blocks, block_size, **num_kv_heads, head_size**) ->  num_blocks x block_size= token_cnt=1000 -> 3/1000

**是什么**. 一个形状为 `(2, num_blocks, block_size, num_kv_heads, head_size)` 的 tensor(FlashAttention 后端)。各维含义:

- `2` —— K / V 两份
- `num_blocks` —— **GPU 上整张 paged buffer 的所有 block**,数量在启动时根据显存计算好
- `block_size` —— 每个 block 里的 slot 数,默认 16
- 后两维是 head 维度

**！注意**：这个kv_cache tensor本质上就代表一大块GPU的memory，而且是GPU预先分配好的，而且每一层都有一个这个kv_cache tensor，且对于uniform模型（即每层都是标准的self-attention算法）每层的大小相等（比如分配给KVCache 32GB，那么每层就有1GB的memory）

这个kv_cache tensor本质上就是 $num\_blocks \times block\_size$ 个token 的 kvcache 的 torch.tensor

**怎么工作**. `kv_cache` 这个 view 是在 `Attention` 层构造时就绑定好了的(每一层有自己的 paged buffer 切片), 我们存kvcache的时候根据 `layer_name` 从 `forward_context` 取出来,再作为 `save_kv_layer` 的第 2 个参数传给 connector。**connector 拿到 view 之后读哪些位置,由下面的 `slot_mapping` 指定。**

---

#### (3) `slot_mapping` —— kv_cache的index表

**这三个数据结构里最关键的一个,因为它是 (2) 能成立的前提。**

**是什么**. 
- 在计算阶段，每个request都有一个slot_mapping用来 index 这个request对应的kvcache在GPU的 kv_cache这个tensor 的哪个位置，比如：
	```
	Request A (block #7):  [112, 113, 114, 115, 116]
	Request B (block #12): [192, 193, 194, 195, 196, 197, 198]
	Request C (block #3):  [ 48,  49,  50,  51,  52,  53]
	```
- 在存储阶段，slot_mapping被压成了一个一个一维数组，但是含义不变，slot_mapping\[i] 用来表示在kv_cache所占用的这一段 GPU Memory 中第i个位置上的kvcache，但是变成了一维数组：
	```
	slot_mapping = torch.tensor([
      112, 113, 114, 115, 116,        # req A 的 5 个
      192, 193, 194, 195, 196, 197, 198,   # req B 的 7 个
      48, 49, 50, 51, 52, 53,         # req C 的 6 个
	  ], dtype=torch.int64)   # shape = (18,)  ← 18 = 5 + 7 + 6 = total_num_scheduled_tokens
	```

这个一维数组用于在存储层重建每个 request 的在 kv_cache中间的位置 index，方便存储层 connector(LMCache) 根据 index 重建每个 request 的对应kvcache

#### (4) attn_metadata
| 字段                | 用途                                                                                    |
| ----------------- | ------------------------------------------------------------------------------------- |
| `slot_mapping`    | “本 step 新写了哪些全局 slot”——flat，不分 request                                                |
| `query_start_loc` | `[0, 5, 12, 18]` —— 本 step 每个 request 在这 18 个 token 里的起止。这就是你说的 `start_idx / end_idx` |
| `seq_lens`        | 每个 request 当前的总 token 数（包括历史）                                                         |
| `block_table`     | 每个 request 的 block 列表 —— 可以回溯这个 request 所有历史 KV 在 paged buffer 的位置                    |

## 1.2 总结

`connector.save_kv_layer(layer_name, kv_cache, attn_metadata) # save到connector，这一步需要connector自己实现`

这一步本质上就是把 `kv_cache` 数据，这个 `kv_cache` 数据对应的模型和层（layer_name） 和有关于如何重建 request-based 的 metadata 交给存储 connector，让存储 connector 创建 kvcache 的数据库

---


\hfill [↑ 回到目录](#目录){.toc-back}

---

# 2. Q2 — vLLM 如何从存储 Connector(如LMCache) 里把 KV 读回来?

## 2.1 关键: load 需要先 scheduler 先协商 + worker 再执行的两阶段

1. connector 手头到底有多少 token 能给(决定要分配多少 GPU block)
2. GPU 上到底分配了哪些 block 作为目标(connector 才知道要写去哪)
3. 任务清单跨进程传给 worker(scheduler 进程和 worker 进程是两个不同的进程,v1 multiprocess)

这三步全部 **在 scheduler 侧完成**, forward 开始前已经确定。Forward 里 worker 侧 connector 只做两件事:执行 DMA + 等 DMA 完成。整条 load 路径的骨架:

```python

\hfill [↑ 回到目录](#目录){.toc-back}

---

# ============ Scheduler 侧(调度 prefill 时)============


\hfill [↑ 回到目录](#目录){.toc-back}

---

# ① 协商: "connector能给多少tpken?"
n_extra, async_flag = connector.get_num_new_matched_tokens(request, num_computed_tokens)

\hfill [↑ 回到目录](#目录){.toc-back}

---

# connector 答: "在GPU本地命中 num_computed_tokens 之外, connector还能再给 n_extra 个 token"


\hfill [↑ 回到目录](#目录){.toc-back}

---

# ② 分配 GPU 目标 block, 告诉 connector "写到这里"
blocks = scheduler.allocate_slots(request, ...)
connector.update_state_after_alloc(request, blocks, n_extra)


\hfill [↑ 回到目录](#目录){.toc-back}

---

# ③ 打包任务单, 跨进程发给 worker
meta = connector.build_connector_meta(scheduler_output)

\hfill [↑ 回到目录](#目录){.toc-back}

---

# connector 把本 step 所有 load 任务打包成自定义格式对象,

\hfill [↑ 回到目录](#目录){.toc-back}

---

# vLLM 把它塞进 SchedulerOutput 序列化后发给 worker


\hfill [↑ 回到目录](#目录){.toc-back}

---

# ============ Worker 侧(forward pass 里)============


\hfill [↑ 回到目录](#目录){.toc-back}

---

# ④ forward 入口: 一次 kickoff 整批 DMA
connector.start_load_kv(forward_context)


\hfill [↑ 回到目录](#目录){.toc-back}

---

# 每一层 attention 入口:
connector.wait_for_layer_load(layer_name)   # ⑤ barrier: 等这一层的目标 slot 写完
result = func(*args, **kwargs)              # ⑥ 这一层 compute(能用 loaded KV)

\hfill [↑ 回到目录](#目录){.toc-back}

---

# ⑦ 接着 save 路径的 save_kv_layer(...)(见 §1 的三明治)
```

**注意一个容易误解的点**:`wait_for_layer_load` 只是 barrier,**本身不触发任何 DMA**。"要搬什么" 在 ①②③ 就已经定好了,`start_load_kv` 在 ④ 一次性 kickoff,⑤ 只负责等待。没命中的 request 这一步根本不参与 load; 命中哪几个 request、命中多少 token,全部在 scheduler 协商阶段精确算好。

### 2.1.1 load 路径上的三个关键数据结构

这三个数据结构都出现在 **scheduler 侧协商阶段**,分别对应 ①②③ 三步。Worker 侧的执行部分在 §2.1.2 单独讲。

- **`num_computed_tokens`
- **`KVCacheBlocks`** —— scheduler 分给 connector 的 GPU 写入目标
- **`KVConnectorMetadata`** —— connector 自己设计的跨进程任务metadata

---

#### (1) `num_computed_tokens`

**是什么**. `get_num_new_matched_tokens(request, num_computed_tokens)`
  - 关键：返回connector **额外** 还能给的 token 数

- **这一步 connector 不搬数据**,只回答一个 token 数。真正的 DMA 要等到 worker 侧 `start_load_kv`。

---

#### (2) `KVCacheBlocks` —— scheduler 分给 connector 的 GPU 写入目标

load 要解决一个 save **不需要**解决的问题:**connector 要把 KV 写到 GPU 的哪些物理 block**。save 路径里 vLLM 自己是写入方,位置就隐含在 `kv_cache` view 里; load 路径里 connector 是写入方,必须告诉connector写入位置。而 GPU 物理 block 的分配权 **只在 scheduler 手里**，这个参数就是告诉connector如何写入

---

#### (3) `KVConnectorMetadata` —— connector 自己设计的跨进程任务metadata

vLLM让用户自己来定义下一步start_load()需要的metadata，对于我们可能就是segment_id + 目标的block_id，需要我们自己实现的start_load()来搬运数据用
- start_load()是vLLM提供的一个API

---

### 2.1.2 Worker 侧执行:start_load_kv 触发 + 每层 wait 等待

worker 侧 connector 在 `bind_connector_metadata` 的时候已经拿到了metadata,执行时不需要 vLLM 再额外喂它东西。



\hfill [↑ 回到目录](#目录){.toc-back}

---

# 设计决策

- 我们的index存在什么地方？
	- 我的想法：存在卡侧，因为这样可以节省主机DRAM的量，也方便我们的搜索 & 比对；缺点是可能需要走PCIe
- 2条路：
	- 1条走prefix-caching（我们的老方法，需要比对，等等）
	- 1条走request_id(PD分离)，（直接根据request的SEGMENT Linkedlist返回）


\newpage


\hfill [↑ 回到目录](#目录){.toc-back}

---

# LMCache 存储侧阅读笔记


\hfill [↑ 回到目录](#目录){.toc-back}

---

# 0. LMCache 在整体架构中的位置

在[vLLM 存储侧接口阅读笔记 -- PUT GET Prefix](#vllm-存储侧接口阅读笔记)里面我们看到vLLM通过`connector.save_kv_layer(layer_name, kv_cache, attn_metadata)` 把 (layer_name, kv_cache, attn_metadata) 交给 connector，而LMCache就是这个connector的实现方，但是注意，LMCache 在 adapter 层（和vllm的连接层，主要作用是适配vllm提供的API）里面重建了 per-request 的 slot_mapping，但是LMCache 的 StorageBackend 并不维护 每个request_id 的 slot_mapping。

我们可以把 LMCache 分为 3层：

| 层         | 文件                   | 职责                                       | 是否和request mapping有关 |
| --------- | -------------------- | ---------------------------------------- | -------------------- |
| Adapter 层 | `vllm_v1_adapter.py` | 面向 vLLM 的接口，per-request 状态追踪与拆分          | 有关                   |
| Engine 层  | `cache_engine.py`    | 切 chunk 算 key → GPU↔CPU 搬运 → 路由到 backend | 无关                   |
| Storage 层 | `storage_backend/`   | 纯 key-value 存取                           | 无关                   |

**这三层的分界线决定了 [KVDPU 基本假设 -- 用REQUEST换掉完整索引](#kvdpu-基本假设) 的切入点：request 身份在哪里消失，就在哪里改。**


\hfill [↑ 回到目录](#目录){.toc-back}

---

# req_id的最后出现

```python

\hfill [↑ 回到目录](#目录){.toc-back}

---

# vllm_v1_adapter.py:1175: 
  self.lmcache_engine.store(
      token_ids,
      ...
      req_id=request.req_id,   # ← req_id实际上在adapter中被传给下一步了
  )
```


\hfill [↑ 回到目录](#目录){.toc-back}

---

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

→ 这正是我们 [KVDPU "用 request 换掉完整索引"](#kvdpu-基本假设) 要改变的地方。KVDPU 通过 `SEGMENT Linkedlist` 也能实现 prefix dedup：lookup 命中旧 request 的 segment → 新 request 只存新 chunk → GET session 通过 `HeadKeyIndex` reseek 跳转。



\hfill [↑ 回到目录](#目录){.toc-back}

---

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

\hfill [↑ 回到目录](#目录){.toc-back}

---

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



\hfill [↑ 回到目录](#目录){.toc-back}

---

# 3. GET 路径：从 Storage 到 GPU 的完整数据流

GET 分两个阶段：**scheduler 侧协商**（决定"要不要搬、搬多少"）+ **worker 侧执行**（真正搬数据）。和 [vLLM 笔记中描述的 GET 两阶段](#21-关键-load-需要先-scheduler-先协商-worker-再执行的两阶段) 对应。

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

这正是 **schema** 中 `GetSessionV2` 存在的原因：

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


\hfill [↑ 回到目录](#目录){.toc-back}

---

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


\newpage


\hfill [↑ 回到目录](#目录){.toc-back}

---

# KVDPU V1 API Schema


\hfill [↑ 回到目录](#目录){.toc-back}

---

# KVDPU V1 Simulator — 精简 API Schema

> 本文档是 **kvdpu_request_segment_session_architecture_schema** 的 V1 精简版。
> 只保留 PUT / GET / lookup 核心路径，砍掉 DEL、GC、prefix caching 驱逐、事务回滚、merge window 等。
> 目标是作为 simulator 的实现规格，可以用在 KVDPU 基础上在 SSD 跑通 PUT/GET 全流程。

---


\hfill [↑ 回到目录](#目录){.toc-back}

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


\hfill [↑ 回到目录](#目录){.toc-back}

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


\hfill [↑ 回到目录](#目录){.toc-back}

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


\hfill [↑ 回到目录](#目录){.toc-back}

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


\hfill [↑ 回到目录](#目录){.toc-back}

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


\hfill [↑ 回到目录](#目录){.toc-back}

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


\newpage


\hfill [↑ 回到目录](#目录){.toc-back}

---

# KVDPU V1 API 实例


\hfill [↑ 回到目录](#目录){.toc-back}

---

# KVDPU V1 Simulator — API 使用实例

假设：
- `chunk_size = 256 tokens`，`chunk_data_size = 1MB`
- `segment_size = 1GB`，`max_records = 1024`（每个 segment 最多 1024 条 record）
- chunk_hash 用简写表示：Request A 的 chunk hash 为 `hA0, hA1, ...`，Request B 的为 `hB0, hB1, ...`
- 两个 request 如果 token 内容不同，hash 就不同（content-addressed）
- 两个 request 如果共享 prefix，共享部分的 hash 相同（如 Request C 和 A 共享前缀，则 C 的前几个 hash 和 A 一样）

---


\hfill [↑ 回到目录](#目录){.toc-back}

---

# 例 1：基本 PUT — 一个 request 写 100 个 chunk

**场景**：Request A 有 25600 tokens（100 chunks × 256 tokens），单层模式。

**对应 LMCache 调用**：
```python

\hfill [↑ 回到目录](#目录){.toc-back}

---

# vllm_v1_adapter.py: save_kv_layer() → 对每个 request 调一次
lmcache_engine.store(token_ids_A, mask, kvcaches=kvcaches,
                     slot_mapping=slot_mapping_A, req_id="A")

\hfill [↑ 回到目录](#目录){.toc-back}

---

# cache_engine.py: store() 内部

\hfill [↑ 回到目录](#目录){.toc-back}

---

#   process_tokens → [hA0, hA1, ..., hA99]

\hfill [↑ 回到目录](#目录){.toc-back}

---

#   batched_submit_put_task(keys=[hA0,...,hA99], objs=[...], req_id="A")
```

**KVDPU V1 操作序列**：

### Step 1: open_put_req

```
open_put_req(req_id="A")

→ ReqTable:
    "A": ReqCtxV1{head=INVALID, tail=INVALID, total_objects=0, state=OPEN}
```

### Step 2: append_records

```
append_records(req_id="A", records=[
    {key=hA0, data=kv_chunk_0, size=1MB},
    {key=hA1, data=kv_chunk_1, size=1MB},
    ...
    {key=hA99, data=kv_chunk_99, size=1MB},
])
```

内部流程：

```
1. ReqTable["A"].tail == INVALID → 分配 seg0 (lazy allocation)
   seg0.state = SEG_OPEN
   seg0.owner_req_id = "A"
   ReqCtx["A"].head = ReqCtx["A"].tail = seg0

2. 写入 record:
   seg0.records[0] = {key=hA0, data_offset=0,   size=1MB}  ← 首条：
       → 记录 first_key_digest = hA0
       → 立即插入 HeadKeyIndex: hA0 → {seg_id=0}
       → record_count = 1（原子更新，在数据写完之后）
   seg0.records[1] = {key=hA1, data_offset=1MB,  size=1MB}  → record_count = 2
   ...
   seg0.records[99] = {key=hA99, data_offset=99MB, size=1MB} → record_count = 100

3. 100 条 record = 100MB，远小于 1GB segment 容量，不触发 seal
   ReqCtx["A"].total_objects = 100
   注意：seg0 仍然是 SEG_OPEN，但 HeadKeyIndex 已经有 hA0 → seg0
```

### Step 3: close_put_req

```
close_put_req(req_id="A")

→ ReqCtx["A"].state = REQ_CLOSED
→ seg0 保持 SEG_OPEN（不 seal，924 条空间未用，避免浪费）
```

**最终状态**：

```
SegmentDirectory:
  seg0: OPEN, owner="A", record_count=100, max_records=1024, first_key=hA0

ReqTable:
  "A": head=seg0, tail=seg0, total_objects=100, CLOSED

HeadKeyIndex:
  hA0 → {seg_id=0}
```

---


\hfill [↑ 回到目录](#目录){.toc-back}

---

# 例 2：PUT 触发 segment chain 增长

**场景**：Request B 有 1200 个 chunk（307200 tokens），和 A 的 token 内容完全不同。segment 最多 1024 条。

**KVDPU V1 操作序列**：

```
open_put_req(req_id="B")

append_records(req_id="B", records=[hB0..hB1199])
```

内部流程：

```
1. 分配 seg1，写入 hB0（首条）：
   → first_key_digest = hB0
   → 立即插入 HeadKeyIndex: hB0 → {seg_id=1}
   继续写入 hB1..hB1023（共 1024 条，1GB 满了）
2. 下一条 hB1024 大小 1MB > 剩余空间 0MB → seal seg1:
   seg1.state = SEG_SEALED
3. 分配 seg2，链接 seg1 ↔ seg2:
   seg1.next = seg2
   seg2.prev = seg1
   ReqCtx["B"].tail = seg2
4. 写入 hB1024（seg2 首条）：
   → first_key_digest = hB1024
   → 立即插入 HeadKeyIndex: hB1024 → {seg_id=2}
   继续写入 hB1025..hB1199
   seg2.record_count = 176
```

```
close_put_req(req_id="B")
→ ReqCtx["B"].state = REQ_CLOSED
→ seg2 保持 SEG_OPEN（只有 176 条 / 1024 容量，避免浪费）
```

**最终状态**：

```
B 的 segment chain:
  seg1 [hB0..hB1023 | SEALED, 1024 条] ↔ seg2 [hB1024..hB1199 | OPEN, 176 条]

HeadKeyIndex:
  hA0    → {seg_id=0}    (request A, OPEN)
  hB0    → {seg_id=1}    (request B, seg1 SEALED)
  hB1024 → {seg_id=2}    (request B, seg2 OPEN)

注意：所有 segment 不管 OPEN/SEALED 都在 HeadKeyIndex 里，
因为索引是在首条 record 写入时插入的。
```

---


\hfill [↑ 回到目录](#目录){.toc-back}

---

# 例 3：prefix caching lookup — 新 request 匹配旧 request 的前缀

**场景**：Request C 有 150 个 chunk，**前 100 个和 Request A 的 token 完全相同**（共享 system prompt），后 50 个是 C 独有的。因为 content-addressed，C 的前 100 个 chunk hash 和 A 一样：`hA0, hA1, ..., hA99`，后 50 个是 `hC100, hC101, ..., hC149`。

**对应 LMCache 调用**：
```python

\hfill [↑ 回到目录](#目录){.toc-back}

---

# vllm_v1_adapter.py: get_num_new_matched_tokens()

\hfill [↑ 回到目录](#目录){.toc-back}

---

#   → lookup_client.lookup(token_ids_C, lookup_id="C")

\hfill [↑ 回到目录](#目录){.toc-back}

---

#   → LMCacheEngine.lookup(tokens_C)

\hfill [↑ 回到目录](#目录){.toc-back}

---

#   → process_tokens → keys = [hA0, hA1, ..., hA99, hC100, ..., hC149]

\hfill [↑ 回到目录](#目录){.toc-back}

---

#   → storage_manager.batched_contains(keys)

\hfill [↑ 回到目录](#目录){.toc-back}

---

#   → backend.batched_async_contains("C", keys)
```

**KVDPU V1 操作**：

```
batched_contains(session_id="C", keys=[hA0, hA1, ..., hA99, hC100, ..., hC149])
```

内部流程：

```
1. keys[0] = hA0 → 查 HeadKeyIndex → 命中 seg0 (request A)
2. 进入 seg0（record_count=100）：
   record[0].key = hA0 == keys[0] ✓   → i=1
   record[1].key = hA1 == keys[1] ✓   → i=2
   ...
   record[99].key = hA99 == keys[99] ✓ → i=100
   seg0 没有更多 record（record_count=100，已全部匹配）
   seg0.next == INVALID（A 的 chain 结束了）
3. reseek: keys[100] = hC100 → 查 HeadKeyIndex → 未命中
4. 返回 hit_count = 100
```

**结果**：命中 100 个 chunk = 25600 tokens

**后续影响**（LMCache 侧）：
- `skip_leading_tokens = 25600`
- Request C 只存 `[hC100, ..., hC149]`（新的 50 个 chunk）
- C 的 segment chain 只有 1 个 segment，首 key 是 hC100

---


\hfill [↑ 回到目录](#目录){.toc-back}

---

# 例 4：session-based GET — layerwise 模式

**场景**：Request D 需要从 LMCache 加载 request A 的 KV cache，layerwise 模式下分层读取。

假设 request A 是 layerwise 写入的（2 chunks × 32 layers = 64 records，仍远小于 1024 上限）：

```
seg0 的 records（写入顺序 = layer-major）：
  [0]  key=hA0_L0,  data=chunk0_layer0     ← HeadKeyIndex: hA0_L0 → {seg_id=0}
  [1]  key=hA1_L0,  data=chunk1_layer0
  [2]  key=hA0_L1,  data=chunk0_layer1
  [3]  key=hA1_L1,  data=chunk1_layer1
  ...
  [62] key=hA0_L31, data=chunk0_layer31
  [63] key=hA1_L31, data=chunk1_layer31
```

**对应 LMCache 调用**：
```python

\hfill [↑ 回到目录](#目录){.toc-back}

---

# start_load_kv → retrieve_layer() 是 generator

\hfill [↑ 回到目录](#目录){.toc-back}

---

# 第一次 next(): 取 layer 0

\hfill [↑ 回到目录](#目录){.toc-back}

---

# 第二次 next(): 取 layer 1（此时可能被别的 request 打断）

\hfill [↑ 回到目录](#目录){.toc-back}

---

# ...

\hfill [↑ 回到目录](#目录){.toc-back}

---

# 底层调用:

\hfill [↑ 回到目录](#目录){.toc-back}

---

#   batched_get_non_blocking(lookup_id="session_D", keys=[hA0_L0, hA1_L0])   # layer 0

\hfill [↑ 回到目录](#目录){.toc-back}

---

#   batched_get_non_blocking(lookup_id="session_D", keys=[hA0_L1, hA1_L1])   # layer 1
```

**KVDPU V1 操作**：

### 第一次 get (layer 0)

```
batched_get(session_id="session_D", keys=[hA0_L0, hA1_L0])
```

```
1. session_table 无 "session_D" → 新建 session
2. keys[0]=hA0_L0 → HeadKeyIndex → seg0
3. 创建 GetSessionV1{cur_seg=seg0, cur_record_idx=0}
4. 比对:
   records[0].key = hA0_L0 == keys[0] ✓ → pread data → cursor=1
   records[1].key = hA1_L0 == keys[1] ✓ → pread data → cursor=2
5. 保存 session: cursor=2
6. 返回 [chunk0_layer0, chunk1_layer0]
```

### (中间可能处理别的 request 的 GET)

### 第二次 get (layer 1)

```
batched_get(session_id="session_D", keys=[hA0_L1, hA1_L1])
```

```
1. session_table 有 "session_D" → 取出 session{cur_seg=seg0, cursor=2}
2. 不需要查 HeadKeyIndex！直接从 cursor=2 继续
3. 比对:
   records[2].key = hA0_L1 == keys[0] ✓ → pread data → cursor=3
   records[3].key = hA1_L1 == keys[1] ✓ → pread data → cursor=4
4. 保存 session: cursor=4
5. 返回 [chunk0_layer1, chunk1_layer1]
```

### 第三次 get (layer 2)，... 第三十二次 (layer 31) 同理

### 关闭 session

```
close_get_session(session_id="session_D")
→ 删除 session
```

---


\hfill [↑ 回到目录](#目录){.toc-back}

---

# 例 5：多 session 并发读同一个 request

**场景**：GPU server 1 和 GPU server 2 同时读 request A 的数据（同一个 system prompt 的 prefix caching）。

```
时刻 1:
  batched_get(session_id="gpu1_sess", keys=[hA0_L0, hA1_L0])
  → 创建 session, HeadKeyIndex 查到 seg0, cursor=2

时刻 2:
  batched_get(session_id="gpu2_sess", keys=[hA0_L0, hA1_L0])
  → 创建另一个 session, 也查到 seg0, cursor=2

时刻 3:
  batched_get(session_id="gpu1_sess", keys=[hA0_L1, hA1_L1])
  → gpu1 的 session resume, cursor 2→4

时刻 4:
  batched_get(session_id="gpu2_sess", keys=[hA0_L1, hA1_L1])
  → gpu2 的 session resume, cursor 2→4

时刻 5:
  close_get_session("gpu1_sess") → 删除 session
  close_get_session("gpu2_sess") → 删除 session
```

两个 session 各有独立 cursor，不互相干扰。V1 不做 DEL 所以 seg0 不会被回收，无需 ref_cnt 保护。

---


\hfill [↑ 回到目录](#目录){.toc-back}

---

# 例 6：prefix caching + PUT（skip_leading_tokens 的效果）

**场景**：承接例 1 和例 3。Request A 已经存了 100 个 chunk `[hA0, ..., hA99]`。Request C 和 A 共享前 100 个 chunk，自己还有 50 个新 chunk。

```
Step 1: lookup（例 3 已经做过）
  batched_contains("C", [hA0, ..., hA99, hC100, ..., hC149]) → hit_count=100

Step 2: LMCache adapter 设置 skip_leading_tokens = 100 chunks = 25600 tokens
  → store_mask = [F×100, T×50]

Step 3: store() 只处理 mask=True 的部分
  → process_tokens 跳过前 100 个 chunk
  → keys = [hC100, ..., hC149]
  → batched_submit_put_task(req_id="C", keys=[hC100,...,hC149], objs=[...])

Step 4: KVDPU 收到
  open_put_req("C")
  append_records("C", [{key=hC100, ...}, ..., {key=hC149, ...}])
  close_put_req("C")

  → seg3: OPEN, owner="C", record_count=50, first_key=hC100
  → HeadKeyIndex: hC100 → {seg_id=3}
```

**最终 HeadKeyIndex 状态**：

```
hA0    → {seg_id=0}    (A 的 segment，100 条 record)
hB0    → {seg_id=1}    (B 的 seg1)
hB1024 → {seg_id=2}    (B 的 seg2)
hC100  → {seg_id=3}    (C 的 segment，50 条 record)
```

**未来 Request D 有 [hA0..hA99, hC100..hC149, hD200, hD201]**（和 C 共享全部 150 个 chunk 的 prefix）：
- lookup: hA0 → seg0 → 匹配 hA0-hA99（100 个）
  → reseek hC100 → seg3 → 匹配 hC100-hC149（50 个）
  → reseek hD200 → miss
- hit_count = 150
- D 只存 [hD200, hD201]


\newpage


\hfill [↑ 回到目录](#目录){.toc-back}

---

# KVDPU 基本假设


\hfill [↑ 回到目录](#目录){.toc-back}

---

# KVDPU的本质

- 利用KVCache总是顺序访问的特性:
	1. 添加 segment 这个语义来以一定的容量聚合顺序的KVCache（1PB/1MB）1SEGMENT=1GB=1024MB
	2. 添加 Request 这个语义来控制 segment linkedlist


\hfill [↑ 回到目录](#目录){.toc-back}

---

# 通用文件系统的代价

这个部分还需要进一步的研究，以下都有可能：
- inode 数量(~10⁹ 个文件)
- 目录查找 / path resolution 的 syscall 开销
- open/close 的 per-file 的成本
- metadata journal 的写放大
- fsync / flush 延迟
- VFS layer 的锁竞争

---

## KVDPU 多假设了一件事：Request（正确性假设）

从SSD中读取 KVCache 的 Workload 天然具有一个特点：request-ordered replay，即读取1个 request 的顺序必然是从他的start_key到end_key。而通用文件系统不能做这个假设，因为POSIX本身并不具备 request 这一层面的语义，POSIX只会把一堆文件散落的放在一大段LBA上
原文在 [kvdpu_request_segment_session_architecture_schema#1.5 GET 行为契约](#15-get-行为契约) 

---

## KVDPU 机制

KVDPU并不需要维护全量index，我们只需要：
1. 把一个request的数据按写入顺序物理存在一起（request-owned segment chain）
2. 而由于访问模式将是在segment内部顺序推进 -> 在读的时候只需要找到这条segment chain的起点（HeadKeyIndex索引每个segment的 start_key）-> 进入segment之后顺序推进record_idx即可

---

## 我们省掉了什么

- 文件系统相关内存：比如inode cache、dentry cache、extent map cache、per-file page cache 索引
- 查找路径：文件系统需要path → dentry → inode → extent → LBA,每一层都是一次 hash/tree lookup
- 搜索时间：HeadKeyIndex是稀疏的，我们的搜索将会非常高效。
- 文件coalescing: 文件系统会定期合并文件，我们用不着

---

## 我们的代价

这样做的代价是我们无法从一个 segment 中间的key拿到对应的SSD LBA位置，但是对于KVCache来说不算什么问题。

### 性能假设

我们这套机制其实是对我们的数据分布做了性能的假设的：即HeadIndex不会膨胀到很大的地步，也就是说，我们不会出现一大堆离散的SEGMENT。例子：
- 当海量的小request出现的时候，我们会出现大量离散的SEGMENT，而因此会增加我们搜索的负担（最极端的情况是每个1GB的SEGMENT中只有1个1MB的key）
- 当新 Request是小Request，且 Prefix Caching 不断命中时，也会出现离散的SEGMENT（因为我们需要大量的从SEGMENT中间退出）。

但是我们的假设其实是 SSD 存储在 KVCache 类的应用最重要的其实是 Agentic 应用，比如在 Coding Agent的应用中，不同的 Request 可能在开头共享一段System Prompt，但是不同 Request 随着时间的增长，上下文一定会出现不同，典型场景类似：

```
  Request A: [system_prompt (4096 tokens) | unique_A ...]                                                                  
  Request B: [system_prompt (4096 tokens) | unique_B ...]                                                                  
  Request C: [system_prompt (4096 tokens) | unique_C ...]
```

\newpage

