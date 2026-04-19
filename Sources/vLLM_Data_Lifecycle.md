# vLLM_Data_Lifecycle

# vLLM 数据生命周期：从字符串到 Token 的完整数据流

## Section 0: 引言与运行实例

### 模型与配置

本文以 **OPT-125m** 为贯穿全文的示例模型，关键参数如下：

| 参数 | 值 | 来源 |
| --- | --- | --- |
| `vocab_size` | 50272 | OPT tokenizer 词表大小 |
| `hidden_size` | 768 | `config.hidden_size` |
| `num_heads` | 12 | `config.num_attention_heads` |
| `head_size` | 64 | `hidden_size / num_heads` |
| `num_layers` | 12 | `config.num_hidden_layers` |
| `ffn_dim` | 3072 | `config.ffn_dim` (4× hidden_size) |
| `block_size` | 16 | vLLM 默认 KV cache block 大小 |
| `dtype` | float16 | 推理默认精度 |

### 三个运行实例 Prompt

| # | Prompt 文本 | Token IDs | 长度 |
| --- | --- | --- | --- |
| A | `"Hello, my name is"` | `[31414, 6, 127, 766, 16]` | 5 |
| B | `"The capital of France is"` | `[133, 1867, 9, 1470, 16, 10, 2]` | 7 |
| C | `"I love programming in"` | `[100, 657, 9078, 11, 2]` + pad | 6* |

**总 token 数**: 5 + 7 + 6 = **18 tokens** (Prefill 阶段)

### 端到端数据流总览

推理分为两个阶段：**Prefill**（处理整个 prompt）和 **Decode**（逐 token 生成）。本文先完整走完 Prefill 全流程（Section 1-8），再讲 Decode 有何不同（Section 9）。

```
═══════════════════════════════════════════════════════
  Prefill 阶段: 处理 3 个 prompt 的全部 18 个 token
═══════════════════════════════════════════════════════

字符串 (str)                                     Section 1
    │  tokenizer.encode()
    ▼
Token IDs (list[int])                            Section 2
    │  Scheduler: 分配 block, 决定调度
    ▼
SchedulerOutput                                  Section 3
    │  _prepare_inputs: 构造 GPU tensor
    ▼
input_ids (18,) + positions (18,) + ...          Section 4
    │  Embedding lookup
    ▼
hidden_states (18, 768) fp16                     Section 5
    │  ×12 Transformer Layers
    │   ├─ QKV → KV Cache Write → Attention → FFN
    ▼
hidden_states (18, 768) fp16                     Section 6
    │  提取 logits_indices=[4,11,17], LM Head
    ▼
logits (3, 50272) fp32                           Section 7
    │  Sampling
    ▼
sampled_token_ids (3, 1) int32                   Section 8
    │  GPU→CPU, Detokenization
    ▼
" Alice", " Paris", " Python"

═══════════════════════════════════════════════════════
  Decode 阶段: 每步仅处理 3 个新 token              Section 9
═══════════════════════════════════════════════════════

sampled tokens [287, 5765, 3807]
    │  同一管线，但 input_ids 从 (18,) 变为 (3,)
    │  Attention 读取 KV cache 中的全部历史
    ▼
下一个 sampled_token_ids (3, 1)
    │  重复直到生成结束
    ▼
完整输出文本
```

---

## Section 1: Tokenization — 字符串 → 整数列表

**输入类型**: `str`**输出类型**: `list[int]`**执行位置**: CPU (Engine 前端进程)

### 1.1 谁来做 Tokenization？

Tokenization 的调用链如下：

```
用户调用 AsyncLLM.generate(prompt="Hello, my name is", ...)
                                        (vllm/v1/engine/async_llm.py:527)
    │
    ▼
InputProcessor.process_inputs()         (vllm/v1/engine/input_processor.py:225)
    │
    ▼
InputPreprocessor._tokenize_prompt()    (vllm/inputs/preprocess.py:68)
    │
    ▼
BaseRenderer._tokenize_prompt()         (vllm/renderers/base.py:273)
    │  ┌──────────────────────────────────────────────────┐
    │  │ tokenizer = self.get_tokenizer()                 │
    │  │ prompt_token_ids = tokenizer.encode(prompt_text) │  ← 实际调用点
    │  └──────────────────────────────────────────────────┘
    ▼
返回 list[int]，存入 EngineCoreRequest.prompt_token_ids
                                        (vllm/v1/engine/input_processor.py:353)
```

实际执行 tokenization 的是 **HuggingFace `PreTrainedTokenizer.encode()`** 方法，被 vLLM 的 `CachedHfTokenizer`（`vllm/tokenizers/hf.py:73`）包装。对于 OPT-125m，底层是 GPT-2 BPE tokenizer，词表大小 50,272。

### 1.2 三个 Prompt 的 Token 化结果

| Prompt | 原始字符串 | Token IDs | 长度 |
| --- | --- | --- | --- |
| A | `"Hello, my name is"` | `[31414, 6, 127, 766, 16]` | 5 |
| B | `"The capital of France is"` | `[133, 1867, 9, 1470, 16, 10, 2]` | 7 |
| C | `"I love programming in"` | `[100, 657, 9078, 11, 2, 1437]` | 6 |

可以这样理解每个 token 对应的子词：

```
Prompt A: "Hello, my name is"
  "Hello"  → 31414
  ","      → 6
  " my"    → 127
  " name"  → 766
  " is"    → 16

Prompt B: "The capital of France is"
  "The"      → 133
  " capital" → 1867
  " of"      → 9
  " France"  → 1470
  " is"      → 16
  " a"       → 10
  "</s>"     → 2        (句末 token)

Prompt C: "I love programming in"
  "I"           → 100
  " love"       → 657
  " programming"→ 9078
  " in"         → 11
  "</s>"        → 2
  " Ġ"          → 1437   (BPE 子词)
```

### 1.3 数据存储位置

Token IDs 最终被存入 `EngineCoreRequest.prompt_token_ids` 字段（`vllm/v1/engine/__init__.py:63`）：

```python
class EngineCoreRequest(msgspec.Struct, ...):
    request_id: str
    prompt_token_ids: list[int] | None   # ← token IDs 在这里
    ...
    arrival_time: float
```

### 1.4 此时的数据在内存里长什么样？

`tokenizer.encode()` 返回的是一个 **Python `list[int]`**，数据仍在 CPU 内存中。

以 Prompt A 为例，`prompt_token_ids = [31414, 6, 127, 766, 16]`。Python `list[int]` 在内存中有**三层**结构：

```
层级 1: list 对象本身 (56 bytes)
┌──────────────────────────────┐
│ ob_refcnt     (8 bytes)      │  ← list 自身的引用计数
│ ob_type       (8 bytes)      │  ← 指向 list 类型对象的指针
│ ob_size       (8 bytes)      │  ← 列表长度 = 5
│ allocated     (8 bytes)      │  ← 预分配容量
│ **ob_item     (8 bytes)      │  ← 指向下面的指针数组 ──┐
│ ...其他字段                   │                       │
└──────────────────────────────┘                      │
                                                      │
层级 2: 指针数组 (5 × 8 = 40 bytes)                     │
┌──────┬──────┬──────┬──────┬──────┐    ◄─────────────┘
│ ptr0 │ ptr1 │ ptr2 │ ptr3 │ ptr4 │   ← 5 个 PyObject* 指针
│ 8B   │ 8B   │ 8B   │ 8B   │ 8B   │     每个指向堆上一个独立的 int 对象
└──┬───┴──┬───┴──┬───┴──┬───┴──┬───┘
   │      │      │      │      │
   ▼      ▼      ▼      ▼      ▼
层级 3: 5 个独立的 int 对象 (5 × 28 = 140 bytes)
┌────────────┐ ┌────────────┐     ┌────────────┐
│ ob_refcnt  │ │ ob_refcnt  │     │ ob_refcnt  │
│ ob_type    │ │ ob_type    │     │ ob_type    │
│ ob_size    │ │ ob_size    │ ... │ ob_size    │
│ 31414 ◄──实际值 │ 6     │     │ 16         │
│ (padding)  │ │ (padding)  │     │ (padding)  │
└────────────┘ └────────────┘     └────────────┘
  28 bytes       28 bytes           28 bytes
```

Python list 不像 C 数组那样内联存储值——它存储的是**指向对象的指针**。
所以一个 5 元素 `list[int]` 的总开销 = 56 (list 对象) + 5×8 (指针数组) + 5×28 (int 对象) = **236 bytes**，
而有效信息（5 个 token ID，每个 < 65536）仅需 5×2 = **10 bytes**。

这就是为什么后续 `_prepare_inputs` 会将其转换为 `torch.int32` tensor（每个元素仅 4 bytes），并最终传到 GPU——紧凑的连续内存布局对 GPU 计算至关重要。

---

## Section 2: Scheduler 聚合 — 多个请求 → 一个批次

上一节中，3 个 prompt 各自变成了一个 `EngineCoreRequest`（含 `prompt_token_ids: list[int]`），被送入引擎。本节回答：**这 3 个独立请求如何被 Scheduler 合并成一个批次，以及 Scheduler 为它们准备了哪些数据？**

Scheduler 的输出 `SchedulerOutput` 将直接传给 GPU 侧的 `_prepare_inputs`（Section 3），是 CPU 世界和 GPU 世界之间的**数据合同**。

### 2.1 请求如何到达 Scheduler

```
用户调用 AsyncLLM.generate()
    │
    ▼
InputProcessor.process_inputs()            (vllm/v1/engine/input_processor.py:225)
    │  创建 EngineCoreRequest（含 prompt_token_ids）
    ▼
通过 ZMQ socket 传输到 Engine Core 进程    (vllm/v1/engine/core.py:1248)
    │  Msgpack 反序列化
    ▼
EngineCoreProc.preprocess_add_request()    (vllm/v1/engine/core.py:682)
    │  将 EngineCoreRequest 转换为内部 Request 对象
    │  Request 包含：request_id, prompt_token_ids, num_prompt_tokens,
    │                num_computed_tokens=0, status=WAITING, ...
    ▼
Scheduler.add_request(request)             (vllm/v1/core/sched/scheduler.py:1657)
    │  request 加入 self.waiting 优先队列
    ▼
等待下一次 Scheduler.schedule() 调用
```

