---
created: 2026-04-13
tags:
  - 0🌱
  - kvdpu
  - vllm
  - interfaces
categories:
  - "[[Evergreen]]"
projects:
  - "[[KVDPU]]"
status: draft
sources:
  - "[[Inside vLLM Anatomy of a High-Throughput LLM Infer]]"
  - "[[vLLM_Data_Lifecycle]]"
related:
  - "[[KVDPU 基本假设 -- 用REQUEST换掉完整索引]]"
  - "[[KVDPU SRAM 用量估算]]"
  - "[[KVDPU 里 segment 的三层计数模型]]"
daily:
  - "[[2026-04-13]]"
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

# 2. Q2 — vLLM 如何从存储 Connector(如LMCache) 里把 KV 读回来?

## 2.1 关键: load 需要先 scheduler 先协商 + worker 再执行的两阶段

1. connector 手头到底有多少 token 能给(决定要分配多少 GPU block)
2. GPU 上到底分配了哪些 block 作为目标(connector 才知道要写去哪)
3. 任务清单跨进程传给 worker(scheduler 进程和 worker 进程是两个不同的进程,v1 multiprocess)

这三步全部 **在 scheduler 侧完成**, forward 开始前已经确定。Forward 里 worker 侧 connector 只做两件事:执行 DMA + 等 DMA 完成。整条 load 路径的骨架:

```python
# ============ Scheduler 侧(调度 prefill 时)============

# ① 协商: "connector能给多少tpken?"
n_extra, async_flag = connector.get_num_new_matched_tokens(request, num_computed_tokens)
# connector 答: "在GPU本地命中 num_computed_tokens 之外, connector还能再给 n_extra 个 token"

# ② 分配 GPU 目标 block, 告诉 connector "写到这里"
blocks = scheduler.allocate_slots(request, ...)
connector.update_state_after_alloc(request, blocks, n_extra)

# ③ 打包任务单, 跨进程发给 worker
meta = connector.build_connector_meta(scheduler_output)
# connector 把本 step 所有 load 任务打包成自定义格式对象,
# vLLM 把它塞进 SchedulerOutput 序列化后发给 worker

# ============ Worker 侧(forward pass 里)============

# ④ forward 入口: 一次 kickoff 整批 DMA
connector.start_load_kv(forward_context)

# 每一层 attention 入口:
connector.wait_for_layer_load(layer_name)   # ⑤ barrier: 等这一层的目标 slot 写完
result = func(*args, **kwargs)              # ⑥ 这一层 compute(能用 loaded KV)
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


# 设计决策

- 我们的index存在什么地方？
	- 我的想法：存在卡侧，因为这样可以节省主机DRAM的量，也方便我们的搜索 & 比对；缺点是可能需要走PCIe
- 2条路：
	- 1条走prefix-caching（我们的老方法，需要比对，等等）
	- 1条走request_id(PD分离)，（直接根据request的SEGMENT Linkedlist返回）
