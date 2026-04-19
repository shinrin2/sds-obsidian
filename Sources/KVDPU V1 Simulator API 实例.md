---
type:
source:
generated_date: 2026-04-16
generator:
prompt_gist: KVDPU V1 simulator 的 PUT/GET API 使用实例，对齐 LMCache 接口
created: 2026-04-16
tags:
  - kvdpu
projects:
  - "[[KVDPU]]"
status: raw
sources:
  - "[[KVDPU V1 Simulator API Schema]]"
  - "[[KVDPU_API实例_request_deque]]"
  - "[[LMCache 存储侧阅读笔记 -- 关键数据结构与 PUT GET 流向]]"
---
# KVDPU V1 Simulator — API 使用实例

假设：
- `chunk_size = 256 tokens`，`chunk_data_size = 1MB`
- `segment_size = 1GB`，`max_records = 1024`（每个 segment 最多 1024 条 record）
- chunk_hash 用简写表示：Request A 的 chunk hash 为 `hA0, hA1, ...`，Request B 的为 `hB0, hB1, ...`
- 两个 request 如果 token 内容不同，hash 就不同（content-addressed）
- 两个 request 如果共享 prefix，共享部分的 hash 相同（如 Request C 和 A 共享前缀，则 C 的前几个 hash 和 A 一样）

---

# 例 1：基本 PUT — 一个 request 写 100 个 chunk

**场景**：Request A 有 25600 tokens（100 chunks × 256 tokens），单层模式。

**对应 LMCache 调用**：
```python
# vllm_v1_adapter.py: save_kv_layer() → 对每个 request 调一次
lmcache_engine.store(token_ids_A, mask, kvcaches=kvcaches,
                     slot_mapping=slot_mapping_A, req_id="A")
# cache_engine.py: store() 内部
#   process_tokens → [hA0, hA1, ..., hA99]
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

# 例 3：prefix caching lookup — 新 request 匹配旧 request 的前缀

**场景**：Request C 有 150 个 chunk，**前 100 个和 Request A 的 token 完全相同**（共享 system prompt），后 50 个是 C 独有的。因为 content-addressed，C 的前 100 个 chunk hash 和 A 一样：`hA0, hA1, ..., hA99`，后 50 个是 `hC100, hC101, ..., hC149`。

**对应 LMCache 调用**：
```python
# vllm_v1_adapter.py: get_num_new_matched_tokens()
#   → lookup_client.lookup(token_ids_C, lookup_id="C")
#   → LMCacheEngine.lookup(tokens_C)
#   → process_tokens → keys = [hA0, hA1, ..., hA99, hC100, ..., hC149]
#   → storage_manager.batched_contains(keys)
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
# start_load_kv → retrieve_layer() 是 generator
# 第一次 next(): 取 layer 0
# 第二次 next(): 取 layer 1（此时可能被别的 request 打断）
# ...
# 底层调用:
#   batched_get_non_blocking(lookup_id="session_D", keys=[hA0_L0, hA1_L0])   # layer 0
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