此时 3 个请求都在 `self.waiting` 队列中，等待被调度。

### 2.2 Scheduler.schedule() 做了什么

**核心函数**: `Scheduler.schedule()` (`vllm/v1/core/sched/scheduler.py:318`)

每个推理步骤（step）开始时，Engine 调用 `scheduler.schedule()`。它做两件事：

1. **决定调度哪些请求、每个请求处理多少 token**
2. **为这些请求分配 KV cache block**

具体流程：

```
schedule() 开始
    │
    ├─ Step 1: 遍历 self.running（已在执行的请求）
    │   对每个 running request:
    │     计算 num_new_tokens = request.num_tokens - request.num_computed_tokens
    │     （Decode 时通常 = 1，即刚采样的那个新 token）
    │     调用 kv_cache_manager.allocate_slots() 分配新 block（如果需要）
    │     从 token_budget 中扣除
    │
    ├─ Step 2: 遍历 self.waiting（等待中的新请求）
    │   对每个 waiting request:
    │     检查 prefix cache 命中（num_computed_tokens 可能 > 0）
    │     计算 num_new_tokens = request.num_tokens - num_computed_tokens
    │     （Prefill 时 = 全部 prompt tokens，如 Request A = 5）
    │     调用 kv_cache_manager.allocate_slots() 分配 block
    │     从 token_budget 中扣除
    │     request 状态: WAITING → RUNNING
    │
    └─ Step 3: 构建 SchedulerOutput
        打包所有调度信息，传给 Model Runner
```

**Scheduler 没有显式的 “prefill 阶段” 和 “decode 阶段”**。它只看 `request.num_computed_tokens`：

- `num_computed_tokens == 0` → 新请求，需要处理全部 prompt tokens（即 “prefill”）
- `num_computed_tokens > 0` → 已有计算历史，只需处理新 token（即 “decode”）

### 2.3 我们的 3 个请求在 Prefill 步骤中

假设这是第一个 step，3 个请求都在 `self.waiting` 中，`token_budget` 足够大：

```python
# Scheduler 内部状态（伪代码）

for request in self.waiting:    # A, B, C 依次
    num_computed_tokens = 0     # 新请求，还没算过任何 token
    num_new_tokens = request.num_tokens - num_computed_tokens
    # Request A: 5 - 0 = 5
    # Request B: 7 - 0 = 7
    # Request C: 6 - 0 = 6

    # 分配 KV cache block
    blocks = kv_cache_manager.allocate_slots(request, num_new_tokens)
    # Request A: 需要 ceil(5/16) = 1 个 block → 分配 block #7
    # Request B: 需要 ceil(7/16) = 1 个 block → 分配 block #12
    # Request C: 需要 ceil(6/16) = 1 个 block → 分配 block #3

    num_scheduled_tokens[request.request_id] = num_new_tokens
    request.status = WAITING → RUNNING
```

### 2.4 SchedulerOutput — 交给 GPU 侧的数据

`SchedulerOutput`（`vllm/v1/core/sched/output.py:184`）是 Scheduler 传给 Model Runner 的**全部信息**。以下是各字段在我们示例中的具体值：

**Prefill 步骤的 SchedulerOutput：**

| 字段 | 类型 | 值 | 含义 |
| --- | --- | --- | --- |
| `scheduled_new_reqs` | `list[NewRequestData]` | 3 个对象（见下） | 首次调度的请求，携带完整信息（token IDs、block IDs 等），Model Runner 需要缓存这些数据 |
| `scheduled_cached_reqs` | `CachedRequestData` | 空（无旧请求） | 之前已经在执行的请求，只发差异数据（新 token、新 block）以减少传输量 |
| `num_scheduled_tokens` | `dict[str, int]` | `{"A": 5, "B": 7, "C": 6}` | **核心字段**：每个请求本步要处理的 token 数。GPU 据此构造 input_ids 等 tensor |
| `total_num_scheduled_tokens` | `int` | 18 | 所有请求的 token 总数，即 GPU 需要处理的 batch 大小 |
| `finished_req_ids` | `set[str]` | `{}` | 上一步完成的请求 ID，Worker 可以释放它们的缓存状态 |
| `scheduled_spec_decode_tokens` | `dict` | `{}` | 投机解码的草稿 token（本例不用） |

**3 个 `NewRequestData` 对象的内容**（`output.py:34`）：

```python
# NewRequestData.from_request() 在 scheduler.py:841 被调用

NewRequestData(
    req_id="A",
    prompt_token_ids=[31414, 6, 127, 766, 16],  # ← Section 1 的 token IDs 在这里传递
    block_ids=([7],),           # ← block 分配结果，tuple 中每个 list 对应一个 KV cache group
    num_computed_tokens=0,      # ← prefix cache 命中数（本例为 0）
    sampling_params=SamplingParams(...),
    mm_features=[],
    ...
)

NewRequestData(
    req_id="B",
    prompt_token_ids=[133, 1867, 9, 1470, 16, 10, 2],
    block_ids=([12],),
    num_computed_tokens=0,
    ...
)

NewRequestData(
    req_id="C",
    prompt_token_ids=[100, 657, 9078, 11, 2, 1437],
    block_ids=([3],),
    num_computed_tokens=0,
    ...
)
```

注意 `prompt_token_ids` 就是 Section 1 中 tokenizer 产出的 `list[int]`——它在这里从 Scheduler 传递到 Model Runner，即将被拷贝到 GPU。

### 2.5 KV Cache Block 分配

Block 分配发生在 `schedule()` 内部，由 `KVCacheManager.allocate_slots()` (`vllm/v1/core/kv_cache_manager.py:206`) 执行。它决定每个请求需要多少个物理 block，并从 `BlockPool` 的 free list 中取出。

每个请求需要 `ceil(num_tokens / block_size)` 个 block：

| 请求 | num_tokens | 所需 blocks | 分配结果 | block 内 slot 使用情况 |
| --- | --- | --- | --- | --- |
| A | 5 | `ceil(5/16) = 1` | block #7 | 5/16 slot 被占用 |
| B | 7 | `ceil(7/16) = 1` | block #12 | 7/16 slot 被占用 |
| C | 6 | `ceil(6/16) = 1` | block #3 | 6/16 slot 被占用 |

这些 block ID 被打包进 `NewRequestData.block_ids`，随 `SchedulerOutput` 一起传给 Model Runner。Model Runner 用它构造 `block_table`（Section 3），再由 `block_table` 计算出 `slot_mapping`，最终指导 KV cache 的读写（Section 5）。

```
block_ids (Scheduler)        →  block_table (Model Runner)  →  slot_mapping (GPU)
  [7]  (Request A)                 [[7, 0, ...]]                  [112,113,114,115,116]
  [12] (Request B)                 [[12, 0, ...]]                 [192,193,...,198]
  [3]  (Request C)                 [[3, 0, ...]]                  [48,49,...,53]
```

如果 Decode 过程中某个请求的 token 数超过 16（一个 block 装满了），`allocate_slots()` 会分配新的 block。例如当 Request A 生成到第 17 个 token 时，它的 `block_ids` 变为 `[7, 25]`（新增 block #25）。

---

## Section 3: GPU 输入准备 — CPU → GPU 数据搬运

上一节中，Scheduler 产出了 `SchedulerOutput`，包含 `num_scheduled_tokens = {"A":5, "B":7, "C":6}` 和每个请求的 `block_ids`。但这些还是 Python 字典和列表——GPU 无法直接消费。

本节回答：**`SchedulerOutput` 中的数据如何被转换为 GPU 上的 tensor？每个 tensor 是怎么一步步算出来的？**

转换后的 tensor 将直接传给 `model.forward()`（Section 4 的 Embedding），以及 Attention 层用来读写 KV cache（Section 5）。

### 3.1 谁来做这件事

**核心函数**: `GPUModelRunner._prepare_inputs()` (`vllm/v1/worker/gpu_model_runner.py:1458`)

在每个推理步骤中，`execute_model()` 调用 `_prepare_inputs()` 将 Scheduler 的输出转换为 5 个关键 GPU tensor：

```
execute_model(scheduler_output)                  (gpu_model_runner.py:3316)
    │
    ├─ 从 scheduler_output 提取 num_scheduled_tokens
    │  num_scheduled_tokens_np = [5, 7, 6]       ← numpy array
    │
    ├─ _prepare_inputs(scheduler_output, num_scheduled_tokens_np)
    │  │                                          (gpu_model_runner.py:1458)
    │  │
    │  ├─ 构造 input_ids      (18,) int32        ← 告诉 GPU "处理哪些 token"
    │  ├─ 构造 positions       (18,) int64        ← 告诉 Embedding "每个 token 在序列中的位置"
    │  ├─ 构造 slot_mapping    (18,) int64        ← 告诉 KV cache "每个 token 的 KV 存在哪"
    │  ├─ 提交 block_table     (3, max_blocks)    ← 告诉 Attention "去哪些 block 读历史 KV"
    │  └─ 计算 logits_indices  (3,) int64         ← 告诉 LM Head "只对哪些 token 算 logits"
    │
    ├─ _build_attention_metadata(...)             ← 用上述 tensor 构造 FlashAttention 元数据
    │
    └─ model.forward(input_ids, positions, ...)   ← 进入 Section 4
```

### 3.2 每个 tensor 是怎么算出来的

以下用 Prefill 步骤（`num_scheduled_tokens = [5, 7, 6]`，total = 18）逐步展示。

### Step 1: req_indices — “这个 token 属于哪个请求”

```python
# gpu_model_runner.py:1482
req_indices = np.repeat(arange[:num_reqs], num_scheduled_tokens)
# np.repeat([0, 1, 2], [5, 7, 6])
# = [0,0,0,0,0, 1,1,1,1,1,1,1, 2,2,2,2,2,2]
#    ←─ A 的 5 ─→ ←── B 的 7 ──→ ←─ C 的 6 ─→
```

### Step 2: cu_num_tokens 和 arange — “累积偏移 + 序列内位置”

