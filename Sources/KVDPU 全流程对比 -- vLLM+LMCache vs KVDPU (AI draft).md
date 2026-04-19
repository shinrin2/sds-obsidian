---
type:
source:
generated_date: 2026-04-16
generator:
prompt_gist: 用一个完整例子把 vLLM、LMCache、KVDPU 的 PUT/GET 流程串起来做对比
created: 2026-04-16
tags:
  - kvdpu
projects:
  - "[[KVDPU]]"
status: raw
sources:
  - "[[vLLM 存储侧接口阅读笔记 -- PUT GET Prefix]]"
  - "[[LMCache 存储侧阅读笔记 -- 关键数据结构与 PUT GET 流向]]"
  - "[[KVDPU V1 Simulator API Schema]]"
  - "[[KVDPU V1 Simulator API 实例]]"
  - "[[KVDPU 基本假设 -- 用REQUEST换掉完整索引]]"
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
| vLLM attention 每层计算完 | 调用 `connector.save_kv_layer(layer_name, kv_cache, attn_metadata)`                   | [[vLLM 存储侧接口阅读笔记 -- PUT GET Prefix#1.1 关键: vLLM 并不会主动声明"我现在要驱逐这个 REQ",而是逐渐把新产生的 KVCache 驱逐出去]] |
| 传给 connector 的三样东西   | `layer_name`（层 ID）、`kv_cache`（整层 GPU tensor）、`attn_metadata`（含 flat `slot_mapping`） | [[vLLM 存储侧接口阅读笔记 -- PUT GET Prefix#1.1.1 喂给 connector 的三个关键数据结构]]                              |

**两边一样**：vLLM 侧的行为不变，KVDPU 不改 vLLM。

### Step 2: LMCache adapter 层拆分

| 阶段 | 行为 | 详见 |
|---|---|---|
| 重建 slot_mapping | LMCache **不用** vLLM 的 flat `slot_mapping`，而是从 `RequestTracker.allocated_block_ids` 自己重建 per-request 的 `slot_mapping` | [[LMCache 存储侧阅读笔记 -- 关键数据结构与 PUT GET 流向#2.0 Adapter 层：per-request 的拆分与 slot_mapping 重建]] |
| 逐 request 调 engine | `for request in metadata.requests: lmcache_engine.store(token_ids, slot_mapping, req_id=...)` | [[LMCache 存储侧阅读笔记 -- 关键数据结构与 PUT GET 流向#req_id的最后出现]] |

**两边一样**：adapter 层不改。`req_id` 已经在 kwargs 里传给了 engine。

### Step 3: engine 层处理

| 阶段 | 传统 LMCache | KVDPU | 详见 |
|---|---|---|---|
| 切 chunk 算 key | `process_tokens` → 100 个 `CacheEngineKey`，每个含 `chunk_hash`（rolling prefix hash）。**request 身份在这里消失。** | **完全一样。** key 计算不动，仍然 content-addressed。 | [[LMCache 存储侧阅读笔记 -- 关键数据结构与 PUT GET 流向#1. 核心转换：request 如何消失]] |
| 分配 CPU 容器 | 从 CPU pinned memory pool 按需分配 100 个 `MemoryObj` | **完全一样。** | [[LMCache 存储侧阅读笔记 -- 关键数据结构与 PUT GET 流向#2.2 分配 CPU 侧容器（MemoryObj）]] |
| GPU→CPU 搬运 | `gpu_connector.batched_from_gpu()`，按 `slot_mapping` 从 GPU paged buffer DMA 到 `MemoryObj` | **完全一样。** | [[LMCache 存储侧阅读笔记 -- 关键数据结构与 PUT GET 流向#2.3 GPU → CPU 搬运]] |
| 提交给 storage | `storage_manager.batched_put(keys, objs)` | `storage_manager.batched_put(keys, objs, req_id="A")` ← **多传一个 `req_id`** | [[LMCache 存储侧阅读笔记 -- 关键数据结构与 PUT GET 流向#4.3 KVDPU 在 LMCache 中的改动总结]] |

### Step 4: storage 层写入 — **核心差异**

| | 传统 LMCache（如 Redis/FS） | KVDPU |
|---|---|---|
| 数据组织 | 100 个独立的 key-value 对，散落在 Redis/文件系统中 | 100 条 record 追加到 Request A 的 **segment chain**（seg0） |
| 索引 | 每个 key 在后端有独立的索引（Redis hash table / filesystem inode） | 只有 1 条 HeadKeyIndex 记录：`hA0 → seg0` |
| 物理布局 | key 散落，物理位置由后端决定 | 100MB 连续存储在 `seg0` 的 `[0, 100MB)` 偏移处 |
| 接口 | `put(key, obj)` × 100（独立调用） | `append_records("A", [100 条 record])` |
| 详见 | [[LMCache 存储侧阅读笔记 -- 关键数据结构与 PUT GET 流向#2.4 异步提交给 StorageBackend]] | [[KVDPU V1 Simulator API Schema#3.1 PUT 路径]]、[[KVDPU V1 Simulator API 实例#例 1：基本 PUT — 一个 request 写 100 个 chunk]] |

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
| 详见 | [[LMCache 存储侧阅读笔记 -- 关键数据结构与 PUT GET 流向#3.1 Scheduler 侧：lookup 协商]] | [[KVDPU V1 Simulator API Schema#3.2 GET 路径 — lookup（prefix caching）]]、[[KVDPU V1 Simulator API 实例#例 3：prefix caching lookup — 新 request 匹配旧 request 的前缀]] |

### Step 6: skip_leading_tokens 的效果

| 阶段 | 行为 | 详见 |
|---|---|---|
| SaveSpec 设置 | `RequestTracker.num_saved_tokens = 25600`（lookup 命中的 token 数当作"已存过"） → `skip_leading_tokens = 25600` | [[LMCache 存储侧阅读笔记 -- 关键数据结构与 PUT GET 流向#lookup 的结果会影响 PUT]] |
| B 的 PUT | `store()` 只存 chunk 100~149（50 个新 chunk），跳过前 100 个（和 A 共享的 prefix） | [[KVDPU V1 Simulator API 实例#例 6：prefix caching + PUT（skip_leading_tokens 的效果）]] |

|              | 传统 LMCache                           | KVDPU                                                   |
| ------------ | ------------------------------------ | ------------------------------------------------------- |
| B 存了什么       | 50 个独立 key-value 对                   | 50 条 record 追加到 B 的 segment chain（seg3），首 key 是 `hC100` |
| HeadKeyIndex | N/A（无此概念）                            | 新增 `hC100 → seg3`                                       |
| prefix dedup | 天然去重（content-addressed，A 的数据 B 不重复存） | 一样天然去重（`skip_leading_tokens` + segment 分离）              |
| 详见           | —                                    | [[KVDPU 基本假设 -- 用REQUEST换掉完整索引#KVDPU 能多假设了一件事：Request]] |

---

## 第三幕：Request B 的 GET（layerwise retrieve）

scheduler 决定让 B 从 LMCache 加载 prefix 的 KV cache 到 GPU。

### Step 7: scheduler 打包 metadata

| 阶段          | 行为                                                                           | 详见                                                                              |
| ----------- | ---------------------------------------------------------------------------- | ------------------------------------------------------------------------------- |
| 构建 LoadSpec | `LoadSpec(vllm_cached_tokens=0, lmcache_cached_tokens=25600, can_load=True)` | [[LMCache 存储侧阅读笔记 -- 关键数据结构与 PUT GET 流向#3.2 Scheduler 侧：打包 connector metadata]] |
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
| 详见 | [[LMCache 存储侧阅读笔记 -- 关键数据结构与 PUT GET 流向#layerwise retrieve]] | [[LMCache 存储侧阅读笔记 -- 关键数据结构与 PUT GET 流向#layerwise 模式下 KVDPU 的 session 问题]]、[[KVDPU V1 Simulator API 实例#例 4：session-based GET — layerwise 模式]] |

### Step 9: CPU→GPU 搬运

| 阶段 | 行为 | 详见 |
|---|---|---|
| 每层 | `gpu_connector.batched_to_gpu(memory_objs)` → 按 `slot_mapping` 写入 GPU paged buffer | [[LMCache 存储侧阅读笔记 -- 关键数据结构与 PUT GET 流向#2.3 GPU → CPU 搬运]]（反方向） |

**两边一样。** KVDPU 只改了 storage 层的数据组织，GPU↔CPU 搬运不变。

---

## 总结对比

| 维度 | 传统 LMCache | KVDPU | 详见 |
|---|---|---|---|
| **存储组织** | per-key 散落（content-addressed key-value store） | per-request segment chain | [[KVDPU 基本假设 -- 用REQUEST换掉完整索引]] |
| **索引** | 全量索引（每个 key 独立索引条目） | 稀疏索引（HeadKeyIndex 只索引 segment 首 key） | [[KVDPU V1 Simulator API Schema#2.5 HeadKeyIndex]] |
| **PUT 路径** | `put(key, obj)` × N 次独立调用 | `append_records(req_id, records)` 顺序追加 | [[KVDPU V1 Simulator API Schema#3.1 PUT 路径]] |
| **lookup** | 逐 key 查后端索引 | HeadKeyIndex O(1) + 顺序 memcmp | [[KVDPU V1 Simulator API Schema#3.2 GET 路径 — lookup（prefix caching）]] |
| **layerwise GET** | 每层每 key 独立查（无状态） | session cursor 跨层保持（有状态） | [[LMCache 存储侧阅读笔记 -- 关键数据结构与 PUT GET 流向#layerwise 模式下 KVDPU 的 session 问题]] |
| **prefix dedup** | content-addressed 天然免费 | `skip_leading_tokens` + `SEG_SEALED` 留存 | [[KVDPU V1 Simulator API 实例#例 6：prefix caching + PUT（skip_leading_tokens 的效果）]] |
| **物理顺序性** | 无保证（依赖 filesystem） | segment 内物理连续 | [[KVDPU 基本假设 -- 用REQUEST换掉完整索引#KVDPU 机制]] |
| **key 计算** | content-addressed rolling prefix hash | **不变** | [[LMCache 存储侧阅读笔记 -- 关键数据结构与 PUT GET 流向#1.1 CacheEngineKey — content-addressed 的对象 ID]] |
| **vLLM 侧改动** | — | **无** | — |
| **LMCache adapter 改动** | — | **无** | — |
| **LMCache engine 改动** | — | `req_id` 穿透到 StorageBackend；`fake_lookup_id` 改为真正的 session_id | [[LMCache 存储侧阅读笔记 -- 关键数据结构与 PUT GET 流向#req_id 透传的具体改动]] |
| **承重假设** | 无特殊假设 | prefix 命中主要在共享前缀（system prompt），之后各 request 独立增长 | [[LMCache 存储侧阅读笔记 -- 关键数据结构与 PUT GET 流向#4.1 碎片化风险与承重假设]] |