```python
# gpu_model_runner.py:1486
cu_num_tokens = np.cumsum(num_scheduled_tokens)  # [5, 7, 6] → [5, 12, 18]
arange = ?  # 每个序列内的局部位置:
# [0,1,2,3,4, 0,1,2,3,4,5,6, 0,1,2,3,4,5]
#  ←─ A ────→ ←──── B ─────→ ←── C ────→
```

### Step 3: positions — “每个 token 在序列中的绝对位置”

```python
# gpu_model_runner.py:1490-1494
positions = num_computed_tokens[req_indices] + arange
# Prefill 时 num_computed_tokens 全为 0，所以 positions == arange:
# [0,1,2,3,4, 0,1,2,3,4,5,6, 0,1,2,3,4,5]

# Decode 时 num_computed_tokens = [5, 7, 6]，arange = [0, 0, 0]:
# [5+0, 7+0, 6+0] = [5, 7, 6]  ← 每个请求的下一个位置
```

`positions` 将传给 Embedding 层做位置编码（Section 4），也用于计算 `slot_mapping`。

### Step 4: input_ids — “每个 token 的 ID”

这一步的目标很简单：把 3 个请求的 token IDs 平铺拼接成一个一维 tensor `[31414,6,127,766,16, 133,1867,9,..., 1437]`。但做法有点绕，需要先理解 `InputBatch` 的存储结构。

**背景：InputBatch 用一个大矩阵存储所有请求的 token**

当 `NewRequestData` 到达 Model Runner 时，`prompt_token_ids` 会被写入一个预分配的大矩阵 `token_ids_cpu_tensor`（`gpu_input_batch.py:115`），shape 为 `(max_num_reqs, max_model_len)`。每一行对应一个请求，每行的前 N 个位置存放该请求的所有 token（prompt + 已生成的 output），后面是空的：

```
token_ids_cpu_tensor:  shape = (max_num_reqs, max_model_len)
假设 max_num_reqs=64, max_model_len=2048

行0 (Request A): [31414, 6, 127, 766, 16, 0, 0, 0, ..., 0]  ← 5个有效 + 2043个空
行1 (Request B): [133, 1867, 9, 1470, 16, 10, 2, 0, ..., 0]  ← 7个有效 + 2041个空
行2 (Request C): [100, 657, 9078, 11, 2, 1437, 0, ..., 0]    ← 6个有效 + 2042个空
行3~63:          [0, 0, 0, ..., 0]                             ← 空行
```

**问题：怎么从这个大矩阵中取出我们需要的 18 个 token？**

不能简单地取前 3 行然后拼接，因为每行长度不同（5/7/6），而且 Decode 时只需要取每行中新增的那 1 个 token，不需要整行。

**解法：用 `positions` 和 `req_indices` 计算出每个 token 在大矩阵中的线性索引**

把大矩阵想象成展平成一维数组，第 `req_idx` 行、第 `position` 列的元素在一维中的位置是 `req_idx × max_model_len + position`：

```python
# gpu_model_runner.py:1510-1513
token_indices = positions + req_indices * max_model_len

# positions    = [0,1,2,3,4,  0,1,2,3,4,5,6,  0,1,2,3,4,5]
# req_indices  = [0,0,0,0,0,  1,1,1,1,1,1,1,  2,2,2,2,2,2]
# max_model_len = 2048
#
# token_indices = [0,1,2,3,4,  2048,2049,...,2054,  4096,4097,...,4101]
#                  ↑行0的前5个   ↑行1的前7个          ↑行2的前6个
```

然后用 `torch.index_select` 从展平的大矩阵中一次性取出这 18 个位置的值：

```python
# gpu_model_runner.py:1518-1523
torch.index_select(
    token_ids_cpu_tensor.flatten(),  # (max_num_reqs × max_model_len,) 一维
    0,                                # 沿第 0 维选取
    token_indices,                    # 18 个索引
    out=input_ids_cpu[:18],          # 结果写入 input_ids buffer
)
# → input_ids = [31414,6,127,766,16, 133,1867,9,1470,16,10,2, 100,657,9078,11,2,1437]
```

**为什么这么做而不是直接循环拼接？** 因为 `torch.index_select` 是一个单次向量化操作，比 Python 循环逐行切片再 `torch.cat` 快得多，尤其当请求数量很大时。

**到此，数据格式发生了关键变化**：从 Section 1 中 Python `list[int]`（每个元素 28 bytes）变成了紧凑的 `torch.int32` tensor（每个元素 4 bytes），即将被拷贝到 GPU。

### Step 5: slot_mapping — “每个 token 的 KV cache 写在物理内存的哪里”

```python
# block_table.py:180-191 (compute_slot_mapping)
# 使用 Section 2 传来的 block_ids 构建的 block_table

block_number = block_table[req_idx, position // block_size]
block_offset = position % block_size
slot_mapping[i] = block_number * block_size + block_offset
```

以 Request A 的 5 个 token 为例（block \#7）：

```
token 0: block_table[A][0//16] = 7,  7 × 16 + 0%16 = 112
token 1: block_table[A][1//16] = 7,  7 × 16 + 1%16 = 113
token 2: block_table[A][2//16] = 7,  7 × 16 + 2%16 = 114
token 3: block_table[A][3//16] = 7,  7 × 16 + 3%16 = 115
token 4: block_table[A][4//16] = 7,  7 × 16 + 4%16 = 116
```

完整 slot_mapping（18 个值）：

```
Request A (block #7):  [112, 113, 114, 115, 116]
Request B (block #12): [192, 193, 194, 195, 196, 197, 198]
Request C (block #3):  [ 48,  49,  50,  51,  52,  53]
```

**`slot_mapping` 将在 Section 5 中被 `reshape_and_cache_flash` 用来写入 KV cache，也在 Section 9 中被 LMCache 的 `inject/extract` 用来读写外部 KV。**

### Step 6: logits_indices — “只对哪些 token 算 logits”

```python
# gpu_model_runner.py:1630
# query_start_loc = [0, 5, 12, 18]  (cumsum 前面补 0)
logits_indices = query_start_loc[1:] - 1
# = [5-1, 12-1, 18-1] = [4, 11, 17]
# 即每个序列的最后一个 token 在 18-token batch 中的下标
```

为什么只需要最后一个 token？因为自回归生成只关心序列末尾的下一个词预测。对于 18 个 token 的 Prefill，只有 3 个 token 需要计算 logits（Section 6 会详述这个优化）。

### Step 7: 拷贝到 GPU

```python
# gpu_model_runner.py:1601-1621
self.input_ids.copy_to_gpu(total_num_scheduled_tokens)    # CPU → GPU, (18,) int32
self.positions.copy_to_gpu(total_num_scheduled_tokens)     # CPU → GPU, (18,) int64
# slot_mapping 和 block_table 在前面的步骤中已异步提交到 GPU
```

### 3.3 Flat Concatenation — 核心数据布局

vLLM V1 将多个请求的 token **平铺拼接**成一个一维 tensor，而非 padding 成二维矩阵。这避免了浪费：如果用 padding，需要 `(3, 7)` 的矩阵（最长序列 7），有 3+1+2=6 个位置是无意义的 pad token。

```
Prefill 批次 (18 tokens):
┌──────────────────┬──────────────────────────┬────────────────────────┐
│     Request A    │       Request B          │      Request C         │
│   5 tokens       │     7 tokens             │    6 tokens            │
├──────────────────┼──────────────────────────┼────────────────────────┤
│ input_ids:       │ input_ids:               │ input_ids:             │
│ [31414,6,127,    │ [133,1867,9,1470,        │ [100,657,9078,         │
│  766,16]         │  16,10,2]                │  11,2,1437]            │
├──────────────────┼──────────────────────────┼────────────────────────┤
│ positions:       │ positions:               │ positions:             │
│ [0,1,2,3,4]      │ [0,1,2,3,4,5,6]          │ [0,1,2,3,4,5]         │
└──────────────────┴──────────────────────────┴────────────────────────┘
 index: 0  1  2  3  4  5  6  7  8  9  10 11 12 13 14 15 16 17

logits_indices = [4, 11, 17]  ← 每个序列的最后一个 token
query_start_loc = [0, 5, 12, 18]  ← FlashAttention 用来区分序列边界
```

但平铺后，GPU 怎么知道哪些 token 属于同一个序列？靠 `query_start_loc`：

- Request A 的 token 范围: `query_start_loc[0]` 到 `query_start_loc[1]` → index 0..4
- Request B 的 token 范围: `query_start_loc[1]` 到 `query_start_loc[2]` → index 5..11
- Request C 的 token 范围: `query_start_loc[2]` 到 `query_start_loc[3]` → index 12..17

FlashAttention 的 `varlen` 实现正是用这个数组来保证每个序列的 attention 不会跨越序列边界。

### 3.4 辅助 tensor: seq_lens 和 query_start_loc

除了上面 5 个核心 tensor，`_prepare_inputs` 还构造两个辅助 tensor，用于 Attention 元数据：

```python
# gpu_model_runner.py:1575-1588
query_start_loc = [0] + cu_num_tokens  # [0, 5, 12, 18]
seq_lens = num_computed_tokens + num_scheduled_tokens
# Prefill: [0+5, 0+7, 0+6] = [5, 7, 6]  ← 每个序列的总长度
```

| Tensor | Shape | Prefill 值 | 用途 |
| --- | --- | --- | --- |
| `query_start_loc` | `(num_reqs+1,)` int32 | `[0, 5, 12, 18]` | FlashAttention 用来区分序列边界 |
| `seq_lens` | `(num_reqs,)` int32 | `[5, 7, 6]` | 告诉 Attention 每个序列有多少 KV 需要 attend to |

### 3.5 数据到此的完整变化链

回顾从 Section 1 到此处，数据经历的变化：

```
Section 1: "Hello, my name is"
    → tokenizer.encode()
    → [31414, 6, 127, 766, 16]              Python list[int], 236 bytes

Section 2: Scheduler
    → EngineCoreRequest.prompt_token_ids
    → NewRequestData.prompt_token_ids         仍是 list[int]
    → num_scheduled_tokens = {"A": 5, ...}
    → block_ids = ([7],)

Section 3: _prepare_inputs
    → input_ids[0:5] = [31414, 6, 127, 766, 16]   torch.int32, 20 bytes
    → positions[0:5] = [0, 1, 2, 3, 4]             torch.int64, 40 bytes
    → slot_mapping[0:5] = [112, 113, 114, 115, 116] torch.int64, 40 bytes
    所有数据现在在 GPU 上，准备进入 model.forward()
```

下一节（Section 4），这些 `input_ids` 和 `positions` 将通过 Embedding 层变成 `(18, 768)` 的浮点 tensor——从”整数索引”变为”稠密向量”。

---

## Section 4: Embedding — 整数 → 向量

**源码**: `OPTDecoder.forward` (`vllm/model_executor/models/opt.py:268`)

### 数据变换

```python
# Step 1: Token embedding lookup
inputs_embeds = self.embed_tokens(input_ids)    # (18,) int32 → (18, 768) fp16

# Step 2: Position embedding lookup
pos_embeds = self.embed_positions(positions)     # (18,) int64 → (18, 768) fp16

# Step 3: 相加
hidden_states = inputs_embeds + pos_embeds       # (18, 768) fp16
```

### Shape 变化

| 步骤 | 输入 | 输出 | dtype |
| --- | --- | --- | --- |
| Token Embedding | `input_ids (18,)` | `(18, 768)` | int32 → fp16 |
| Position Embedding | `positions (18,)` | `(18, 768)` | int64 → fp16 |
| 逐元素相加 | `(18, 768)` + `(18, 768)` | `(18, 768)` | fp16 |

### 内存占用

- Embedding 输出: 18 × 768 × 2 bytes = **27,648 bytes** ≈ 27 KB
- Token embedding 权重表: 50,272 × 768 × 2 = **73.3 MB**
- Position embedding 权重表: (2048+2) × 768 × 2 = **3.1 MB** （OPT 的 offset=2 技巧）

> OPT-125m 的 `word_embed_proj_dim == hidden_size == 768`，因此没有 `project_in`/`project_out` 投影层。
> 

Embedding 的输出 `hidden_states (18, 768)` 将进入下一节的 Transformer Layer。

---

## Section 5: Transformer Layer — 注意力中的数据形变

**这是数据变换最复杂的一节**。OPT-125m 有 12 层 Transformer，每层结构相同。以**第 0 层**为例。

源码: `OPTDecoderLayer.forward` (`vllm/model_executor/models/opt.py:170`)

### 5.1 QKV 投影

```python
# OPTAttention.forward (opt.py:116)
qkv, _ = self.qkv_proj(hidden_states)   # (18, 768) → (18, 2304)
q, k, v = qkv.chunk(chunks=3, dim=-1)   # 各 (18, 768)
```

| 步骤 | 输入 Shape | 输出 Shape | 权重 Shape | 操作 |
| --- | --- | --- | --- | --- |
| QKV Linear | `(18, 768)` | `(18, 2304)` | `(2304, 768)` | 矩阵乘法 |
| Chunk split | `(18, 2304)` | Q/K/V 各 `(18, 768)` | — | dim=-1 三等分 |

在 Attention 内部，Q/K/V 会被 reshape 为多头格式：

```
Q: (18, 768) → (18, 12, 64)    # num_tokens × num_heads × head_dim
K: (18, 768) → (18, 12, 64)
V: (18, 768) → (18, 12, 64)
```

### 5.2 KV Cache 写入 (`reshape_and_cache_flash`)

5.1 中的 QKV 投影产出了 Q、K、V 各 `(18, 12, 64)` fp16。Q 将用于本步的 Attention 计算（5.4），但 **K 和 V 还需要被”存档”到 KV cache 中**——因为后续 Decode 步骤的 Attention 需要读取所有历史 token 的 K/V，不能每步重新计算。

这就是 `reshape_and_cache_flash` 的工作：把当前步骤的 K/V，按 Section 3 中计算好的 `slot_mapping`，写入 GPU 上预分配的 paged KV cache buffer。

### 谁来做、什么时候做

```
OPTAttention.forward() (opt.py:116)
    │
    ├─ qkv_proj → Q, K, V 各 (18, 12, 64)
    │
    ├─ self.attn(q, k, v)                       (attention/attention.py)
    │   │
    │   ├─ FlashAttentionImpl.do_kv_cache_update()   (flash_attn.py:770)
    │   │   │
    │   │   │  这一步先把 K/V 写入 cache：
    │   │   │  key_cache, value_cache = kv_cache.unbind(0)
    │   │   │  reshape_and_cache_flash(key, value, key_cache, value_cache, slot_mapping, ...)
    │   │   │
    │   │   └─ 底层: torch.ops._C_cache_ops.reshape_and_cache_flash (C++/CUDA 算子)
    │   │
    │   └─ FlashAttentionImpl.forward()              (flash_attn.py:604)
    │       └─ 用刚写入的 cache 做 Attention（见 5.4）
    │
    └─ out_proj → (18, 768)
```

对于 FlashAttention 后端，`forward_includes_kv_cache_update = False`（`flash_attn.py:82`），意味着 KV cache 更新和 Attention 计算是**两步独立操作**：先写 cache，再做 Attention。

### 输入 → 操作 → 输出

```python
# flash_attn.py:770-801 (FlashAttentionImpl.do_kv_cache_update)

# 输入 1: 当前步骤的 K/V（来自 5.1 的 QKV 投影，GPU 上矩阵乘法的结果，已在 GPU 上）
key:   (18, 12, 64) fp16     # 18 个 token × 12 个 KV head × 64 维
value: (18, 12, 64) fp16

# 输入 2: 整个层的 KV cache buffer（引擎启动时在 GPU 上预分配的持久 tensor，不会释放重建）
kv_cache: (2, 128, 16, 12, 64) fp16   # 2=K/V, 128 blocks, 16 slots/block, 12 heads, 64 dim
key_cache, value_cache = kv_cache.unbind(0)
# key_cache:   (128, 16, 12, 64)   ← 已在 GPU 上
# value_cache: (128, 16, 12, 64)   ← 已在 GPU 上

# 输入 3: slot_mapping（来自 Section 3 的 _prepare_inputs，已在 GPU 上）
slot_mapping: (18,) int64     # [112,113,114,115,116, 192,...,198, 48,...,53]

# 操作: GPU 显存内部的 scatter write
#   把连续排列的 key[i] 散射写入 key_cache 中 slot_mapping[i] 指定的位置
#   全程 GPU→GPU，没有 CPU 参与
reshape_and_cache_flash(key, value, key_cache, value_cache, slot_mapping, ...)

# 效果（以 Request A 的 token 0 为例）:
#   slot_mapping[0] = 112
#   block_idx = 112 // 16 = 7,  slot_idx = 112 % 16 = 0
#   key_cache[7, 0, :, :] = key[0, :, :]    ← GPU 上: 把 (12, 64) 写入 block #7 的 slot 0
#   value_cache[7, 0, :, :] = value[0, :, :]
```

```
GPU 显存内部的 scatter write:

key (18, 12, 64)  ──连续排列──    key_cache (128, 16, 12, 64)  ──paged 布局──
┌────┐                            ┌──────────────────────────────────┐
│ k0 │ ── slot_mapping[0]=112 ──→ │ block #7,  slot 0  (位置 112)     │
│ k1 │ ── slot_mapping[1]=113 ──→ │ block #7,  slot 1  (位置 113)     │
│... │                            │ ...                              │
│ k5 │ ── slot_mapping[5]=192 ──→ │ block #12, slot 0  (位置 192)     │
│... │                            │ ...                              │
└────┘                            └──────────────────────────────────┘
  ↑ QKV 投影的输出                   ↑ 引擎启动时预分配
  (GPU 上的矩阵乘法结果)             (GPU 上的持久 buffer, 始终驻留显存)
```

写入后，KV cache buffer 本身的 shape 不变（仍然是 `(2, 128, 16, 12, 64)`），但其中 18 个 slot 的内容被更新了。**这个操作没有返回值**——它原地修改 `kv_cache` tensor 的显存内容。

**重要区分：临时的 K/V vs 持久的 kv_cache**

- **临时的 `key/value`**（`(18, 12, 64)`）是 QKV 投影的中间结果，每步都会被新计算覆盖——Prefill 时是 `(18, 12, 64)`，下一步 Decode 时变成 `(3, 12, 64)`，上一步的内容丢失。
- **持久的 `kv_cache`**（`(2, 128, 16, 12, 64)`）是**累积**的，不会被覆盖。每步只往**新的 slot** 追加写入，之前步骤写入的 slot 保留不动。Decode 阶段的 Attention 需要读取全部历史 K/V（见 5.4），所以旧 slot 必须保留。

```
Prefill 后 kv_cache 的状态:     Decode 第 1 步后:
  slot 112-116: A 的 5 个 K/V     slot 112-116: 仍然保留 ✓
  slot 192-198: B 的 7 个 K/V     slot 192-198: 仍然保留 ✓
  slot  48-53:  C 的 6 个 K/V     slot  48-53:  仍然保留 ✓
  其他 slot: 空                    slot 117: 新写入 A 的第 6 个 token ← 新增
                                   slot 199: 新写入 B 的第 8 个 token ← 新增
                                   slot  54: 新写入 C 的第 7 个 token ← 新增
```

请求结束后，Scheduler 通知 `BlockPool` 回收该请求的 block（如 block #7），此时 slot 112-127 才可以被分配给新请求复用。

### KV cache 的形状与尺寸

**总形状**: `(2, num_blocks, block_size, num_kv_heads, head_size)`

| 维度 | 含义 | OPT-125m 值 | 说明 |
| --- | --- | --- | --- |
| `2` | K 和 V | 2 | unbind 后分为 key_cache 和 value_cache |
| `num_blocks` | 物理 block 数量 | 例如 128 | 由 GPU 显存决定 |
| `block_size` | 每个 block 的 slot 数 | 16 | vLLM 默认值，必须是 16 的倍数 |
| `num_kv_heads` | KV 头数 | 12 | OPT-125m 不用 GQA/MQA，KV 头 = Q 头 |
| `head_size` | 每个头的维度 | 64 | 768 / 12 |

> 定义来源: `FlashAttentionBackend.get_kv_cache_shape` (`flash_attn.py:107-116`)
> 

**每个 slot 存储的数据**:

- K 向量: `[12, 64]` = 12 × 64 × 2 bytes = 1,536 bytes
- V 向量: `[12, 64]` = 12 × 64 × 2 bytes = 1,536 bytes
- **每个 slot 合计: 3,072 bytes = 3 KB**

**逐级汇总**:

| 级别 | 计算 | 大小 |
| --- | --- | --- |
| 每个 slot | 12 × 64 × 2 × 2 | 3 KB |
| 每个 block (16 slots) | 16 × 3 KB | **48 KB** |
| 每层 (128 blocks) | 128 × 48 KB | **6 MB** |
| 全 12 层 | 12 × 6 MB | **72 MB** |

### 5.3 KV Cache Block 内部详解

Section 2 中 Scheduler 给 Request A 分配了 block \#7。经过 5.2 的写入后，block #7 的内容是：

```
Block #7 (分配给 Request A, 16 slots):
┌────────┬────────┬────────┬────────┬────────┬────────┬─────┬────────┐
│ slot 0 │ slot 1 │ slot 2 │ slot 3 │ slot 4 │ slot 5 │ ... │slot 15 │
│ "Hello"│  ","   │ " my"  │" name" │ " is"  │ (空)   │     │ (空)   │
├────────┼────────┼────────┼────────┼────────┼────────┼─────┼────────┤
│K[12,64]│K[12,64]│K[12,64]│K[12,64]│K[12,64]│  zero  │     │  zero  │
│V[12,64]│V[12,64]│V[12,64]│V[12,64]│V[12,64]│  zero  │     │  zero  │
└────────┴────────┴────────┴────────┴────────┴────────┴─────┴────────┘
  物理 slot:
  112    113      114      115      116      117            127
  slot_mapping 中的值:
  ←------------------- 这 5 个 ----------------→

  Prefill 后: 5/16 slots 被占用，剩余 11 个 slot 留给后续 Decode 生成的 token
  Decode 第 1 步: slot 117 将被写入 "Alice" 的 K/V → 6/16 被占用
  Decode 第 11 步: slot 127 被写入 → block #7 满了
  Decode 第 12 步: Scheduler 分配新 block（如 #25），token 写入 slot 400 (= 25×16+0)
```

**物理地址计算**:

- Block #7 的 slot 范围: `7 × 16 = 112` 到 `7 × 16 + 15 = 127`
- Request A 的 token 0 → slot 112, token 1 → slot 113, …, token 4 → slot 116

这些 slot 里的 K/V 数据将在 5.4 的 Attention 计算中被读取（Prefill 时读取自身序列的 K/V，Decode 时读取全部历史 K/V）。同时，Section 9 的 LMCache 也可以通过 `extract_kv_from_layer` 把这些数据按 `slot_mapping` 读出来保存到 SSD。

### 5.4 Attention 计算

### Prefill 阶段

```
Q: (18, 12, 64)  ← 18 个 query token
K: (18, 12, 64)  ← 18 个 key token (来自 KV cache)
V: (18, 12, 64)  ← 18 个 value token

FlashAttention varlen:
  - 使用 query_start_loc = [0, 5, 12, 18] 区分三个序列
  - Request A: Q[0:5] attend to K[0:5]  (因果 mask)
  - Request B: Q[5:12] attend to K[5:12]
  - Request C: Q[12:18] attend to K[12:18]

Output: (18, 12, 64) → reshape → (18, 768)
```

每个 token 的注意力是 **因果的 (causal)**：token i 只能 attend to token 0..i。

### 5.5 Output Projection + FFN

```python
# Output projection
attn_output = self.attn(q, k, v)        # (18, 768) fp16
output, _ = self.out_proj(attn_output)   # (18, 768) → (18, 768), 权重 (768, 768)
hidden_states = residual + output         # (18, 768) + (18, 768) = (18, 768)

# FFN (with layer norm before)
residual = hidden_states
hidden_states = self.final_layer_norm(hidden_states)  # (18, 768) → (18, 768)
hidden_states, _ = self.fc1(hidden_states)            # (18, 768) → (18, 3072), 权重 (3072, 768)
hidden_states = self.activation_fn(hidden_states)     # (18, 3072) → (18, 3072), ReLU
hidden_states, _ = self.fc2(hidden_states)            # (18, 3072) → (18, 768), 权重 (768, 3072)
hidden_states = residual + hidden_states              # (18, 768)
```

| 操作 | 输入 Shape | 输出 Shape | 权重 Shape |
| --- | --- | --- | --- |
| Self-Attention Output Proj | `(18, 768)` | `(18, 768)` | `(768, 768)` |
| Residual Add | `(18, 768)` | `(18, 768)` | — |
| Layer Norm | `(18, 768)` | `(18, 768)` | — |
| FFN fc1 | `(18, 768)` | `(18, 3072)` | `(3072, 768)` |
| ReLU | `(18, 3072)` | `(18, 3072)` | — |
| FFN fc2 | `(18, 3072)` | `(18, 768)` | `(768, 3072)` |
| Residual Add | `(18, 768)` | `(18, 768)` | — |

> 注: OPT-125m 使用 `do_layer_norm_before = True`，即 Pre-LN 架构 (`opt.py:176-177`)。
> 

经过 12 层 Transformer 后，`hidden_states` 的 shape 仍然是 `(18, 768)` fp16——每层不改变 tensor 的维度，只改变其中的值。

---

## Section 6: LM Head + Logits — 隐状态 → 词表概率

经过 12 层 Transformer 后，最终的 `hidden_states` shape 为 `(18, 768)` fp16。

### 关键优化：只对最后一个 token 计算 logits

```python
# gpu_model_runner.py:1630
logits_indices = query_start_loc[1:] - 1   # [4, 11, 17]

# 在 model forward 内部
# LogitsProcessor 仅提取 logits_indices 对应的 hidden_states
selected_hidden = hidden_states[logits_indices]  # (3, 768) fp16
```

18 个 token 中只需为 **3 个**（每个序列的最后一个）计算 logits——这是一个重要的优化。

### LM Head 计算

```python
# OPTForCausalLM 使用 LogitsProcessor
logits = selected_hidden @ lm_head_weight.T   # (3, 768) × (768, 50272) → (3, 50272)
logits = logits.float()                         # → (3, 50272) float32
```

| 步骤 | 输入 Shape | 输出 Shape | dtype |
| --- | --- | --- | --- |
| 提取最后 token | `(18, 768)` → `(3, 768)` | `(3, 768)` | fp16 |
| LM Head 矩阵乘法 | `(3, 768)` × `(50272, 768).T` | `(3, 50272)` | fp16 → fp32 |

### 内存占用

- `logits` tensor: 3 × 50,272 × 4 = **603,264 bytes** ≈ 590 KB
- LM Head 权重: 50,272 × 768 × 2 = **73.3 MB**（通常与 token embedding 权重共享）

> 如果不优化，18 个 token 全算 logits: 18 × 50,272 × 4 = **3.6 MB**，是优化后的 6 倍。
> 

---

## Section 7: Sampling — 概率 → Token ID

**源码**: `Sampler.forward` (`vllm/v1/sample/sampler.py:67`)

### 数据流

```python
# 输入
logits: (3, 50272) float32    # 来自 LM Head

# Step 1: 转 float32 (已经是)
logits = logits.to(torch.float32)

# Step 2: Apply temperature / top_p / top_k
# temperature scaling: logits /= temperature
# top_k: 保留概率最高的 k 个
# top_p: 保留累积概率 ≥ p 的最小集合

# Step 3: Softmax → 概率分布
probs = softmax(logits, dim=-1)           # (3, 50272) float32

# Step 4: 多项式采样
sampled = torch.multinomial(probs, 1)     # (3, 1) int64

# Step 5: 转为 int32
sampled = sampled.to(torch.int32)         # (3, 1) int32
```

| 步骤 | Shape | dtype | 说明 |
| --- | --- | --- | --- |
| 输入 logits | `(3, 50272)` | float32 | 原始 logits |
| Temperature 缩放 | `(3, 50272)` | float32 | 原地操作 |
| Softmax | `(3, 50272)` | float32 | 概率分布 |
| 采样结果 | `(3, 1)` | int32 | GPU tensor |

### 关键点

- **GPU 上唯一的随机操作**: `torch.multinomial` 是整个推理管线中唯一引入随机性的步骤（当 temperature > 0 时）
- **Greedy 模式**: 如果 temperature ≈ 0，退化为 `argmax`，没有随机性
- 输出的 `SamplerOutput.sampled_token_ids` shape 为 `(num_reqs, 1)` int32

---

## Section 8: Output — Token ID → 字符串

### GPU → CPU 传输

```python
# SamplerOutput (GPU)
sampler_output.sampled_token_ids   # (3, 1) int32, GPU tensor

# ModelRunnerOutput (CPU, 序列化传输)
ModelRunnerOutput.sampled_token_ids  # list[list[int]]
# 例如: [[287], [5765], [3807]]
```

### Engine 输出

```python
# EngineCoreOutput (vllm/v1/engine/__init__.py:141)
class EngineCoreOutput(msgspec.Struct, ...):
    request_id: str
    new_token_ids: list[int]     # ← 本步新生成的 token IDs
    finish_reason: FinishReason | None
    ...
```

每个请求的输出是 **增量** 的——`new_token_ids` 仅包含本步新生成的 token。

### Detokenization

```
Request A: sampled token 287 → " Alice"
Request B: sampled token 5765 → " Paris"
Request C: sampled token 3807 → " Python"

最终 RequestOutput.outputs[0].text:
  A: "Hello, my name is Alice"
  B: "The capital of France is Paris"
  C: "I love programming in Python"
```

### 数据类型变化总结

```
GPU int32 tensor (3, 1)
    ↓  .cpu().tolist()
CPU list[list[int]]  [[287], [5765], [3807]]
    ↓  per-request 分发
list[int]  [287]  (EngineCoreOutput.new_token_ids)
    ↓  Detokenizer
str  " Alice"  (RequestOutput.outputs[0].text)
```

---

## Section 9: Decode 全流程 — 当一切从 18 变成 3

Prefill 完成后，3 个请求各自采样了一个 token：A→287(” Alice”), B→5765(” Paris”), C→3807(” Python”)。这些 token 被追加到各自的序列中，Engine 调用下一次 `scheduler.schedule()`，进入 **Decode 阶段**。

Decode 走的是**同一条管线**（Scheduler → `_prepare_inputs` → Embedding → Transformer → LM Head → Sampling → Output），但每个阶段的数据量和行为有显著差异。本节按 Prefill 的相同顺序，逐阶段对比。

### 9.1 Scheduler: 从 [5, 7, 6] 到 [1, 1, 1]

```python
# 此时 3 个请求都在 self.running 中（Prefill 时从 WAITING 转来）
for request in self.running:     # A, B, C
    num_computed_tokens = ...    # A=5, B=7, C=6（Prefill 已全部计算完）
    num_new_tokens = request.num_tokens - num_computed_tokens
    # Request A: 6 - 5 = 1  （prompt 5 + 刚采样的 1 个 = 6 total，已算 5）
    # Request B: 8 - 7 = 1
    # Request C: 7 - 6 = 1
```

| 字段 | Prefill | Decode |
| --- | --- | --- |
| `scheduled_new_reqs` | 3 个 `NewRequestData`（含完整 prompt_token_ids） | **空**（请求已缓存在 Worker 侧） |
| `scheduled_cached_reqs` | 空 | 3 个请求的差异数据（新 token ID） |
| `num_scheduled_tokens` | `{"A":5, "B":7, "C":6}` → 总 **18** | `{"A":1, "B":1, "C":1}` → 总 **3** |

**Block 分配**：5/7/6 个 token 仍在各自 block 的前几个 slot 中（block #7/#12/#3 各只用了 5/7/6 个 slot），新 token 写入下一个空 slot，不需要分配新 block。

### 9.2 `_prepare_inputs`: 3 个 token 的 GPU tensor

| Tensor | Prefill | Decode |
| --- | --- | --- |
| `input_ids` | `(18,)`: 全部 prompt token 平铺 | `(3,)`: `[287, 5765, 3807]` 仅 3 个刚采样的 token |
| `positions` | `(18,)`: `[0,1,2,3,4, 0,1,...,6, 0,1,...,5]` | `(3,)`: `[5, 7, 6]` 每个请求的下一个位置 |
| `slot_mapping` | `(18,)`: 18 个 slot | `(3,)`: `[117, 199, 54]` 3 个新 slot |
| `block_table` | `(3, max_blocks)` | 不变（同样的 block） |
| `logits_indices` | `(3,)`: `[4, 11, 17]` 每个序列最后一个 | `(3,)`: `[0, 1, 2]` 每个 token 都是最后一个 |
| `query_start_loc` | `[0, 5, 12, 18]` | `[0, 1, 2, 3]` |
| `seq_lens` | `[5, 7, 6]` | **`[6, 8, 7]`** ← 这是关键差异 |

**`seq_lens` 在 Decode 时包含全部历史**：虽然只有 3 个新 query token，但 `seq_lens = [6, 8, 7]` 告诉 Attention 层需要读取 6/8/7 个 token 的 KV cache。

### 9.3 Embedding: (3,) → (3, 768)

```python
inputs_embeds = self.embed_tokens(input_ids)    # (3,) int32 → (3, 768) fp16
pos_embeds = self.embed_positions(positions)     # (3,) int64 → (3, 768) fp16
hidden_states = inputs_embeds + pos_embeds       # (3, 768) fp16
```

内存占用: 3 × 768 × 2 = **4,608 bytes**（Prefill 时是 27,648 bytes）。

### 9.4 Transformer Layer: Decode 的核心差异

仍是 12 层，每层结构相同。但数据量和计算特性完全不同。

### QKV 投影

```
hidden_states: (3, 768) → QKV: (3, 2304) → Q/K/V 各 (3, 768) → reshape (3, 12, 64)
```

矩阵乘法的 M 维从 18 变成 3，计算量减少 6 倍。

### KV Cache 写入

```
K (3, 12, 64) + V (3, 12, 64) → 按 slot_mapping=[117, 199, 54] 写入 KV cache
仅写入 3 个新 slot（Prefill 写了 18 个）
```

Block #7（Request A）的状态变化：

```
Prefill 后:  slot 112-116 被占用 (5/16)
Decode 后:   slot 112-117 被占用 (6/16)  ← slot 117 写入了新 token 的 KV
```

### Attention 计算 — **这里是 Decode 和 Prefill 的根本差异**

```
Prefill:
  Q: (18, 12, 64)  attend to  K: 各序列自身 (5/7/6 个 token)
  → 只需读当前正在写入的 KV cache

Decode:
  Q: (3, 12, 64)   attend to  K: 全部历史
  - Request A: Q[1 token] attend to K[6 个 token] (5 prefill + 1 decode)
  - Request B: Q[1 token] attend to K[8 个 token] (7 prefill + 1 decode)
  - Request C: Q[1 token] attend to K[7 个 token] (6 prefill + 1 decode)

Output: (3, 12, 64) → reshape → (3, 768)
```

**Decode 是 memory-bandwidth-bound**：

- 计算量：3 × 12 × 64 × (6+8+7) = 48,384 次 FMA（很少）
- 内存读取：(6+8+7) × 2 × 12 × 64 × 2 bytes = **64,512 bytes** 的 KV cache（很多）
- GPU 的计算单元大量闲置，瓶颈在于从 HBM 读取 KV cache 的带宽

这就是为什么 Prefill 是 **compute-bound**（大矩阵乘法，GPU 算力是瓶颈），而 Decode 是 **memory-bound**（小矩阵乘法但大量 KV cache 读取，内存带宽是瓶颈）。

### FFN

```
(3, 768) → fc1 → (3, 3072) → ReLU → fc2 → (3, 768) + residual
```

### 9.5 LM Head + Sampling + Output

这三步在 Decode 时与 Prefill 几乎相同——因为 Prefill 也只对 3 个 last-token 计算 logits：

```
hidden_states: (3, 768)         ← 12 层 Transformer 输出
logits_indices: [0, 1, 2]       ← Decode 时所有 token 都是"最后一个"
selected_hidden: (3, 768)       ← 与 Prefill 的 (3, 768) 完全一样
logits: (3, 50272) fp32         ← LM Head 输出，同样大小
sampled: (3, 1) int32           ← 采样 3 个新 token
→ GPU→CPU → Detokenization → 输出增量文本
```

### 9.6 Decode 循环

采样的 3 个新 token 被追加到各自序列的 `all_token_ids` 中，然后重复整个 Decode 流程：

```
Decode Step 1: input_ids=(3,), seq_lens=[6,8,7], 采样 3 个 token
Decode Step 2: input_ids=(3,), seq_lens=[7,9,8], 采样 3 个 token
Decode Step 3: input_ids=(3,), seq_lens=[8,10,9], 采样 3 个 token
...
直到某个请求生成了 EOS token 或达到 max_tokens
```

每步的关键变化：

- `seq_lens` 每步 +1（KV cache 越来越长）
- Attention 需要读取的 KV cache 越来越多 → **每步都变慢**
- 当某个请求的 token 超过 16 个（block 装满），Scheduler 分配新 block

### 9.7 Prefill vs Decode 全景对比

| 维度 | Prefill (首次) | Decode (每步) |
| --- | --- | --- |
| **input_ids** | `(18,)` — 全部 prompt | `(3,)` — 仅新 token |
| **positions** | `[0..4, 0..6, 0..5]` | `[5, 7, 6]` (递增) |
| **Embedding 输出** | `(18, 768)` | `(3, 768)` |
| **QKV 投影** | M=18 的大矩阵乘法 | M=3 的小矩阵乘法 |
| **KV Cache 写入** | 18 个新 slot / 层 | 3 个新 slot / 层 |
| **Attention Q** | `(18, 12, 64)` | `(3, 12, 64)` |
| **Attention K/V 范围** | 各序列自身 (5/7/6) | 全部历史 (6+/8+/7+) |
| **FFN 中间层** | `(18, 3072)` | `(3, 3072)` |
| **Logits** | `(3, 50272)` — 仅 3 个 last-token | `(3, 50272)` — 全部 3 个 |
| **Sampling 输出** | `(3, 1)` int32 | `(3, 1)` int32 |
| **计算瓶颈** | **Compute-bound** | **Memory-bound** |
| **耗时占比** | 首次响应延迟 (TTFT) | 逐 token 延迟 (TPOT) |

---

## Section 10: LMCache 数据交互

前面几节展示了一个完整的推理循环：Prefill 在 GPU 的 KV cache buffer 中为每层写入了 18 个 token 的 K/V（Section 5.2），Decode 每步追加 3 个 slot。但这些 KV 数据**只存在于当前 GPU 的显存中**——请求结束后 block 被回收，KV 数据就丢失了。

**LMCache 解决的问题**：如果另一个请求的 prompt 前缀和 Request A 相同（比如也是 “Hello, my name is”），能不能复用已经算好的 KV cache，跳过 Prefill？

LMCache 的做法是：

- **Save**：Prefill 时，把算好的 KV cache 从 GPU 的 paged buffer 中**提取**出来，存到 SSD/远程存储
- **Load**：新请求到来时，如果命中缓存，把 KV cache 从 SSD **注入**回 GPU 的 paged buffer，跳过 Prefill

本节用我们的运行实例展示这两条数据通路中 tensor 的具体形状和操作。

**核心文件**:

- `vllm/distributed/kv_transfer/kv_connector/v1/lmcache_connector.py` — 顶层接口
- `vllm/distributed/kv_transfer/kv_connector/v1/lmcache_integration/vllm_v1_adapter.py` — 具体实现
- `vllm/distributed/kv_transfer/kv_connector/v1/example_connector.py` — 参考实现，清晰展示 inject/extract 逻辑

### 10.1 Save 路径 — 从 GPU paged buffer 提取 KV 到 SSD

### 场景

Request A 的 Prefill 刚完成。Section 5.2 中，12 层 Transformer 各自通过 `reshape_and_cache_flash` 把 K/V 写入了 KV cache buffer。现在 LMCache 需要把这些 KV **读出来**存到 SSD，以便未来复用。

### 时机：嵌入在每层的 forward 中

Save 不是在整个 forward 结束后一次性做的，而是**每层 Attention 计算完成后立刻保存该层的 KV**：

```
Layer 0: QKV投影 → reshape_and_cache_flash(写入 cache) → Attention → FFN
                                                          │
                                       save_kv_layer("layer.0", kv_cache, ...)
                                             │
                                             └→ extract: 从 paged buffer 提取 → 异步写 SSD

Layer 1: QKV投影 → reshape_and_cache_flash → Attention → FFN
                                                          │
                                       save_kv_layer("layer.1", ...)
                                             │
                                             └→ next(generator): 推进异步管线
... 重复到 Layer 11 ...

forward_end → wait_for_save()  ← 阻塞，确保所有层的异步写入完成
```

### 核心操作：`extract_kv_from_layer` — gather read

以 Layer 0、Request A 为例。Section 5.2 之后，block #7 的 slot 112-116 中存储了 “Hello, my name is” 这 5 个 token 的 K/V。现在要把它们**从 paged buffer 中读出来**：

```python
# example_connector.py:220-233

# 输入: 整个 Layer 0 的 KV cache buffer（GPU 上的持久 tensor）
kv_layer: (2, 128, 16, 12, 64) fp16
#          K/V  blocks  slots  heads  dim

# 输入: Request A 的 slot_mapping（LMCache 独立计算，与 Section 3 的结果一致）
slot_mapping = [112, 113, 114, 115, 116]   # (5,) int64

# Step 1: 把 paged 布局展平
kv_layer_reshaped = kv_layer.reshape(2, 128 * 16, -1)
# → (2, 2048, 768)
#   第 0 维=K/V, 第 1 维=所有 slot 展平, 第 2 维=12*64 展平

# Step 2: 按 slot_mapping gather 读取
result = kv_layer_reshaped[:, slot_mapping, ...]
# → (2, 5, 768)

# result[0] = K: 5 个 token 的 key 向量,   shape (5, 768)
# result[1] = V: 5 个 token 的 value 向量,  shape (5, 768)
```

**数据变化图**：

```
GPU KV cache buffer (Layer 0):
  (2, 128, 16, 12, 64)  ← paged 布局，slot 分散在不同 block 中
      │
      │ reshape → (2, 2048, 768)
      │ gather by slot_mapping = [112, 113, 114, 115, 116]
      ▼
  extract 结果: (2, 5, 768) fp16  ← 连续排列
      │
      │ 对 3 个请求都做同样的事：
      │   Request A: slot_mapping=[112,...,116] → (2, 5, 768)
      │   Request B: slot_mapping=[192,...,198] → (2, 7, 768)
      │   Request C: slot_mapping=[48,...,53]   → (2, 6, 768)
      │
      ▼
  异步写入 SSD (由 LMCache engine 处理)
```

每层提取一次，12 层共 12 次。以 Request A 为例：

- 每层数据量: 2 × 5 × 768 × 2 bytes = **15,360 bytes** = 15 KB
- 12 层合计: 15 KB × 12 = **180 KB**

### Generator

LMCache 使用 Python generator 实现逐层异步pipeline，让 SSD 写入和 GPU 计算重叠：

```python
# vllm_v1_adapter.py:1017-1030

# Layer 0 时: 初始化 generator
layerwise_storer = self.lmcache_engine.store_layer(
    token_ids=[31414, 6, 127, 766, 16],   # Request A 的 token IDs
    mask=store_mask,                        # 哪些 token 需要保存
    kvcaches=kvcaches,                      # 所有层的 KV cache buffer 引用
    slot_mapping=slot_mapping,              # [112, 113, 114, 115, 116]
    offset=0,
    sync=True,
)
# generator 内部: 从 kvcaches[0] 提取 Layer 0 的 KV，启动异步 SSD 写入

# Layer 1+ 时: 调用 next(generator) 推进
for storer in self.layerwise_storers:
    next(storer)                            # 提取 Layer 1 的 KV，继续异步写
self.current_layer += 1

# forward_end 时: wait_for_save() 确保所有层都写完
```

### 10.2 Load 路径 — 从 SSD 注入 KV 到 GPU paged buffer

### 场景

一段时间后，一个新请求 Request D 到来，prompt 也是 “Hello, my name is”。LMCache 在 Scheduler 侧发现这个 prompt 的 KV cache 已经存在于 SSD 中（通过 token IDs 匹配）。

```python
# scheduler.py 中调用
num_matched = connector.get_num_new_matched_tokens(request_D, num_computed_tokens=0)
# 返回 5 — 表示 SSD 中有 5 个 token 的 KV 可以加载
```

Scheduler 为 Request D 分配 block（假设 block #20），设置 `num_computed_tokens = 5`。这意味着 Request D **跳过 Prefill**，直接进入 Decode。但在 Decode 之前，需要把 SSD 上的 KV 数据注入到 block #20 对应的 slot 中。

### 时机：在 forward 之前启动，每层前同步

```
start_load_kv(forward_context)
  │  启动异步加载: SSD → GPU staging buffer
  │  预取前两层: next(retriever) × 2
  │
forward_start
  │
  ├─ wait_for_layer_load("layer.0")
  │  │  阻塞直到 Layer 0 的 KV 数据从 SSD 到达 GPU
  │  └─ inject: 把 KV 写入 block #20 的 slot 320-324
  │
  ├─ Layer 0: QKV → KV_write_to_cache (新 token) → Attention → FFN
  │            (Attention 可以 attend to slot 320-324 中的历史 KV)
  │
  ├─ wait_for_layer_load("layer.1")
  │  └─ inject: Layer 1 的 KV 数据
  ├─ Layer 1: ...
  │
  ... Layer 2-11 同理 ...
  │
  └─ forward_end
```

### 核心操作：`inject_kv_into_layer` — scatter write

与 `extract` 相反，`inject` 把连续排列的 KV 数据**散射写入** paged buffer 的指定 slot：

```python
# example_connector.py:123-154

# 输入 1: 从 SSD 加载的 KV 数据（已到达 GPU）
src_kv_cache: (2, 5, 768) fp16
#              K/V  tokens  12*64展平
# src_kv_cache[0] = K: 5 个 token 的 key,   (5, 768)
# src_kv_cache[1] = V: 5 个 token 的 value, (5, 768)

# 输入 2: 目标 KV cache buffer（GPU 上的持久 tensor）
dst_kv_cache_layer: (2, 128, 16, 12, 64) fp16

# 输入 3: Request D 的 slot_mapping
slot_mapping = [320, 321, 322, 323, 324]   # block #20 的前 5 个 slot

# Step 1: 展平 paged 布局
dst_reshaped = dst_kv_cache_layer.reshape(2, 2048, -1)  # (2, 2048, 768)

# Step 2: scatter write
dst_reshaped[:, slot_mapping, ...] = src_kv_cache
# dst_reshaped[:, 320, :] = src_kv_cache[:, 0, :]   ← "Hello" 的 K/V 写入 slot 320
# dst_reshaped[:, 321, :] = src_kv_cache[:, 1, :]   ← ","     的 K/V 写入 slot 321
# ...
# dst_reshaped[:, 324, :] = src_kv_cache[:, 4, :]   ← " is"   的 K/V 写入 slot 324
```

**数据变化图**：

```
SSD 上的存档:
  (2, 5, 768) fp16  ← Save 时从 Request A 提取的 KV
      │
      │ 异步读取 SSD → GPU
      ▼
GPU staging buffer: (2, 5, 768) fp16
      │
      │ scatter write by slot_mapping = [320, 321, 322, 323, 324]
      ▼
GPU KV cache buffer (Layer 0):
  (2, 128, 16, 12, 64)
    block #20:
      slot 320 ← "Hello" 的 K/V   (之前是空的)
      slot 321 ← ","     的 K/V
      slot 322 ← " my"   的 K/V
      slot 323 ← " name" 的 K/V
      slot 324 ← " is"   的 K/V

  → 效果等同于 Request D 做了 Prefill，但实际上没有经过 QKV 投影计算
```

### 10.3 Save vs Load 操作对比

| 方面 | Save (extract) | Load (inject) |
| --- | --- | --- |
| **方向** | GPU paged buffer → SSD | SSD → GPU paged buffer |
| **操作** | gather read:`buffer[:, slot_mapping, ...]` | scatter write:`buffer[:, slot_mapping, ...] = src` |
| **时机** | 每层 Attention**之后** | 每层 Attention**之前** |
| **输入 tensor** | `kv_layer (2, 128, 16, 12, 64)` + `slot_mapping (N,)` | `src_kv (2, N, 768)` + `slot_mapping (N,)` |
| **输出 tensor** | `(2, N, 768)` — 连续的 KV 数据 | 无返回值 — 原地修改 paged buffer |
| **我们的例子** | Request A:`(2, 5, 768)` 每层 15 KB | Request D:`(2, 5, 768)` 每层 15 KB |
| **驱动函数** | `save_kv_layer()` (`lmcache_connector.py:156`) | `start_load_kv()` + `wait_for_layer_load()` |

**关键共同点**：两者都依赖 `slot_mapping` 作为 paged 物理布局和连续 token 序列之间的桥梁。Save 时用 Request A 的 `slot_mapping = [112,...,116]` 读出数据，Load 时用 Request D 的 `slot_mapping = [320,...,324]` 写入数据——token 内容相同，但物理位置不同。

### 10.4 LMCache 的 slot_mapping 计算

LMCache adapter 在 Scheduler 侧独立计算 `slot_mapping`（`vllm_v1_adapter.py:368-376`），逻辑与 Section 3 的 `_prepare_inputs` 一致：

```python
# Request A 的例子:
block_ids = [7]                        # Scheduler 分配的 block
block_offsets = [0, 1, 2, ..., 15]     # block 内偏移

slot_mapping = block_offsets + block_ids * block_size
# = [0,1,...,15] + [7] * 16
# = [112, 113, 114, 115, 116, 117, ..., 127]

slot_mapping = slot_mapping[:5]        # 截断到实际 token 数
# = [112, 113, 114, 115, 116]          ← 与 Section 3 的结果一致
```

### 10.5 完整时序图

```
══════════ Prefill 实例 (Save 路径) ══════════

  Scheduler 为 Request A 分配 block #7
  num_scheduled_tokens = 5
  slot_mapping = [112, 113, 114, 115, 116]

  forward_start
    │
    ├─ Layer 0:
    │   ├─ QKV 投影 → Q/K/V 各 (5, 12, 64)
    │   ├─ reshape_and_cache_flash: K/V → slot 112-116 (Section 5.2)
    │   ├─ Attention → FFN
    │   └─ save_kv_layer("layer.0"):
    │       └─ extract: kv_cache[:, [112..116], :] → (2, 5, 768)
    │          → 异步写入 SSD（key="Hello,my name is", layer=0）
    │
    ├─ Layer 1:
    │   ├─ QKV → cache → Attention → FFN
    │   └─ save_kv_layer("layer.1"):
    │       └─ next(generator) → 提取 Layer 1 的 KV → 异步写 SSD
    │
    ├─ ... Layer 2-11 同理 ...
    │
    └─ forward_end
        └─ wait_for_save() ← 阻塞直到 12 层 × 3 请求全部写完
           总写入: 3 请求 × 12 层 × (2 × N × 768 × 2) bytes
           = (5+7+6) × 12 × 2 × 768 × 2 = 663,552 bytes ≈ 648 KB

══════════ Load 实例 (新请求 D 命中缓存) ══════════

  新请求: Request D = "Hello, my name is Sarah"
  LMCache 匹配: 前 5 个 token 命中 → 可加载 5 个 token 的 KV
  Scheduler: 为 D 分配 block #20, num_computed_tokens=5
            只需 Prefill 第 6 个 token "Sarah"

  start_load_kv(forward_context)
    │  从 SSD 启动异步读取 12 层的 KV 数据
    │  预取 Layer 0, 1: next(retriever) × 2
    │
  forward_start
    │
    ├─ wait_for_layer_load("layer.0")
    │   └─ inject: src (2, 5, 768) → kv_cache[:, [320..324], :]
    │      slot 320-324 现在包含 "Hello, my name is" 的 KV（来自 SSD）
    │
    ├─ Layer 0:
    │   ├─ QKV 投影: 只处理 "Sarah" (1 token)
    │   ├─ reshape_and_cache_flash: 新 token → slot 325
    │   ├─ Attention: Q[1] attend to K[6 tokens in slot 320-325]
    │   └─ FFN
    │
    ├─ wait_for_layer_load("layer.1") → inject → Layer 1 → ...
    │
    └─ ... Layer 2-11 同理 ...

  结果: Request D 的 Prefill 只需计算 1 个 token ("Sarah")，
        而不是 6 个，节省了 5/6 ≈ 83% 的 Prefill 计算。
```

### 10.6 数据量估算

对于 OPT-125m：

| 场景 | 每层数据量 | 全 12 层 | 说明 |
| --- | --- | --- | --- |
| Save Request A (5 tokens) | 2 × 5 × 768 × 2 = 15,360 B | **180 KB** | Prefill 后保存 |
| Save 全部 3 请求 (18 tokens) | 2 × 18 × 768 × 2 = 55,296 B | **648 KB** | 全部保存 |
| Load 5 tokens for Request D | 2 × 5 × 768 × 2 = 15,360 B | **180 KB** | 从 SSD 加载 |

OPT-125m 的 KV cache 很小，LMCache 的 overhead 大于收益。但对于实际模型：

| 模型 | num_kv_heads | head_size | 每 token 每层 KV | 1000 tokens × 80 层 |
| --- | --- | --- | --- | --- |
| OPT-125m | 12 | 64 | 3 KB | 36 MB |
| LLaMA-7B | 32 | 128 | 16 KB | 1.28 GB |
| LLaMA-70B | 8 (GQA) | 128 | 4 KB | 320 MB |

**LMCache 的价值在大模型 + 长序列场景下最为显著**：1000 个 token 的 LLaMA-7B KV cache 有 1.28 GB，如果能从 SSD 加载而不是重新 Prefill 计算，可以显著降低首次响应延迟（TTFT）。

---

## Section 11: 端到端数据流 ASCII 总图

```
═══════════════════════════════════════════════════════════════════════════
                     vLLM 数据生命周期完整图
═══════════════════════════════════════════════════════════════════════════

                          ┌─────────────────┐
                          │   User Prompts   │
                          │   3 × str        │
                          └────────┬────────┘
                                   │
                          ┌────────▼────────┐
                          │  Tokenization    │  CPU
                          │  str → list[int] │
                          └────────┬────────┘
                                   │
                          3 × list[int]: [5], [7], [6] tokens
                                   │
                          ┌────────▼────────┐
                          │   Scheduler      │  CPU
                          │  聚合 + Block分配 │
                          └────────┬────────┘
                                   │
                          SchedulerOutput: num_scheduled=[5,7,6], block_ids
                                   │
                   ════════════════╪═══════════════  CPU → GPU 边界
                                   │
                          ┌────────▼────────┐
                          │ _prepare_inputs  │  CPU→GPU
                          └────────┬────────┘
                                   │
              ┌────────────────────┼────────────────────┐
              │                    │                     │
     input_ids (18,)      positions (18,)       slot_mapping (18,)
        int32                int64                  int64
              │                    │                     │
              └────────────────────┼────────────────────┘
                                   │
                          ┌────────▼────────┐
                          │    Embedding     │  GPU
                          │  (18,) → (18,768)│
                          └────────┬────────┘
                                   │
                          hidden_states: (18, 768) fp16
                                   │
                          ┌────────▼────────┐
                          │  ×12 Transformer │  GPU
                          │     Layers       │
                          │                  │
                          │ ┌──────────────┐ │
                          │ │ QKV Proj     │ │  (18,768)→(18,2304)→Q/K/V
                          │ │ (18,12,64)×3 │ │
                          │ └──────┬───────┘ │
                          │        │         │
                          │ ┌──────▼───────┐ │
                          │ │ KV Cache     │ │  K,V → paged buffer
                          │ │ Write 18 slot│ │  via slot_mapping
                          │ └──────┬───────┘ │
                          │        │         │
                          │  ┌─────▼──────┐  │
                          │  │ Attention   │  │  Q×K/V → (18,768)
                          │  └─────┬──────┘  │
                          │        │         │
                          │  ┌─────▼──────┐  │
                          │  │   FFN       │  │  (18,768)→(18,3072)→(18,768)
                          │  └─────┬──────┘  │
                          │        │         │
                          └────────┼────────┘
                                   │
                          hidden_states: (18, 768) fp16
                                   │
                          ┌────────▼────────┐
                          │  logits_indices  │  [4, 11, 17]
                          │  提取最后 token   │
                          └────────┬────────┘
                                   │
                          selected: (3, 768) fp16
                                   │
                          ┌────────▼────────┐
                          │    LM Head       │  (3,768)×(50272,768).T
                          │  → (3, 50272)    │  float32
                          └────────┬────────┘
                                   │
                          logits: (3, 50272) fp32
                                   │
                          ┌────────▼────────┐
                          │    Sampling      │  temp/top_p/softmax
                          │  → (3, 1) int32  │  multinomial
                          └────────┬────────┘
                                   │
                   ════════════════╪═══════════════  GPU → CPU 边界
                                   │
                          ┌────────▼────────┐
                          │ EngineCoreOutput │  CPU
                          │ new_token_ids:   │
                          │  [287],[5765],   │
                          │  [3807]          │
                          └────────┬────────┘
                                   │
                          ┌────────▼────────┐
                          │ Detokenization   │  CPU
                          │ int → str        │
                          └────────┬────────┘
                                   │
                          " Alice", " Paris", " Python"
                                   │
                          ┌────────▼────────┐
                          │  RequestOutput   │
                          │  完整文本输出     │
                          └─────────────────┘

═══════════════════════════════════════════════════════════════════════════
LMCache 交互点:
  • Save: 每层 Attention 后 → extract_kv (gather by slot_mapping) → async SSD
  • Load: forward 前 start_load_kv → 每层前 wait + inject_kv (scatter by slot_mapping)
═══════════════════════════════════════════════════════════════════════════
```

---

## 附录：关键文件索引

| 文件 | 关键行号 | 用途 |
| --- | --- | --- |
| `vllm/v1/worker/gpu_model_runner.py` | L1458 `_prepare_inputs`, L1630 `logits_indices` | GPU 输入构造和 forward pass 编排 |
| `vllm/model_executor/models/opt.py` | L116 `OPTAttention.forward`, L170 `OPTDecoderLayer.forward`, L268 `OPTDecoder.forward` | OPT forward：embedding, QKV, attention, FFN |
| `vllm/v1/attention/backends/flash_attn.py` | L107-116 `get_kv_cache_shape` | KV cache shape `(2, num_blocks, block_size, num_kv_heads, head_size)` |
| `vllm/v1/worker/gpu_input_batch.py` | — | InputBatch 数据结构：token_ids, block_table 等 |
| `vllm/v1/sample/sampler.py` | L67 `forward`, L119 `sampled.to(int32)`, L126 `unsqueeze(-1)` | Sampler — logits → sampled_token_ids `(N,1)` int32 |
| `vllm/v1/engine/__init__.py` | L56 `EngineCoreRequest`, L141 `EngineCoreOutput` | 引擎数据结构定义 |
| `vllm/distributed/kv_transfer/kv_connector/v1/lmcache_connector.py` | L126 `start_load_kv`, L156 `save_kv_layer` | LMCache save/load KV 顶层接口 |
| `vllm/distributed/kv_transfer/kv_connector/v1/example_connector.py` | L123 `inject_kv_into_layer`, L220 `extract_kv_from_layer` | inject/extract 参考实现 |
| `vllm/distributed/kv_transfer/kv_connector/v1/lmcache_integration/vllm_v1_adapter.py` | — | LMCache native 适配器实现 |
| `vllm/v1/core/block_pool.py` | — | Block 分配与回收 |