# Inside vLLM: Anatomy of a High-Throughput LLM Inference System

# **LLM Engine & Engine Core**

- 我们首先以basic.py为例：
    
    ```python
    from vllm import LLM, SamplingParams
    
    # Sample prompts.
    prompts = [
        "Hello, my name is",
        "The president of the United States is",
        "The capital of France is",
        "The future of AI is",
    ]
    # Create a sampling params object.
    sampling_params = SamplingParams(temperature=0.8, top_p=0.95)
    
    def main():
        # Create an LLM.
        llm = LLM(model="facebook/opt-125m")
        # Generate texts from the prompts.
        # The output is a list of RequestOutput objects
        # that contain the prompt, generated text, and other information.
        outputs = llm.generate(prompts, sampling_params)
        # Print the outputs.
        print("\nGenerated Outputs:\n" + "-" * 60)
        for output in outputs:
            prompt = output.prompt
            generated_text = output.outputs[0].text
            print(f"Prompt:    {prompt!r}")
            print(f"Output:    {generated_text!r}")
            print("-" * 60)
    
    if __name__ == "__main__":
        main()
    
    ```
    
    - 这个例子的基本情况为：
        - offline：用的是LLM类而不是启动server，本身是只run 一次的offline模式
        - synchronous(单进程)：环境变量 VLLM_ENABLE_V1_MULTIPROCESSING="0”
            - 如果是多进程的话，主进程可以用来处理很多网络请求，然后子进程来专门跑enginecore
            - 这里是单进程，所以网络请求和enginecore都是主进程在跑，就会导致阻塞
        - V1 引擎：环境变量 VLLM_USE_V1="1"
        - single_GPU: LLM() 的默认参数 tensor_parallel_size=1，没有设置任何并行参数
        - standard Transformer: 标准Transformer
    - 在这个简单的例子里面，我们做了2件事情：
        1. 例化了一个LLM类
        2. 然后call generate

## LLM Engine Constructor

- 代码文件: `vllm/vllm/v1/engine/llm_engine.py`
1. vllmConfig: 第63行
    - `self.vllm_config = vllm_config`
    - 所有配置的总入口，包含模型配置、缓存配置、并行配置等。它从 LLM(model="xxx") 的参数创建而来（在 [llm.py](http://llm.py/) 中通过 EngineArgs →create_engine_config() 生成）。
2. InputProcessor（输入处理器）第98-99行
    
    ```python
    # Convert TokPrompt --> EngineCoreRequest.
    self.input_processor = InputProcessor(self.vllm_config, renderer)
    ```
    
    - 作用：把你传入的原始字符串（比如 "Hello, my name is"）经过校验、分词（tokenization），转换成引擎能理解的 EngineCoreRequest。
    - "Hello, my name is" → InputProcessor → EngineCoreRequest(token_ids=[15496, 11, 616, 1438, 318], ...)
3. EngineCoreClient（引擎核心客户端）第109-116行
    
    ```python
    EngineCore (gets EngineCoreRequests and gives EngineCoreOutputs)
    self.engine_core = EngineCoreClient.make_client(
    	multiprocess_mode=multiprocess_mode,
    	asyncio_mode=False,
    	vllm_config=vllm_config,
    	executor_class=executor_class,
    	log_stats=self.log_stats,
    )
    ```
    
    - 这是实际干活的核心。make_client 是一个工厂方法，根据 multiprocess_mode 决定创建哪种客户端：
        - multiprocess_mode=False → InprocClient（单进程，直接调用 EngineCore）
        - multiprocess_mode=True → MPClient（多进程，通过 IPC 和子进程通信）
    - 在我们的 VLLM_ENABLE_V1_MULTIPROCESSING="0" 配置下，用的就是 InprocClient。
4. OutputProcessor（输出处理器）第101-107行
    
    ```python
    Converts EngineCoreOutputs --> RequestOutput.
    self.output_processor = OutputProcessor(
    	renderer.tokenizer,
    	log_stats=self.log_stats,
    	...
    )
    ```
    
    - 作用：把引擎核心返回的原始输出 EngineCoreOutputs（token ids）反分词（detokenize），转换成用户能看到的
    RequestOutput（包含可读的文本）。

## Engine Core

![[engine_constructor.png]]

- `vllm/v1/engine/core.py:80`
- 核心代码在构造函数里依次创建了三个子组件：
    1. **Model Executor（模型执行器）[`core.py](http://core.py/) 第107行`**
        
        ```python
        self.model_executor = executor_class(vllm_config)
        ```
        
        在我们的单 GPU 场景下，executor_class 就是 UniProcExecutor。看它的初始化（uniproc_executor.py:27）：
        
        ```python
        class UniProcExecutor(Executor):
        	def _init_executor(self) -> None:
        		self.driver_worker = WorkerWrapperBase(rpc_rank=0)   # 创建一个 Worker
        		...
        		self.driver_worker.init_worker(all_kwargs=[kwargs])   # 初始化 worker
        		self.driver_worker.init_device()                      # 绑定 GPU (cuda:0)
        		self.driver_worker.load_model()                       # 加载模型权重
        ```
        
        - 就一个 Worker，一张 GPU，很直接。后面升级到 MultiProcExecutor 才会有多个 Worker 跨多张 GPU。执行推理时调用：
            - `uniproc_executor.py 第97行`
                
                ```python
                def execute_model(self, scheduler_output, ...):
                	return self.collective_rpc("execute_model", args=(scheduler_output,), ...)
                ```
                
    2. **Structured Output Manager（结构化输出管理器）[`core.py](http://core.py/) 第122行`** 
        
        ```python
        self.structured_output_manager = StructuredOutputManager(vllm_config)
        ```
        
        - 用于 guided decoding（比如强制输出合法 JSON）
    3. **Scheduler（调度器）[`core.py](http://core.py/) 第124-147行`**
        
        ```python
        Scheduler = vllm_config.scheduler_config.get_scheduler_cls()
        	self.scheduler = Scheduler(
        	vllm_config=vllm_config,
        	kv_cache_config=kv_cache_config,
        	structured_output_manager=self.structured_output_manager,
        	...
        )
        ```
        
        - Scheduler 是最复杂的组件，内部又包含三个关键部分：
            - **3a. 调度策略（Policy）**
                
                ```python
                vllm/v1/core/sched/scheduler.py:151-152：
                self.policy = SchedulingPolicy(self.scheduler_config.policy)
                ```
                
                - 在 request_queue.py:13-17 定义了两种策略：
                    
                    ```python
                    class SchedulingPolicy(Enum):
                    FCFS = "fcfs"        # 先来先服务（默认）
                    PRIORITY = "priority" # 按优先级
                    ```
                    
            - **3b. Waiting 和 Running 队列 `scheduler.py:158-159：`**
                
                ```python
                self.waiting = create_request_queue(self.policy)  # 等待队列
                self.running: list[Request] = []                  # 正在运行的请求
                ```
                
                create_request_queue 根据策略创建不同的队列实现（request_queue.py:201）：
                
                - FCFS → FCFSRequestQueue（基于 deque，先进先出）
                - PRIORITY → PriorityRequestQueue（基于 heapq 小顶堆，priority 值小的优先）
            - **3c. KV Cache Manager**
                - [scheduler.py](http://scheduler.py/) 内部会创建 KVCacheManager（kv_cache_manager.py:94），而 KVCacheManager 的核心是 BlockPool（block_pool.py:128）：`block_pool.py 第166行`
                    
                    ```python
                    self.free_block_queue = FreeKVCacheBlockQueue(self.blocks)
                    ```
                    
                    - free_block_queue 就是那个空闲 block 池。分配 block 时从队列左边取，释放时放回队列：
                - 分配 block（block_pool.py 第314行）:
                    
                    ```python
                    ret = self.free_block_queue.popleft_n(num_blocks)
                    ```
                    
                - 释放 block（block_pool.py 第401行）
                    
                    ```python
                    self.free_block_queue.append_n(
                    	[block for block in blocks_list if block.ref_cnt == 0 ...]
                    )
                    ```
                    
                - Block size的计算：2 (key/value) * `block_size` (default=16) * `num_kv_heads` * `head_size` * `dtype_num_bytes` (e.g. 2 for bf16)

### Model Executor初始化

1. **Init Device (gpu_worker.py:219)**
    - **1a. 绑定 CUDA 设备 + 检查 dtype `gpu_worker.py 第254-257行`**
        
        ```python
        self.device = torch.device(f"cuda:{self.local_rank}")  # 比如 "cuda:0"
        current_platform.set_device(self.device)
        current_platform.check_if_supports_dtype(self.model_config.dtype)  # 检查 bf16 是否支持
        ```
        
    - **1b. 检查 VRAM 是否足够 `gpu_worker.py 第282-283行`**
        
        ```python
        self.init_snapshot = MemorySnapshot(device=self.device)  # 拍一张显存快照
        self.requested_memory = request_memory(init_snapshot, self.cache_config)
        ```
        
        - 根据 gpu_memory_utilization (默认0.9) 计算出可以用多少显存
    - **1c. 初始化分布式设置 `gpu_worker.py 第263-269行`**
        
        ```python
        init_worker_distributed_environment(
        	self.vllm_config, self.rank,
        	self.distributed_init_method, self.local_rank, ...
        )
        ```
        
        - 初始化 DP/TP/PP 等通信组（单 GPU 时基本是空操作）
    - **1d. 创建 ModelRunner `gpu_worker.py 第305-310行`**
        
        ```python
        self.model_runner = GPUModelRunnerV1(self.vllm_config, self.device)
        ```
        
        - ModelRunner 是真正持有模型、sampler、KV cache 引用和 forward-pass buffer 的对象。它内部还会创建 InputBatch（CPU 侧的 buffer，用于存放 input_ids、positions、block tables 等）。
    1. **Load Model (gpu_worker.py:318)**
        
        ```python
        def load_model(self) -> None:
        	with self._maybe_get_memory_pool_context(tag="weights"):
        	self.model_runner.load_model(...)
        ```
        
        - 进入 `gpu_model_runner.py:4123`，核心又委托给了 `base_loader.py:42`：`base_loader.py 第52-76行`
            
            ```python
            with set_default_torch_dtype(model_config.dtype):    # 设置 dtype (如 bf16)
            with target_device:
            	model = initialize_model(...)                 # ① 实例化模型架构
            	self.load_weights(model, model_config)            # ② 加载权重
            	process_weights_after_loading(model, ...)          # ③ 后处理（量化等）
            	return model.eval()                                   # ④ 切换到推理模式
            ```
            
            对应作者说的四步：
            
            ```python
            ┌───────────────┬───────────────────────────────┬───────────────────────────────────────┐
            │     步骤       │             代码              │                 说明                   │
            ├───────────────┼───────────────────────────────┼───────────────────────────────────────┤
            │ 实例化架构      │ initialize_model(...)         │ 创建空的模型结构（如 OPTForCausalLM）    │
            ├───────────────┼───────────────────────────────┼───────────────────────────────────────┤
            │ 加载权重       │ self.load_weights(model, ...) │ 从 HuggingFace 下载并填充权重            │
            ├───────────────┼───────────────────────────────┼───────────────────────────────────────┤
            │ eval 模式      │ model.eval()                  │ 关闭 dropout 等训练行为                 │
            ├───────────────┼───────────────────────────────┼───────────────────────────────────────┤
            │ torch.compile │ 后续在 warmup 阶段可选执行       │ 编译优化（如果开启）                     │
            └───────────────┴───────────────────────────────┴───────────────────────────────────────┘
            ```
            
    2. **Initialize KV Cache (engine/core.py:226)**
        - 这是最复杂的一步，由 EngineCore._initialize_kv_caches() 驱动：
        - 3a. 获取每层的 KV cache spec [`core.py](http://core.py/) 第232行`
            
            ```python
            kv_cache_specs = self.model_executor.get_kv_cache_specs()
            ```
            
            - 对于标准 transformer，每层返回 FullAttentionSpec（包含 num_kv_heads、head_size 等信息）。对于 Jamba 这种混合模型，某些层可能是 MambaSpec。
        - 3b. profiling：跑 dummy forward pass，算出可用显存 [`core.py](http://core.py/) 第248行`
            
            ```python
            available_gpu_memory = self.model_executor.determine_available_memory()
            ```
            
            - 进入 gpu_worker.py:332：
                
                ```python
                def determine_available_memory(self) -> int:
                	# 跑一次 dummy forward pass，测量峰值显存
                	with memory_profiling(self.init_snapshot, weights_memory=...) as profile_result:
                	self.model_runner.profile_run()           # ← dummy forward pass
                ```
                
                ```python
                  # 计算剩余可用于 KV cache 的显存
                  self.available_kv_cache_memory_bytes = (
                      self.requested_memory - profile_result.non_kv_cache_memory
                  )
                ```
                
                - 逻辑就是：总可用显存 - 模型权重 - 激活值峰值 = 剩余给 KV cache 的空间。
            - 3c. 分配 KV cache tensor 并绑定到 attention 层 [`core.py](http://core.py/) 第275行`
                
                ```python
                self.model_executor.initialize_from_config(kv_cache_configs)
                ```
                
                进入 gpu_worker.py:445 → gpu_model_runner.py:6046：
                
                ```python
                def initialize_kv_cache(self, kv_cache_config):
                	self.initialize_attn_backend(kv_cache_config)    # ① 设置 FlashAttention 后端
                	kernel_block_sizes = self._prepare_kernel_block_sizes(...)
                	self.initialize_metadata_builders(...)            # ② 准备 attention metadata
                	kv_caches = self.initialize_kv_cache_tensors(     # ③ 分配 GPU 上的 KV cache tensor
                		kv_cache_config, kernel_block_sizes
                	)
                ```
                
                其中 initialize_kv_cache_tensors（第5963行）做的就是：
                
                ```python
                kv_cache_raw_tensors = self._allocate_kv_cache_tensors(...)   # 分配原始 tensor
                kv_caches = self._reshape_kv_cache_tensors(...)                # reshape 成正确形状
                bind_kv_cache(kv_caches, ...)                                  # 绑定到各 attention 层
                ```
                
            - 3d. CUDA Graph 捕获（除非 --enforce-eager）`在 gpu_worker.py:464`：
                
                ```python
                def compile_or_warm_up_model(self) -> None:
                	...
                	if not self.model_config.enforce_eager:
                		cuda_graph_memory_bytes = self.model_runner.capture_model()  # 捕获 CUDA graph
                ```
                
                进入 gpu_model_runner.py:5189：
                
                ```python
                def capture_model(self) -> int:
                	set_cudagraph_capturing_enabled(True)
                	with freeze_gc(), graph_capture(device=self.device):
                		for runtime_mode, batch_descs in self.cudagraph_dispatcher.get_capture_descs():
                			self._capture_cudagraphs(batch_descriptors=batch_descs, ...)
                ```
                
                对每个 warmup batch size，跑一次 dummy forward pass 并记录成 CUDA graph。之后真正推理时直接 replay 这些图，省掉了逐个 kernel launch 的开销。
                
    - **总结：整个初始化流程**
        
        ```python
        UniProcExecutor._init_executor()
        │
        ├── ① init_device()                          gpu_worker.py:219
        │   ├── 绑定 cuda:0
        │   ├── 检查 dtype (bf16)
        │   ├── 显存快照 (MemorySnapshot)
        │   ├── 初始化分布式通信
        │   └── 创建 ModelRunner (持有 buffer、sampler 等)
        │
        ├── ② load_model()                           gpu_worker.py:318
        │   ├── initialize_model()  → 实例化空模型架构
        │   ├── load_weights()      → 加载权重
        │   └── model.eval()        → 推理模式
        │
        └── ③ _initialize_kv_caches()                [core.py:226](http://core.py:226/) (由 EngineCore 调用)
        		├── get_kv_cache_specs()     → 每层的 KV cache 规格
        		├── determine_available_memory()
        		│   └── profile_run()        → dummy forward pass 测显存
        		├── initialize_kv_cache()
        		│   ├── 设置 FlashAttention 后端
        		│   ├── 分配 KV cache tensor (GPU)
        		│   └── bind 到各 attention 层
        		└── capture_model()          → 捕获 CUDA graph (除非 enforce_eager)
        ```
        

### Model_executor generate() 部分

![[engine_loop.png]]

- **第一阶段：喂请求进引擎**
    - **用户调用 llm.generate(prompts, sampling_params)，调用链如下：**
    - **总起：generate → _run_completion → _render_and_run_requests; `llm.py:1874-1881`：**
        
        ```python
        def _render_and_run_requests(...):
        	self.**_render_and_add_requests**(...)   # 先把所有请求加入引擎
        	return self.**_run_engine**(use_tqdm=...)  # 然后跑引擎循环
        ```
        
        - **_render_and_add_requests**
            1. **`_render_and_add_requests()`中：逐个添加请求; `llm.py:1894-1904`，对每个 prompt 调用 `_add_request`：**
                
                ```python
                for i, prompt in enumerate(prompts):
                	request_id = self._add_request(prompt, params[i], priority=...)
                ```
                
                - `_add_request`（[`llm.py:1912`](http://llm.py:1912/)）做的事：
                    
                    ```python
                    def _add_request(self, prompt, params, ...):
                    	request_id = str(next(self.request_counter))     # ① 生成唯一 request_id ("0", "1", ...)
                    	return self.llm_engine.add_request(
                    		request_id, prompt, params, ...              # ② 交给 LLMEngine
                    	)
                    ```
                    
            2. **`_render_and_add_requests()` 中call** `add_request`**：LLMEngine.add_request → InputProcessor → EngineCore; `llm_engine.py:219` 中（上一节讲过的）：**
                
                ```python
                def add_request(self, request_id, prompt, params, ...):
                	# ① **InputProcessor**: 分词、校验 → EngineCoreRequest
                	request = self.input_processor.process_inputs(
                		request_id, prompt, params, arrival_time, ...
                	)
                	**# ② 交给 EngineCore
                	self.engine_core.add_request(request)**
                ```
                
            3. **EngineCore → Scheduler.add_request → waiting 队列; [`core.py:288`](http://core.py:288/)：**
                
                ```python
                def add_request(self, request, ...):
                	self.scheduler.add_request(request)
                ```
                
                - [`scheduler.py:1674`](http://scheduler.py:1674/)，关键一行：
                    
                    ```python
                    def add_request(self, request: Request) -> None:
                    	**self.waiting.add_request(request)          # 加入等待队列**
                    	self.requests[request.request_id] = request
                    ```
                    
                    - 如果是 FCFS 策略 → `deque.append(request)`（追加到队尾）
                    - 如果是 PRIORITY 策略 → `heapq.heappush(heap, request)`（按优先级入堆）
    - **第二阶段：Engine Loop（引擎循环）：**所有请求喂完后，进入 **`_run_engine`**（[llm.py:1933](http://llm.py:1933/)）：
        
        ```python
        def _run_engine(self, ...):
        	outputs = []
        	while self.llm_engine.has_unfinished_requests():   # 还有未完成的请求？
        		step_outputs = **self.llm_engine.step()**           # 执行一步
        		for output in step_outputs:
        			if output.finished:
        				outputs.append(output)                  # 收集完成的结果
        	return sorted(outputs, key=lambda x: int(x.request_id))
        ```
        
        - 每个 `step()` 内部（`llm_engine.py:297`）调用 engine_core.get_output() → 最终走到 EngineCore.step()（[core.py:375](http://core.py:375/)），包含 三个阶段：
            - **Stage 1: Schedule（调度）**
                
                ```python
                # [core.py](http://core.py/) 第386行 
                scheduler_output = self.scheduler.schedule()
                ```
                
                - `scheduler.py:318` 的调度算法核心逻辑：
                    
                    ```python
                    def schedule(self) -> SchedulerOutput:
                    	# 注意：没有独立的 "prefill阶段" 或 "decode阶段"
                    	# 每个请求只有 num_computed_tokens 和 num_tokens_with_spec
                    	# 调度器尽量让 num_computed_tokens 追上 num_tokens_with_spec
                    	token_budget = self.max_num_scheduled_tokens
                    	
                      # ① 先调度正在 RUNNING 的请求（decode）
                      while req_index < len(self.running) and token_budget > 0:
                          request = self.running[req_index]
                          ...
                    
                      # ② 再从 WAITING 队列取新请求（prefill）
                      while self.waiting and token_budget > 0:
                          request = self.waiting.pop_request()
                          ...
                    ```
                    
                    - 决定哪些请求参与本次 forward pass，分配 KV cache block，产出 SchedulerOutput。
                    - `num_tokens_with_spec`是vllm调用小模型推测出来的
            - **Stage 2: Forward Pass（模型执行 + 采样）** [`core.py](http://core.py/) 第387行`
                
                ```python
                future = self.model_executor.execute_model(scheduler_output, non_block=True)
                ...
                model_output = future.result()   # GPU 上跑 forward pass + 采样
                ```
                
                - 把调度器选出的 token 送入 GPU，执行 forward pass，采样得到新 token。
            - **Stage 3: Postprocess（后处理）**[`core.py](http://core.py/) 第400行`
                
                ```python
                engine_core_outputs = self.scheduler.update_from_output(
                	scheduler_output, model_output
                )
                ```
                
                - `scheduler.py:1254` 中，对每个请求：
                    
                    ```python
                    for req_id, num_tokens_scheduled in num_scheduled_tokens.items():
                    	request = self.requests.get(req_id)
                    	generated_token_ids = sampled_token_ids[req_index]
                    ```
                    
                - 把采样到的 token 追加到 request
                    
                    ```python
                      request.append_output_token_ids(generated_token_ids)
                      request.num_computed_tokens += ...
                    ```
                    
                - 检查停止条件
                    
                    ```python
                    	stopped = check_stop(request, self.max_model_len)
                      if stopped:
                          # 清理：回收 KV cache blocks，从 running 中移除
                          ...
                    ```
                    
                    - 停止条件（sched/utils.py:40）
                        
                        ```python
                        def check_stop(request, max_model_len) -> bool:
                        	last_token_id = request.output_token_ids[-1]
                          # ① EOS token
                          if last_token_id == sampling_params.eos_token_id:
                              request.status = FINISHED_STOPPED
                              return True
                        
                          # ② 命中 stop_token_ids
                          if last_token_id in sampling_params.stop_token_ids:
                              request.status = FINISHED_STOPPED
                              return True
                        
                          # ③ 超出长度限制（max_model_len 或 max_tokens）
                          if request.num_tokens >= max_model_len \\
                             or request.num_output_tokens >= request.max_tokens:
                              request.status = FINISHED_LENGTH_CAPPED
                              return True
                        
                          return False
                        ```
                        
    - **总结：完整流程**
        
        ```python
        llm.generate(["Hello, my name is", "The president is"])
        │
        ├── Phase 1: 喂请求
        │   for each prompt:
        │   ├── request_id = "0", "1", ...         # [llm.py:1923](http://llm.py:1923/)
        │   ├── InputProcessor.process_inputs()     # 分词 → EngineCoreRequest
        │   └── scheduler.add_request(request)      # 入 waiting 队列
        │       └── waiting.append(request)         # FCFS: deque.append
        │                                           # PRIORITY: heapq.heappush
        │
        ├── Phase 2: 引擎循环
        │   while has_unfinished_requests():        # [llm.py:1953](http://llm.py:1953/)
        │   │
        │   │   ┌── step() ──────────────────────────────────────┐
        │   │   │                                                 │
        │   │   │  ① Schedule                                     │
        │   │   │     先调度 running 请求 (decode)                 │
        │   │   │     再从 waiting 取新请求 (prefill)              │
        │   │   │     分配 KV cache blocks                        │
        │   │   │                                                 │
        │   │   │  ② Forward Pass                                 │
        │   │   │     GPU 执行 forward pass → 采样新 token         │
        │   │   │                                                 │
        │   │   │  ③ Postprocess                                  │
        │   │   │     追加新 token 到 request                      │
        │   │   │     check_stop: EOS? stop_token? 超长?           │
        │   │   │     完成的请求 → 回收 KV cache blocks            │
        │   │   │                                                 │
        │   │   └─────────────────────────────────────────────────┘
        │   │
        │   └── 收集 finished outputs
        │
        └── return sorted(outputs)
        ```
        

### Scheduler

- Scheduler 调度核心 ([`scheduler.py:318](http://scheduler.py:318/) schedule()`)
    - 总体结构
        
        ```jsx
        def schedule(self) -> SchedulerOutput:
        	token_budget = self.max_num_scheduled_tokens  # 本轮最多处理多少 token
          # ① 先调度 RUNNING 请求（decode 为主）
          while req_index < len(self.running) and token_budget > 0:
              ...
        
          # ② 再调度 WAITING 请求（prefill）
          while self.waiting and token_budget > 0:
              ...
        ```
        
        - V1 的关键设计：在同一个 step 里可以同时处理 decode 和 prefill 请求，共享一个 token_budget。decode
        先调度，剩余预算给 prefill。
- **Part 1: 调度 RUNNING 请求（decode）`scheduler.py:353-488`：**
    
    ```python
    # 第353行
    # First, schedule the RUNNING requests.
    while req_index < len(self.running) and token_budget > 0:
    	request = self.running[req_index]
    ```
    
    - 对每个 running 请求：
        - **Step 1 — 算本次需要计算多少 token：**
            
            ```python
              # 第374行
              num_new_tokens = (
                  request.num_tokens_with_spec      # 总 token 数（含推测的token）
                  + request.num_output_placeholders
                  - request.num_computed_tokens      # 已计算的
              )
              num_new_tokens = min(num_new_tokens, token_budget)
            ```
            
            - 普通 decode 时 num_new_tokens = 1（上一步采样了 1 个新 token）。投机解码时可能 > 1。
        - **Step 2 — 调用 kv_cache_manager.allocate_slots 分配 KV cache block：**
            
            ```python
              # 第433行
              new_blocks = self.kv_cache_manager.allocate_slots(
                  request, num_new_tokens, ...
              )
            ```
            
            - 如果分配失败（new_blocks is None），说明显存不够，进入抢占逻辑：
                
                ```python
                  # 第444行
                  if new_blocks is None:
                      # PRIORITY 策略：踢掉优先级最低的请求
                      if self.policy == SchedulingPolicy.PRIORITY:
                          preempted_req = max(self.running,
                              key=lambda r: (r.priority, r.arrival_time))
                          self.running.remove(preempted_req)
                      else:
                          # FCFS 策略：踢掉最后加入的请求
                          preempted_req = self.running.pop()
                
                      self._preempt_request(preempted_req, ...)  # 回收 KV cache blocks
                ```
                
            - 抢占后重试分配，直到成功或无请求可踢。
            - 注意，这里的抢占发生于decode之间，因为decode本身对Memory的需求线性增加，所以如果同时有很多request的话就会导致memory的总和超出现有的memory，从而触发驱逐
        - **Step 3 — 更新 token_budget：**
            
            ```python
              # 第487行
              token_budget -= num_new_tokens
            ```
            
- **Part 2: 调度 WAITING 请求（prefill）**`scheduler.py:531-750`：
    
    ```python
    # 第531行
    # Next, schedule the WAITING requests.
    
    while self.waiting and token_budget > 0:
    	if len(self.running) == self.max_num_running_reqs:
    		break                               # 达到最大并发请求数
    request = self.waiting.peek_request()
    ```
    
    - 对每个 waiting 请求：
        - **Step 1 — 获取已缓存的 block（prefix caching）：**
            
            ```python
              # 第603行
              new_computed_blocks, num_new_local_computed_tokens = (
                  self.kv_cache_manager.get_computed_blocks(request)
              )
              # 没有 prefix caching 时，返回 0
            ```
            
        - **Step 2 — 算需要计算多少 token：**
            
            ```python
              # 第655行
              num_new_tokens = request.num_tokens - num_computed_tokens
              num_new_tokens = min(num_new_tokens, token_budget)
              # chunked prefill: 如果 token 太多可能只算一部分
            ```
            
        - **Step 3 — 分配 KV cache block：**
            
            ```python
              # 第722行
              new_blocks = self.kv_cache_manager.allocate_slots(
                  request, num_new_tokens, ...
              )
              if new_blocks is None:
                  break                   # 分配失败，停止调度新请求
            ```
            
            - **注意：对 waiting 请求分配失败时不会抢占，只是停止调度。**
        - **Step 4 — 把request从 waiting 移到 running：**
            
            ```python
              # 第762行（继续往下读的话）
              self.waiting.pop_request()
              self.running.append(request)
              request.status = RequestStatus.RUNNING
              scheduled_new_reqs.append(request)
              token_budget -= num_new_tokens
            ```
            
- **allocate_slots 内部做了什么 (kv_cache_manager.py:206)**
    - 注释里有个很好的 ASCII 图展示了 block 布局：
        
        ```python
                ----------------------------------------------------------------------
                | < comp > | < new_comp > | < ext_comp >  | < new >  | < lookahead > |
                ----------------------------------------------------------------------
                                                          |   < to be computed >     |
                ----------------------------------------------------------------------
                                          |            < to be allocated >           |
                ----------------------------------------------------------------------
                                          | < to be cached (roughly, |
                                          | details below)>          |
                ----------------------------------------------------------------------
                | Prefix-cached tokens from either vLLM   |
                | or connector. Can be safely removed if  |
                | they are outside sliding window.        |
                ----------------------------------------------------------------------
                |   < cached by vLLM >    | not cached by |
                                          | vLLM, but     |
                | ref_cnt  | ref_cnt not  | cached by     |
                | increased| increased yet| connector     |
                ----------------------------------------------------------------------
        ```
        
        - 解释
            
            ```python
            |  comp  | new_comp | ext_comp |   new   | lookahead |
            缩写: comp
            全称: request.num_computed_tokens
            含义: 之前的 step 已经算过的 token，KV cache 已在 GPU 上
            ────────────────────────────────────────
            缩写: new_comp
            全称: num_new_computed_tokens
            含义: 本次刚发现命中了本地 prefix cache 的 token，不需要重新算
            ────────────────────────────────────────
            缩写: ext_comp
            全称: num_external_computed_tokens
            含义: 由外部 KV connector（P/D 分离架构）提供的 token，不在本地 GPU
            ────────────────────────────────────────
            缩写: new
            全称: num_new_tokens
            含义: 本次 step 真正需要 GPU 计算的 token
            ────────────────────────────────────────
            缩写: lookahead
            全称: num_lookahead_tokens
            含义: 给投机解码预留的 slot（可能被用到也可能不用）
            ```
            
            - 用具体例子来理解
                - **场景1：假设一个请求有 prompt = 80 个 token，之前没跑过，block_size = 16：**
                    
                    ```python
                    场景 1：最简单——没有任何 cache，没有投机
                    |                    new (80)                        |
                    |  block1  |  block2  |  block3  |  block4  | block5 |
                    ```
                    
                    - comp = 0，new_comp = 0，ext_comp = 0，lookahead = 0
                    - 需要分配 ceil(80/16) = 5 个 block
                    - 需要计算 80 个 token（完整 prefill）
                - **场景 2：有 prefix caching**
                    - 假设用户之前用过相同的 system prompt（前 48 个 token），本地 cache 命中了：
                    
                    ```python
                    |    comp (0)    | new_comp (48) |        new (32)        |
                    																 |   to be computed (32)  |
                    																 |   to be allocated (32) |
                    ```
                    
                    - new_comp = 48：这 48 个 token 的 KV cache 已经存在于 GPU 上（prefix cache 命中），只需增加
                    ref_cnt，不需要重新计算
                    - new = 32：只需真正计算后面 32 个 token
                    - 只需分配 ceil(32/16) = 2 个新 block（前 3 个 block 直接复用）
                - **场景 3：P/D 分离 + prefix caching**
                    - Prefill 节点算完 KV cache 后，通过 connector 传给 Decode 节点：
                    
                    ```python
                    | comp (0) | new_comp (32) | ext_comp (16) |   new (32)   |
                    																					 | to compute   |
                    													 |         to be allocated      |
                    ```
                    
                    - new_comp = 32：本地 prefix cache 命中
                    - ext_comp = 16：这些 token 的 KV cache 不在本地，由远程 connector 提供。需要分配 block 但不需要本地 GPU
                    计算
                    - new = 32：真正要 GPU 计算的
                - **场景 4：decode + 投机解码**
                    - 请求已经跑了 70 个 token，投机解码猜了 3 个 token：
                    
                    ```python
                    |         comp (70)           | new (1) | lookahead (3) |
                    															| compute |    预留 slot   |
                    															|    to be allocated      |
                    ```
                    
                    - comp = 70：之前已经算好的
                    - new = 1：上一步采样的 1 个新 token
                    - lookahead = 3：给投机解码预留的 3 个 slot
            - **图中的分层关系**
            
            ```python
            原图有 5 层，每层代表一个视角：
            第1层：token 的来源分类
            | comp | new_comp | ext_comp | new | lookahead |
            
            第2层：哪些需要 GPU 计算？
            | ← 只有 new + lookahead 需要计算 |
            
            第3层：哪些需要分配新 block？
            | ← ext_comp + new + lookahead 都需要分配 |
            （new_comp 不需要，因为已经在 cache 里了）
            
            第4层：哪些需要缓存 block hash（给 prefix caching 用）？
            | ← ext_comp + new 需要缓存 |
            （lookahead 不缓存，因为可能被拒绝）
            
            第5层：prefix cache 的 ref_cnt 状态
            | ref_cnt    | ref_cnt not  | not cached |
            | increased  | increased yet| by vLLM    |
            ```
            
            最后一层特别说明：
            
            - ref_cnt increased（comp 部分）：之前已经增加了引用计数，这些 block 不会被误回收
            - ref_cnt not increased yet（new_comp 部分）：刚命中 prefix cache，还没增加引用计数，allocate_slots
            里会处理
            - not cached by vLLM, but cached by connector（ext_comp）：本地没有，需要从远程拉取
- **allocate_slots()核心三步：**
    1.  计算需要多少个新 block：
        
        ```python
        # 第326行
        num_blocks_to_allocate = self.coordinator.get_num_blocks_to_allocate(
        	request_id=request.request_id,
        	num_tokens=num_tokens_need_slot,  # 总共需要 slot 的 token 数
        	...
        )
        ```
        
        - 比如图中的例子：10 个 token，block_size=4，需要 ceil(10/4) = 3 个 block。
    2. 检查是否有足够的 free block：
        
        ```python
        # 第336行
        if num_blocks_to_allocate > self.block_pool.get_num_free_blocks():
        	return None   # 不够，分配失败
        ```
        
    3. 从 free_block_queue 取出 block：
        
        ```python
        # 第353行
        new_blocks = self.coordinator.allocate_new_blocks(
        	request.request_id, num_tokens_need_slot, ...
        )
        ```
        
        - 这个函数最终会调到 `block_pool.py:314`：
            
            ```python
            ret = self.free_block_queue.popleft_n(num_blocks)
            ```
            
            - 这个函数从双向链表左边取出 n 个 block，每个 block 的 ref_cnt 设为 1。
- **整体流程图**

```python
schedule()
│
├── ① 调度 RUNNING 请求 (decode 优先)
│   for each running request:
│   │   num_new_tokens = num_tokens_with_spec - num_computed_tokens
│   │   │                (通常 decode = 1)
│   │   ▼
│   │   kv_cache_manager.allocate_slots(request, num_new_tokens)
│   │   │
│   │   ├── 成功 → token_budget -= num_new_tokens
│   │   └── 失败 → 抢占低优先级请求，回收 block，重试
│   │
│
├── ② 调度 WAITING 请求 (prefill)
│   while waiting 队列非空 and token_budget > 0:
│   │   request = waiting.peek()
│   │   num_computed = get_computed_blocks()   # prefix cache 命中
│   │   num_new_tokens = request.num_tokens - num_computed
│   │   num_new_tokens = min(num_new_tokens, token_budget)  # chunked prefill
│   │   │
│   │   kv_cache_manager.allocate_slots(request, num_new_tokens)
│   │   │
│   │   ├── 成功 → waiting.pop() → running.append()
│   │   │          request.status = RUNNING
│   │   │          token_budget -= num_new_tokens
│   │   └── 失败 → break（不抢占，停止调度新请求）
│
└── return SchedulerOutput (谁被调度了、新分配了哪些 block)
```

- 关键点总结：
    - decode 优先：先保证正在运行的请求能继续，再接受新请求
    - 混合调度：prefill 和 decode 共享 token_budget，可以在同一个 step 里混跑
    - 抢占只发生在 running 内部：显存不够时踢掉低优先级的 running 请求；waiting 请求分配失败则直接停止，不踢人

### Forward Pass 的 5 个步骤

- 入口在 gpu_model_runner.py:3316 的 execute_model()。
- **Step 1: Update States — 更新 batch 状态** `gpu_model_runner.py 第3345行`
    
    ![[image.png]]
    
    ```python
    self._update_states(scheduler_output)
    ```
    
    - _update_states（第878行）做两件事：
        
        ```python
        def _update_states(self, scheduler_output):
        	# ① 从 input_batch 中移除已完成的请求
        	for req_id in scheduler_output.finished_req_ids:
        	self.input_batch.remove_request(req_id)
          # ② 添加新请求，更新 block table 等元数据
          for new_req_data in scheduler_output.scheduled_new_reqs:
            # 把新请求的 token_ids、block_ids 等写入 input_batch
            ...
        ```
        
    
    对应图中的例子：第一步（prefill）时，3 个请求都是新的，全部加入 input_batch，并把 scheduler 分配的
    block_ids（[1,2], [3,4], [5]）写入 block table。
    
- **Step 2: Prepare Inputs — 准备 GPU 输入** `gpu_model_runner.py 第3387行`
    
    ![[image 1.png]]
    
    ```python
    logits_indices, spec_decode_metadata = self._prepare_inputs(
    	scheduler_output, num_scheduled_tokens_np,
    )
    ```
    
    - _prepare_inputs（第1458行）做的核心工作：
        1.  计算 positions（位置编码）：
            
            ```python
            # 第1490行
            np.add(
            	self.input_batch.num_computed_tokens_cpu[req_indices],
            	arange,
            	out=positions_np,
            )
            ```
            
            - 对应图中：3 个序列分别有 5、7、3 个 token： `positions = [0,1,2,3,4, 0,1,2,3,4,5,6, 0,1,2]`
                - 每个序列的 position 独立从 0 开始——这就是 continuous batching 的关键，虽然物理上拼在一起，但 position
                让每个序列独立。
        2. 提取 input_ids：
            
            ```python
            # 第1518行
            torch.index_select(
            	self.input_batch.token_ids_cpu_tensor.flatten(),
            	0, token_indices_tensor,
            	out=self.input_ids.cpu[:total_num_scheduled_tokens],
            )
            ```
            
            - 对应图中：`input_ids = [1,2,3,4,5, 1,6,5,7,8,9,10, 1,12,13]`
                - 三个序列的 token 拼成一个"超长序列"。
        3. 计算 slot_mapping：
            
            ```python
            # gpu_model_runner.py 第3472行
            
            slot_mappings_by_group, slot_mappings = self._get_slot_mappings(...)
            
            _get_slot_mappings（第3241行）从 block table 中构建 slot_mapping：
            
            blk_table = self.input_batch.block_table[kv_cache_gid]
            slot_mapping = blk_table.slot_mapping.gpu[:num_tokens_padded]
            ```
            
            - slot_mapping 是整个 paged attention 的核心索引。它告诉 attention kernel：每个 token 的 KV 应该存到 GPU KV
            cache 内存的哪个位置。
            - 对应图中的例子（block_size=4）：
                - 序列1: block_ids = [1, 2]  →  slots 起始位 = [1x*4, 2x*4] = [4, 8]; 5 个 token → slot_mapping = [4, 5, 6, 7, 8]
                - 序列2: block_ids = [3, 4]  →  slots 起始位 = [3x*4, 4x*4] = [12, 16]; 7 个 token → slot_mapping = [12, 13, 14, 15, 16, 17, 18]
                - 序列3: block_ids = [5]     →  slots 起始位 = [5x4] = [20]; 3 个 token → slot_mapping = [20, 21, 22]
                - 拼起来：slot_mapping = [4,5,6,7,8, 12,13,14,15,16,17,18, 20,21,22]
                - 计算公式：slot = block_id * block_size + offset_in_block
        4. 构建 attention metadata：
            
            ```python
            # gpu_model_runner.py 第3483行
            
            attn_metadata, ... = self._build_attention_metadata(...)
            ```
            
            - 包含 query_start_loc、seq_lens、num_actual_tokens 等，让 attention kernel 知道哪些 token 属于哪个序列。
                - 比如：图中 prefill 时：
                    - query_start_loc = [0, 5, 12, 15]   # 每个序列在拼接序列中的起始位置
                    - seq_lens = [5, 7, 3]                # 每个序列的长度
                    - num_actual_tokens = 15               # 总 token 数
- **Step 3: Forward Pass**
    
    ![[image 2.png]]
    
    ```python
    # gpu_model_runner.py 第3542行
    model_output = self._model_forward(
    	input_ids=input_ids,
    	positions=positions,
    	...
    )
    ```
    
    - _model_forward（第3027行）很简单，就是调模型：
        
        ```python
        def _model_forward(self, input_ids, positions, ...):
        	return self.model(
        		input_ids=input_ids,
        		positions=positions,
        		...
        	)
        ```
        
    - 内部的 attention 层用 paged attention kernel（如 FlashAttention），通过 slot_mapping 把计算出的 KV 写入
    GPU 上对应的 block，并**用 block table 来索引历史 KV**。
    - 对应图中：prefill 后，GPU 上的状态变成：
        - blk 1: 序列1 的前4个token的KV
        - blk 2: 序列1 的第5个token的KV (1/4满)
        - blk 3: 序列2 的前4个token的KV
        - blk 4: 序列2 的后3个token的KV (3/4满)
        - blk 5: 序列3 的3个token的KV (3/4满)
    - 有两种执行模式：
        - Eager mode（--enforce-eager）：标准 PyTorch forward pass
        - CUDA Graph mode（默认）：replay 初始化时捕获的 CUDA graph，减少 kernel launch 开销
- **Step 4: Gather Last-Token States — 提取最后一个 token 的隐藏状态**
    
    ![[image 3.png]]
    
    ```python
    # gpu_model_runner.py 第3577行
    sample_hidden_states = hidden_states[logits_indices]
    logits = self.model.compute_logits(sample_hidden_states)
    ```
    
    - logits_indices 是每个序列最后一个 token 在拼接序列中的位置（对应 _prepare_inputs中计算好的）。只有最后一个 token 的 hidden state 需要过 LM head 来算 logits，因为我们只在最后位置采样。
- **Step 5: Sample — 采样**
    - 采样在 sample_tokens（第3624行）中：
        
        ```python
        # gpu_model_runner.py 第3669行
        sampler_output = self._sample(logits, spec_decode_metadata)
        ```
        
    - 根据 SamplingParams（greedy / temperature / top_p / top_k）从 logits 中采样出 token。
        - 图中例子：采样出 [14, 15, 16]。
- **Decode 步骤的变化**
    - 采样出 [14, 15, 16] 后，进入下一个 step（decode）：
        
        ```python
        input_ids = [1,2,3,4,5,14, 1,6,5,7,8,9,10,15, 1,12,13,16]
        											 ^^                 ^^          ^^  ← 追加的新 token
        positions = [0,1,2,3,4,5, 0,1,2,3,4,5,6,7, 0,1,2,3]
        											 ^                ^        ^ ← 位置递增
        
        slot_mapping = [4,5,6,7,8,9, 12,13,14,15,16,17,18,19, 20,21,22,23]
        													^                       ^^           ^^ ← 新 slot
        ```
        
    - 但关键是：decode 时 attention kernel 只对每个序列的最后 1 个 token 计算 Q，之前的 KV 直接从 GPU block
    里读。所以：
        
        ```python
        attn metadata (decode):
        query_start_loc = [0, 1, 2, 3]    # 每个序列只有 1 个新 query token
        seq_lens = [6, 8, 4]              # 但 KV 长度是完整的
        num_actual_tokens = 3              # 只算 3 个 token
        ```
        
        - 这就是 decode 是 memory-bandwidth-bound 的原因：要读取所有历史 KV cache（6+8+4=18 个 token 的
        KV），但只计算 3 个新 token。

# Advanced Features

## Chunked Prefill

- 对 RUNNING 请求的截断（调度 decode / 恢复的 chunked prefill）`scheduler.py:379-380`：
    
    ```python
    # 调度 running 请求时
    num_new_tokens = (
    	request.num_tokens_with_spec
    	+ request.num_output_placeholders
    	- request.num_computed_tokens
    )
    if 0 < self.scheduler_config.long_prefill_token_threshold < num_new_tokens:
    	num_new_tokens = self.scheduler_config.long_prefill_token_threshold
    	num_new_tokens = min(num_new_tokens, token_budget)
    ```
    
- 对 WAITING 请求的截断（新请求的 prefill）`scheduler.py:655-670`：
    
    ```python
    # 调度 waiting 请求时
    num_new_tokens = request.num_tokens - num_computed_tokens
    threshold = self.scheduler_config.long_prefill_token_threshold
    if 0 < threshold < num_new_tokens:
    	num_new_tokens = threshold               # ← 核心就这一行
    
    num_new_tokens = min(num_new_tokens, token_budget)
    ```
    
    - 就这么简单——如果 num_new_tokens 超过了 long_prefill_token_threshold，就截断到 threshold。
- 剩下的事情自动处理
- 截断后，num_computed_tokens 不会一次追上 num_tokens，所以这个请求不会被采样，也不会被标记为decode。下一个 step 它继续以同样的逻辑调度，直到所有 prompt token 都算完。
- 结合图中的例子走一遍
    
    ```python
    long_prefill_token_threshold = 8
    block_size = 4
    prompt_token_ids = [1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16,17,18]  (18 tokens)
    ```
    
    - **Step 1（第一次调度）：**
        - num_new_tokens = request.num_tokens - num_computed_tokens = 18 - 0 = 18
            
            ```python
            # 超过 threshold，截断
            if 0 < 8 < 18:
            	num_new_tokens = 8     # 只算前 8 个 token
            # allocate_slots: 需要 ceil(8/4) = 2 个 block → 分配 blk1, blk2
            ```
            
        - forward pass 只处理 token [1,2,3,4,5,6,7,8]，KV 写入 blk1 和 blk2。num_computed_tokens 更新为 8。不采样（还没算完 prompt）。
    - **Step 2（第二次调度）： `num_new_tokens = 18 - 8 = 10`**
        
        ```python
        # 又超过 threshold
        if 0 < 8 < 10:
        	num_new_tokens = 8     # 再算 8 个
        # allocate_slots: 需要 ceil((8+8)/4) - 2 = 2 个新 block → 分配 blk3, blk4
        ```
        
        - forward pass 处理 token [9,10,11,12,13,14,15,16]，KV 写入 blk3 和 blk4。num_computed_tokens 更新为 16。仍然不采样。
    - **Step 3（第三次调度）：**num_new_tokens = 18 - 16 = 2
        
        ```python
        # 没超过 threshold (2 < 8)，不截断
        # allocate_slots: blk4 还剩 2 个 slot，不需要新 block
        ```
        
        - forward pass 处理最后 2 个 token [17,18]。num_computed_tokens = 18 = num_tokens，prefill完成。这次才采样第一个 output token。

### 为什么需要 chunked prefill？

- 没有 chunked prefill:
    
    ```python
    Step 1: [======= 18 token 的长 prefill ========]  ← 其他请求全部等着
    Step 2: 其他请求才能开始
    
    有 chunked prefill (threshold=8):
    Step 1: [== 8 tok chunk ==][decode req A][decode req B]  ← 其他请求可以混合调度
    Step 2: [== 8 tok chunk ==][decode req A][decode req B]
    Step 3: [2 tok][decode req A][decode req B][new prefill req C]
    ```
    
    - 核心好处：长 prompt 不会独占整个 step 的 token_budget，其他 decode 请求和新的 prefill 请求可以在同一个 step 里一起跑，降低延迟。实现上只需要一行 num_new_tokens = threshold，剩下的 position 计算、slot_mapping、attention metadata 等等全部由已有的 indexing 逻辑自动处理。

## Prefix Caching

![[prefix_pt1.png]]

- 用图中的例子：`block_size=4，long_prefix_tokens=[1,2,3,4,5,6,7,8]，prompts_tokens=[[9,10,2], [12,10,2]]`
- 第一次 generate 调用：long_prefix + prompts[0] → token_ids = [1,2,3,4,5,6,7,8,9,10,2]

### 阶段 1：计算 block hash

- 请求被创建时，`Request.update_block_hashes() ([request.py:225](http://request.py:225/)) 调用 _block_hasher`：
    
    ```python
    def update_block_hashes(self) -> None:
    	if self._block_hasher is not None:
    		self.block_hashes.extend(self._block_hasher(self))
    ```
    
    - `_block_hasher` 就是 `get_request_block_hasher` 返回的closure（kv_cache_utils.py:564）：
        
        ```python
        def request_block_hasher(request):
        	while True:
        		end_token_idx = start_token_idx + block_size
        		if end_token_idx > num_tokens:
        			break                          # 只 hash 完整的 block
        		block_tokens = request.all_token_ids[start_token_idx:end_token_idx]
            block_hash = **hash_block_tokens**(
                caching_hash_fn,
                prev_block_hash_value,         # 上一个 block 的 hash（链式）
                block_tokens,                  # 当前 block 的 token
                extra_keys,                    # LoRA ID, MM hash 等
            )
            new_block_hashes.append(block_hash)
            prev_block_hash_value = block_hash
        return new_block_hashes
        ```
        
        - `hash_block_tokens`（kv_cache_utils.py:526）的核心：
            
            ```python
            def hash_block_tokens(hash_function, parent_block_hash, curr_block_token_ids, extra_keys):
            	return BlockHash(
            		hash_function((parent_block_hash, tuple(curr_block_token_ids), extra_keys))
            	)
            	# hash 输入 = (上一个 block 的 hash, 当前 token ids, 额外 key)
            ```
            
        - 对应图中的例子：
            
            ```python
            token_ids = [1,2,3,4,5,6,7,8,9,10,2]  (11 tokens)
            block_size = 4 
            block 0: [1,2,3,4] → hash(NONE_HASH, (1,2,3,4), None) = "abc"
            block 1: [5,6,7,8] → hash("abc",     (5,6,7,8), None) = "def"
            block 2: [9,10,2]  → 只有 3 个 token，不完整，跳过！
            ```
            
        - 结果: `request.block_hashes = ["abc", "def"]`
        - 链式 hash 很关键：第二个 block 的 hash 依赖第一个 block 的 hash。这意味着相同的 token在不同位置会产生不同的 hash——只有真正的前缀匹配才能命中。

### 阶段 2：查找缓存命中 — get_computed_blocks

- 在 scheduler 调度 waiting 请求时调用（[scheduler.py:603](http://scheduler.py:603/)）：
    
    ```python
    new_computed_blocks, num_new_local_computed_tokens = (
    	self.kv_cache_manager.get_computed_blocks(request)
    )
    ```
    
- kv_cache_manager.py:164：
    
    ```python
    def get_computed_blocks(self, request):
    	max_cache_hit_length = request.num_tokens - 1   # 最多命中 n-1 个 token
    	computed_blocks, num_new_computed_tokens = (
    		self.coordinator.find_longest_cache_hit(
    			request.block_hashes, max_cache_hit_length
    		)
    	)
    	return ..., num_new_computed_tokens
    ```
    
- 对于标准 transformer，走`FullAttentionManager.find_longest_cache_hit（single_type_kv_cache_manager.py:410）`：
    
    ```python
    def find_longest_cache_hit(cls, block_hashes, max_length, ...):
    	max_num_blocks = max_length // block_size
    	for block_hash in itertools.islice(block_hashes, max_num_blocks):
    		# 线性扫描：在 cached_block_hash_to_block 里查找
    		if cached_block := **block_pool.get_cached_block(
    			block_hash, kv_cache_group_ids
    		):**
    			computed.append(cached_block)
    		else:
    			break   # 链式 hash，一旦断了后面不可能命中
    	return computed_blocks
    
    **block_pool.get_cached_block（block_pool.py:182）：**
    
    def get_cached_block(self, block_hash, kv_cache_group_ids):#
    	for group_id in kv_cache_group_ids:
    		block = self.**cached_block_hash_to_block**.get_one_block(
    			make_block_hash_with_group_id(block_hash, group_id)
    		)
    	if not block:
    		return None    # 没找到
    return cached_blocks
    ```
    
    - 第一次调用时，`cached_block_hash_to_block` 是空的 → 返回 0 个命中 → 全部做 prefill。

### 阶段 3：allocate_slots → cache_blocks（建立缓存）

![[prefix_pt2.png]]

- prefill 完成后，allocate_slots 内部会调用 `cache_blocks（kv_cache_manager.py:374）`：
    
    ```python
    self.coordinator.cache_blocks(request, num_tokens_to_cache)
    ```
    
- 最终到 SingleTypeKVCacheManager.cache_blocks（single_type_kv_cache_manager.py:239）：
    
    ```python
    def cache_blocks(self, request, num_tokens):
    	num_full_blocks = num_tokens // self.block_size
    	**self.block_pool.cache_full_blocks(**
    		request=request,
    		blocks=self.req_to_blocks[request.request_id],
    		num_cached_blocks=num_cached_blocks,
    		num_full_blocks=num_full_blocks,
    		...
    	)
    ```
    
    - **block_pool.cache_full_blocks（block_pool.py:209）——这是建立缓存的核心：**
        
        ```python
        def cache_full_blocks(self, request, blocks, num_cached_blocks, num_full_blocks, ...):
        	new_full_blocks = blocks[num_cached_blocks:num_full_blocks]
        	for i, blk in enumerate(new_full_blocks):
        		block_hash = new_block_hashes[i]
        		block_hash_with_group_id = make_block_hash_with_group_id(
        			block_hash, kv_cache_group_id
        		)
        		blk.block_hash = block_hash_with_group_id           # block 记住自己的 hash
        		self.cached_block_hash_to_block.insert(              # 写入缓存字典
        			block_hash_with_group_id, blk
        		)
        ```
        
- 对应图中：forward pass 完成后：
    
    ```python
    block_id=1 (tokens [1,2,3,4]) → block_hash = "abc" → 写入 cached_block_hash_to_block
    block_id=2 (tokens [5,6,7,8]) → block_hash = "def" → 写入 cached_block_hash_to_block
    block_id=3 (tokens [9,10,2])  → 不完整，不缓存（block_hash = None）
    cached_block_hash_to_block = {"abc": block_1, "def": block_2}
    ```
    
- 第二次 generate 调用：`long_prefix + prompts[1] → token_ids = [1,2,3,4,5,6,7,8,12,10,2]`
    
    ![[image 4.png]]
    
    - **阶段 1：计算 block hash**
        
        ```python
        block 0: [1,2,3,4] → hash(NONE_HASH, (1,2,3,4), None) = "abc"   ← 和第一次一样！
        block 1: [5,6,7,8] → hash("abc",     (5,6,7,8), None) = "def"   ← 和第一次一样！
        block 2: [12,10,2] → 不完整，跳过
        request.block_hashes = ["abc", "def"]
        ```
        
        - 因为 long_prefix 相同，所以前两个 block 的 hash 完全一致。
    - **阶段 2：查找缓存命中**
        
        ```python
        find_longest_cache_hit(block_hashes=["abc", "def"], ...)
        ```
        
        - 这次 cached_block_hash_to_block 不为空了：
            - 查找 "abc" → 命中 block_id=1 ✓
            - 查找 "def" → 命中 block_id=2 ✓
        - 返回: `computed_blocks = [block_1, block_2], num_computed_tokens = 8`
    - **阶段 3：只分配新 token 的 block**
        
        ```python
        # [scheduler.py](http://scheduler.py/) 中
        num_new_tokens = request.num_tokens - num_computed_tokens = 11 - 8 = 3    # 只需计算后 3 个 token！
        # allocate_slots 只分配 1 个新 block（给 [12,10,2]）
        ```
        
    - 注意：第一个请求已经结束，block_1 和 block_2 的 ref_cnt = 0，已经被放回 free_block_queue。但它们的 hash 还在 cached_block_hash_to_block 里。命中后，把它们从 free_block_queue 移出，ref_cnt 设回 1。
    - 对应图中：block_id=1,2 被复用（斜线标记），只有 block_id=6 是新分配的。

### 总结流程

```python
第一次 generate("Today is a nice..." + "My name is")
│
├── hash: [1,2,3,4]→"abc", [5,6,7,8]→"def"
├── find_longest_cache_hit → 0 命中（缓存为空）
├── allocate 3 blocks (id=1,2,3)
├── forward pass → GPU 计算所有 11 个 token
├── cache_full_blocks → {"abc":blk1, "def":blk2} 写入缓存
└── 请求完成 → blk1,2,3 的 ref_cnt→0，回到 free_block_queue
但 hash 映射保留在 cached_block_hash_to_block 中
第二次 generate("Today is a nice..." + "His name is")
│
├── hash: [1,2,3,4]→"abc", [5,6,7,8]→"def"  ← 相同前缀，相同 hash
├── find_longest_cache_hit → 命中 blk1, blk2（8 个 token）
│   └── 从 free_block_queue 移出，ref_cnt→1
├── allocate 1 block (id=6) ← 只给新的 3 个 token
├── forward pass → GPU 只计算后 3 个 token！  ← 省了 8 个 token 的计算
└── 节省了 ~73% 的 prefill 计算量
```

- Block 失效时机（作者提到的 advanced note）：只有当一个 ref_cnt=0 的 cached block 被新的分配请求从 `free_block_queue` 左边 pop 出来时，才会清除它的 hash 映射——此时它被"覆盖"了，prefix cache 条目也随之失效。
    - 注意，这个限制只在单GPU instance的条件下成立，如果有其他offload的地方，比如DRAM/SSD，那么我们就可以直接把这部分需要evict的hash对应的部分放进其他存储（DRAM/SSD）
    
    第二次 generate("Today is a nice..." + "His name is")
    │
    ├── hash: [1,2,3,4]→"abc", [5,6,7,8]→"def"  ← 相同前缀，相同 hash
    ├── find_longest_cache_hit → 命中 blk1, blk2（8 个 token）
    

## Guided Decoding

- 整体流程：请求创建 → grammar 编译(异步) → 调度时检查编译状态 → 生成 bitmask → mask logits → 采样 → FSM 状态推进 → 循环
    
    ![[fsm.png]]
    

### Step 1: 创建 StructuredOutputManager

`vllm/v1/structured_output/**init**.py:35：` 

```python
class StructuredOutputManager:
	def **init**(self, vllm_config):
		self.backend = None                              # 后端（xgrammar 等）
		self._grammar_bitmask: torch.Tensor | None = None # bitmask tensor
		self._full_mask = torch.tensor(-1, dtype=torch.int32)  # 全 1 mask（-1 的二进制全是 1）
```

- 在 EngineCore.**init**() 中创建（[core.py:122](http://core.py:122/)）。_grammar_bitmask 初始为 None，第一次用到时才分配。

### Step 2: 请求添加时设置 WAITING_FOR_FSM + 异步编译 grammar

- 请求创建时（[request.py:106](http://request.py:106/)）：

```python
# Request.**init**
if self.structured_output_request is not None:
	self.status = RequestStatus.WAITING_FOR_FSM   # 标记为等待 FSM 编译
```

- 然后在 EngineCore 处理请求时触发编译（[core.py:703](http://core.py:703/)）：
    
    ```python
    if req.use_structured_output:
    	self.structured_output_manager.grammar_init(req)
    ```
    
    - grammar_init（**init**.py:96）做两件事：
        
        ```python
        def grammar_init(self, request):
        	# ① 首次使用时初始化后端
        	if self.backend is None:
        		if backend == "xgrammar":
        			self.backend = XgrammarBackend(...)
        		elif backend == "guidance":
        			self.backend = GuidanceBackend(...)
        		# ...
          # ② 异步编译 grammar
          if self._use_async_grammar_compilation:
              grammar = self.executor.submit(self._create_grammar, request)
          else:
              grammar = self._create_grammar(request)
        
          request.structured_output_request.grammar = grammar
        ```
        
        - 对于 choice=["Positive", "Negative"]，后端会把它编译成一个FSM（就是图中那个状态机）。编译是异步的，不阻塞调度。

### Step 3: 调度时检查编译状态

```python
# [scheduler.py:565](http://scheduler.py:565/)：
if request.status == RequestStatus.WAITING_FOR_FSM:
	structured_output_req = request.structured_output_request
	if structured_output_req and structured_output_req.grammar:
		request.status = RequestStatus.WAITING     # 编译完成 → 可以调度了
	else:
		self.waiting.pop_request()
		skipped_waiting_requests.prepend_request(request)  # 还没编译完 → 跳过，下次再试
		continue
```

### Step 4: 调度后生成 bitmask

```python
# 在 EngineCore.step() 中（[core.py:388](http://core.py:388/)）：
scheduler_output = self.scheduler.schedule()
future = self.model_executor.execute_model(scheduler_output, non_block=True)
grammar_output = self.scheduler.get_grammar_bitmask(scheduler_output)  # ← 这里

get_grammar_bitmask（[scheduler.py:1230](http://scheduler.py:1230/)）：

def get_grammar_bitmask(self, scheduler_output):
	# 收集有 structured output 的请求
	structured_output_request_ids = [
	req_id for req_id in scheduler_output.num_scheduled_tokens
		if (req := self.requests.get(req_id)) and req.use_structured_output
	]
	if not structured_output_request_ids:
		return None
  # 让 StructuredOutputManager 根据当前 FSM 状态生成 bitmask
  bitmask = self.structured_output_manager.grammar_bitmask(
      self.requests, structured_output_request_ids, ...
  )
  return GrammarOutput(structured_output_request_ids, bitmask)
```

- grammar_bitmask 方法内部调用后端的 fill_bitmask，根据当前 FSM 状态，为每个请求生成一个 bitmask，标记哪些token 被允许。
    - bitmask 的分配（**init**.py:201）：
        
        ```python
        if self._grammar_bitmask is None:
        	self._grammar_bitmask = self.backend.allocate_token_bitmask(
        		max_batch_size * (1 + max_num_spec_tokens)
        	)
        ```
        

### Step 5: Forward pass 后 mask logits

```python
# gpu_model_runner.py:3664（在 sample_tokens 中）：
if grammar_output is not None:
	apply_grammar_bitmask(
		scheduler_output, grammar_output, self.input_batch, logits
	)

apply_grammar_bitmask（structured_output/utils.py:44）的核心逻辑：

def apply_grammar_bitmask(scheduler_output, grammar_output, input_batch, logits):
	grammar_bitmask = grammar_output.grammar_bitmask
  # 重新排序 bitmask 以匹配 batch 中请求的顺序
  sorted_bitmask = np.full(
      shape=(logits.shape[0], grammar_bitmask.shape[1]),
      fill_value=-1,  # -1 的二进制全是 1 → 默认允许所有 token
      dtype=grammar_bitmask.dtype,
  )
  # ... 排序逻辑 ...

  # 拷贝到 GPU
  grammar_bitmask = torch.from_numpy(sorted_bitmask).to(
      logits.device, non_blocking=True
  )

  # 调用 xgrammar 的 kernel，把不允许的 token 的 logits 设为 -inf
  xgr.apply_token_bitmask_inplace(logits, grammar_bitmask, indices=index_tensor)
```

- 对应图中的例子：

```python
_grammar_bitmask = [1,0,1,0,1,0,0,0]  (8-bit 示例)
展开后: [1, 0, 1, 0, 1, 0, 0, 0]

logits:         [-3.23, 1.22, 0.02, -0.33, 2.29, 2.2, 1.5, -20.3]
												↓           ↓            ↓     ↓     ↓
masked logits:  [-3.23, -inf, 0.02, -inf,  2.29, -inf, -inf, -inf]

只有位置 0, 2, 4 的 token 能被采样
```

### Step 6: 采样后推进 FSM 状态

![[fsm2.png]]

- 采样完成后，在 grammar_bitmask 方法内部（**init**.py:267）：

```python
for token in itertools.chain(req_tokens, (-1,)):
	self._fill_bitmasks(((grammar, cumulative_index, apply_bitmask),))
	if apply_bitmask and not grammar.is_terminated():
		accepted = grammar.accept_tokens(req_id, [token])  # ← 推进 FSM
```

```python
**accept_tokens（backend_xgrammar.py:148）：**

def accept_tokens(self, request_id, tokens):
	for token in tokens:
		if not self.matcher.accept_token(token):   # xgrammar 后端推进状态
			return False
		self.num_processed_tokens += 1
	self._is_terminated = self.matcher.is_terminated()
	return True
```

- 对应图中 FSM：如果 start state 采样了 "P"，FSM 推进到 "P" 节点。下一步 fill_bitmask 就只允许 "o"，再下一步只允许 "s"，依此类推，直到到达 end state。

### 完整流程

- 用户: choice=["Positive", "Negative"]
- Step 1: StructuredOutputManager 创建              (engine 构造时)
- Step 2: grammar_init → 异步编译 FSM               (请求加入时) 状态: WAITING_FOR_FSM
- Step 3: scheduler 检查编译完成 → WAITING → RUNNING  (调度时)

Engine Loop 每一步:

```python
┌─────────────────────────────────────────────────────────────┐
│                                                             │
│  Step 4: get_grammar_bitmask()                              │
│          根据 FSM 当前状态 → 生成 bitmask                    │
│          例: start state → bitmask 只允许 "P" 和 "N"        │
│                                                             │
│  Step 5: forward pass → logits → apply_grammar_bitmask()    │
│          bitmask 展开 → 不允许的 token logits 设为 -inf      │
│                                                             │
│  Step 6: sample → 采样出 "P"                                │
│          accept_tokens("P") → FSM 推进到 "P" 节点            │
│                                                             │
│  下一步: FSM 在 "P" 节点 → bitmask 只允许 "o"               │
│          sample → "o" → FSM 推进到 "o" → 只允许 "s" → ...   │
│                                                             │
│  直到 FSM 到达 end state → 请求完成                          │
└─────────────────────────────────────────────────────────────┘
```

- 最终输出: "Positive" 或 "Negative"（保证合法）
- 核心思想：FSM 的每个状态决定了哪些 token 被允许，通过 bitmask 将不允许的 token 的 logits 设为-inf，从而保证采样结果永远符合语法约束。 大部分复杂度（FSM 编译、状态推进、bitmask 生成）都在第三方库xgrammar 里。

## Speculative Decoding

- 总体流程：Draft → Verify → Accept/reject
- Draft: 先预测k个tokens
- Verify: 用大模型直接算出k个token的probabilities
    - 注意，这个地方相当于prefill/training的时候，我们算出每一个token的logits，这个logits就是probability
- Accept/Reject: 依次检验Draft中新生成的token，看和在verify步中生成的对应logits比，看对应的logits是否过小，过小则放弃
- 好处：不用一个一个算了，小模型推出来的部分大模型可以一次算完，然后再作比较

### Step 0: 初始化 — 创建 drafter 和 rejection_sampler

- `gpu_model_runner.py:450`，在 init_device() 时：

```python
if self.speculative_config:
	if self.speculative_config.method == "ngram":
		self.drafter = NgramProposer(self.vllm_config)
	elif self.speculative_config.use_eagle():
		self.drafter = EagleProposer(...)
	elif self.speculative_config.method == "medusa":
		self.drafter = MedusaProposer(...)
	# ...
	self.rejection_sampler = RejectionSampler(self.sampler)
```

- 对于 ngram，NgramProposer（ngram_proposer.py:13）记住配置：

```python
class NgramProposer:
	def **init**(self, vllm_config):
		self.min_n = speculative_config.prompt_lookup_min   # 最小匹配长度 (3)
		self.max_n = speculative_config.prompt_lookup_max   # 最大匹配长度 (5)
		self.k = speculative_config.num_speculative_tokens  # 猜测 token 数 (3)
```

### Step 1: Prefill — 大模型正常处理 prompt

- 第一个 step 是普通的 prefill，没有什么特殊。大模型处理 ["Hello", ",", "my"]，采样出 "name"。

### Step 2: 提议 draft tokens

- 采样完成后，sample_tokens 中调用 propose_draft_token_ids（gpu_model_runner.py:3689）：

```python
def propose_draft_token_ids(sampled_token_ids):
	self._draft_token_ids = self.**propose_draft_token_ids**(
		scheduler_output, sampled_token_ids, ...
	)
	self._copy_draft_token_ids_to_cpu(scheduler_output)
```

- 对于 ngram（gpu_model_runner.py:3939）：

```python
if spec_config.method == "ngram":
	draft_token_ids = self.drafter.**propose**(
		sampled_token_ids,
		self.input_batch.num_tokens_no_spec,
		self.input_batch.token_ids_cpu,
	)
```

- NgramProposer.propose()（ngram_proposer.py:131）的逻辑：
    - 已有序列: ["Hello", ",", "my", "name"]
    - 找 n-gram 匹配：取最后 max_n=5 个 token 作为查找窗口在序列中找到之前出现过的相同模式如果找到匹配，把匹配后面的 k=3 个 token 作为 draft
- 例如：如果之前出现过 "my name is Ale"，那么 draft_token_ids = ["is", "Ale", "ksa"]

### Step 3: 存储 draft tokens 到请求

- draft tokens 通过 update_draft_token_ids 写入 scheduler（[scheduler.py:1593](http://scheduler.py:1593/)）：

```python
def update_draft_token_ids(self, draft_token_ids):
	for req_id, spec_token_ids in zip(
		draft_token_ids.req_ids,
		draft_token_ids.draft_token_ids,
	):
		request = self.requests.get(req_id)
		request.spec_token_ids = spec_token_ids   # ← 存到 request 上
```

- 此时 request.spec_token_ids = ["is", "Ale", "ksa"]。

### Step 4: 下一个 step 的调度 — 分配额外 KV blocks

- 之前讲scheduler 计算新 token 数时用的是 num_tokens_with_spec（[request.py:239](http://request.py:239/)）：

```python
@property
def num_tokens_with_spec(self) -> int:
	return len(self._all_token_ids) + len(self.spec_token_ids)
	#      原有 4 个 token          + 3 个 draft token = 7
```

- 所以 allocate_slots 会为 4 个新 token（1 个上轮采样的 + 3 个 draft）分配 KV blocks。

### Step 5: 准备输入 — 构建 spec decode metadata

`_calc_spec_decode_metadata（gpu_model_runner.py:2150）`计算关键索引：

```python
def _calc_spec_decode_metadata(self, num_draft_tokens, cu_num_scheduled_tokens):
	# 例: num_draft_tokens = [3]  (这个请求有 3 个 draft token)
	# num_sampled_tokens = [4]     (3 draft + 1 bonus)
	#
	# 计算出:
	# target_logits_indices: 大模型在 draft 位置的 logits 索引
	# bonus_logits_indices:  大模型在 bonus 位置的 logits 索引
	# logits_indices:        所有需要采样的位置
```

- 关键区分：
    - target_logits_indices：对应 k 个 draft token 位置 → 用于和 draft 比较
    - bonus_logits_indices：对应第 k+1 个位置 → 如果全部接受，从这里采样 bonus token

### Step 6: 大模型 forward pass + rejection sampling

- 大模型对 context + k 个 draft token 做一次 forward pass，产出 k+1 个位置的 logits。
- 然后不是普通采样，而是用 RejectionSampler（rejection_sampler.py:29）：

```python
class RejectionSampler(nn.Module):
	def forward(self, metadata, draft_probs, logits, sampling_metadata):
		# ① 先从 bonus 位置采样一个 token（万一全接受就用它）
		bonus_logits = logits[bonus_logits_indices]
		bonus_token_ids = self.sampler(logits=bonus_logits, ...)
    # ② 对 target 位置做 rejection sampling
    raw_target_logits = logits[target_logits_indices]
    # ... 计算概率，执行接受/拒绝 ...
```

- **Rejection 核心逻辑**
    - Greedy 采样（Triton kernel，rejection_sampler.py:642）——简单直接：
        
        ```python
        # 逐个检查 draft token
        	for pos in range(num_draft_tokens):
        	draft_token_id = load(draft_token_ids + pos)
        	target_argmax_id = load(target_argmax + pos)    # 大模型认为最可能的 token
        	store(output, target_argmax_id)
        	if draft_token_id != target_argmax_id:
        		rejected = True    # draft 猜错了，拒绝
        	break
        
        if not rejected:
        	# 全部接受！追加 bonus token
        	store(output + num_draft_tokens, bonus_token_id)
        ```
        
    - Random 采样（Triton kernel，rejection_sampler.py:688）——概率接受：
        
        ```python
        for pos in range(num_draft_tokens):
        	draft_prob = load(draft_probs + pos + draft_token_id)
        	target_prob = load(target_probs + pos + draft_token_id)
        	uniform_prob = load(uniform_probs + pos)   # 随机数 [0,1)
          if draft_prob > 0 and target_prob / draft_prob >= uniform_prob:
              token_id = draft_token_id              # 接受!
          else:
              rejected = True
              token_id = load(recovered_token_ids + pos)  # 拒绝，用修正分布采样的 token
              break
        if not rejected:
        	store(output + num_draft_tokens, bonus_token_id)  # 全接受，bonus token
        ```
        

对应作者描述的算法：

- target_prob / draft_prob >= uniform_prob 等价于"以概率 p_large/p_draft 接受"
- recovered_token_ids 就是从修正分布 (p_large - p_draft).clamp(min=0).normalize() 采样的

### 完整流程

![[specdec_pt1.png]]

```python
Step 1: Prefill
大模型: ["Hello", ",", "my"] → 采样 "name"
Step 2: Draft (小模型/ngram)
drafter.propose(context=["Hello",",","my","name"])
→ draft_token_ids = ["is", "Ale", "ksa"]

Step 3: 更新请求
request.spec_token_ids = ["is", "Ale", "ksa"]

Step 4: 调度
num_tokens_with_spec = 4 + 3 = 7
allocate_slots → 分配足够的 KV blocks

Step 5: 大模型 forward pass (一次跑 4 个 token)
input: ["name", "is", "Ale", "ksa"]
输出 4+1=5 个位置的 logits

Step 6: Rejection Sampling (从左到右)
pos 0: draft="is",  target_argmax="is"  → ✓ 接受
pos 1: draft="Ale", target_argmax="Ale" → ✓ 接受
pos 2: draft="ksa", target_argmax="ksa" → ✓ 接受
全部接受！→ bonus token = "Gor" (免费获得)
输出: ["is", "Ale", "ksa", "Gor"]  ← 一个 step 产出 4 个 token！

(如果图中 "ndar" 被拒绝: draft="ndar", target_argmax="Gor"
 → ✗ 拒绝，输出修正分布采样的 token，停在这里)
```

### Step 7: 再次 draft → 重复 Step 2-6

为什么更快？

```python
┌───────────────────┬──────────────────────┬────────────────────────────────┐
│       方式         │       steps 数       │     大模型 forward pass 数      │
├───────────────────┼──────────────────────┼────────────────────────────────┤
│ 普通 decode        │ 每 step 1 token      │ N 个 token → N 次 forward       │
├───────────────────┼──────────────────────┼────────────────────────────────┤
│ Spec decode (k=3) │ 每 step 最多 4 token  │ N 个 token → 约 N/4 次 forward  │
└───────────────────┴──────────────────────┴────────────────────────────────┘
```

- 大模型 forward pass 次数减少了，而 draft 模型（ngram 几乎免费，EAGLE很轻量）的开销很小。关键洞察：大模型验证 k 个 token 的成本和生成 1 个 token 几乎一样（都是一次 forwardpass），所以如果 draft 的接受率高，吞吐量可以提升数倍。

## Disaggregated P/D

### 整体架构：两个角色，两个 Connector 实例

P/D 分离的核心抽象是 KV Connector。每个 vLLM 实例（prefill 或 decode）内部都有两个 connector 实例：

1. Scheduler 侧 (role=SCHEDULER) — 运行在 scheduler 进程，负责决策：哪些请求需要 load/save KV
2. Worker 侧 (role=WORKER) — 运行在 worker 进程，负责执行：真正的 KV 数据搬运

```python
# base.py:121-127
class KVConnectorRole(enum.Enum):
SCHEDULER = 0  # Connector 运行在 scheduler 进程
WORKER = 1     # Connector 运行在 worker 进程
```

### Connector 的创建时机

- Scheduler 侧：在 Scheduler 构造函数中; `scheduler.py:109-123:`
    
    ```python
    # Create KVConnector for the Scheduler
    self.connector = None
    if self.vllm_config.kv_transfer_config is not None:
    	self.connector = KVConnectorFactory.create_connector(
    		config=self.vllm_config,
    		role=KVConnectorRole.SCHEDULER,     # ← scheduler 角色
    		kv_cache_config=self.kv_cache_config,
    	)
    ```
    
- Worker 侧：在 Worker 的 initialize_from_config() 中; `gpu_worker.py:448-453`:
    
    ```python
    # Init kv cache connector here, because it requires kv_cache_config.
    # NOTE: This need to be done before initialize_kv_cache
    ensure_kv_transfer_initialized(self.vllm_config, kv_cache_config)
    ```
    
    - ensure_kv_transfer_initialized 内部同样通过 KVConnectorFactory.create_connector(role=WORKER) 创建 worker 侧 connector，然后把它注册为全局的 kv_transfer_group。

### KVConnectorFactory — 注册式工厂

- factory.py:146-203 注册了所有可用的 connector：

```python
┌─────────────────────┬───────────────────────────────────┐
│   Connector 名称     │               说明                │
├─────────────────────┼───────────────────────────────────┤
│ ExampleConnector    │ 调试用，KV 存本地文件系统             │
├─────────────────────┼───────────────────────────────────┤
│ NixlConnector       │ 生产级，基于 NVIDIA NIXL 高速传输    │
├─────────────────────┼───────────────────────────────────┤
│ LMCacheConnectorV1  │ 基于 LMCache 的 SSD 缓存            │
├─────────────────────┼───────────────────────────────────┤
│ P2pNcclConnector    │ 基于 NCCL 的点对点传输               │
├─────────────────────┼───────────────────────────────────┤
│ OffloadingConnector │ GPU→CPU 卸载                       │
├─────────────────────┼───────────────────────────────────┤
│ MooncakeConnector   │ Mooncake 项目                      │
└─────────────────────┴───────────────────────────────────┘
```

### 完整的 P/D 数据流

- **Step 1: Scheduler 调度 WAITING 队列时 — Cache 查找**
    - 当 scheduler 处理 waiting 队列中的请求时 (scheduler.py:600-634):
        
        ```python
        # 1. 先检查本地 prefix cache
        new_computed_blocks, num_new_local_computed_tokens = (
        	self.kv_cache_manager.get_computed_blocks(request)
        )
        
        # 2. 再检查外部 KV cache (远程 prefill 实例)
        if self.connector is not None:
        	ext_tokens, load_kv_async = (
        			self.connector.get_num_new_matched_tokens(
        				request, num_new_local_computed_tokens
        			)
        		)
        	# ext_tokens: 外部缓存命中的 token 数
        	# load_kv_async: 是否异步加载
        
          request.num_external_computed_tokens = ext_tokens
          num_external_computed_tokens = ext_tokens
        
        # 3. 总的 computed tokens = 本地 + 外部
        num_computed_tokens = (
        	num_new_local_computed_tokens + num_external_computed_tokens
        )
        
        # 对于 Prefill 实例：首次运行，没有外部缓存 → ext_tokens = 0
        # 对于 Decode 实例：Prefill 已经写过 KV → ext_tokens > 0，命中！
        
        # 以 ExampleConnector 为例 (example_connector.py:249-284):
        def get_num_new_matched_tokens(self, request, num_computed_tokens):
        	# 检查本地文件系统是否有缓存
        	if not self._found_match_for_request(request):
        		return 0, False   # Prefill 侧：没缓存，返回 0
          # Decode 侧：找到了！返回可加载的 token 数
          token_ids = request.prompt_token_ids or []
          num_tokens_to_check = align_to_block_size(
              len(token_ids) - 1, self._block_size
          )
          return num_tokens_to_check - num_computed_tokens, False
        ```
        
- **Step 2: Block 分配后 — 更新 Connector 状态**
    
    ```python
    # scheduler.py:746-751:
    if self.connector is not None:
    	self.connector.update_state_after_alloc(
    		request,
    		self.kv_cache_manager.get_blocks(request_id),
    		num_external_computed_tokens,
    	)
    	
    # ExampleConnector 的实现 (example_connector.py:286-296):
    def update_state_after_alloc(self, request, blocks, num_external_tokens):
    	if num_external_tokens > 0:
    		# 记录下这个请求需要从外部加载 KV
    		self._requests_need_load[request.request_id] = request
    ```
    
- **Step 3: 调度结束 — 构建 Connector Metadata**
    
    ```python
    # scheduler.py:891-895:
    if self.connector is not None:
    	meta: KVConnectorMetadata = self.connector.build_connector_meta(
    		scheduler_output
    	)
    	scheduler_output.kv_connector_metadata = meta
    ```
    
    - 这个 metadata 是一个不透明的对象，由 scheduler 侧构建，传给 worker 侧执行。以 ExampleConnector 为例(example_connector.py:298-372):
        
        ```python
        def build_connector_meta(self, scheduler_output):
        	meta = ExampleConnectorMetadata()
          for new_req in scheduler_output.scheduled_new_reqs:
              if new_req.req_id in self._requests_need_load:
                  # Decode 侧：需要加载 KV（is_store=False）
                  meta.add_request(
                      token_ids=token_ids,
                      block_ids=new_req.block_ids[0],
                      block_size=self._block_size,
                      is_store=False,       # ← 从外部读取
                      mm_hashes=mm_hashes,
                  )
              else:
                  # Prefill 侧：需要保存 KV（is_store=True）
                  meta.add_request(
                      token_ids=token_ids,
                      block_ids=new_req.block_ids[0],
                      block_size=self._block_size,
                      is_store=True,        # ← 写入外部
                      mm_hashes=mm_hashes,
                  )
        
          self._requests_need_load.clear()  # 重置状态
          return meta
        ```
        
        - 每个 `ReqMeta` 包含 token_ids、slot_mapping（block_id 映射到 paged memory 的具体 slot）、以及 is_store
        标志。
- **Step 4: Forward 前后 — Context Manager 执行 KV 搬运**
    - 在 gpu_model_runner.py:3527-3541 的 execute_model() 中：
        
        ```python
        with (
        		set_forward_context(attn_metadata, self.vllm_config, ...),
        		record_function_or_nullcontext("gpu_model_runner: forward"),
        		# ↓ 这个 context manager 包裹了整个 forward pass
        		self.maybe_get_kv_connector_output(scheduler_output) as kv_connector_output,
        	):
        		model_output = self._model_forward(...)
        ```
        
    - 这个 context manager 定义在 kv_connector_model_runner_mixin.py:81-111:
        
        ```python
        @contextmanager
        def _get_kv_connector_output(scheduler_output, wait_for_save=True):
        	output = KVConnectorOutput()
          kv_connector = get_kv_transfer_group()
          # 绑定 metadata
          kv_connector.bind_connector_metadata(
              scheduler_output.kv_connector_metadata
          )
          # ===== ENTER: 开始加载 KV =====
          kv_connector.start_load_kv(get_forward_context())
        
          try:
              yield output    # ← forward pass 在这里执行
          finally:
              # ===== EXIT: 等待保存完成 =====
              if wait_for_save:
                  kv_connector.wait_for_save()
        
              # 收集传输完成的请求 ID
              output.finished_sending, output.finished_recving = (
                  kv_connector.get_finished(scheduler_output.finished_req_ids)
              )
              output.invalid_block_ids = (
                  kv_connector.get_block_ids_with_load_errors()
              )
              kv_connector.clear_connector_metadata()
        ```
        
    - 关键语义：
        
        ```python
        ┌─────────────────────────┬───────────────────┬───────────────────────────────┐
        │          操作            │   Prefill 实例    │          Decode 实例           │
        ├─────────────────────────┼───────────────────┼───────────────────────────────┤
        │ start_load_kv() (enter) │ no-op（无需加载）   │ 加载远程 KV 到 paged memory     │
        ├─────────────────────────┼───────────────────┼───────────────────────────────┤
        │ forward pass            │ 正常计算 KV        │ 跳过 prefill，直接用加载的 KV    │
        ├─────────────────────────┼───────────────────┼───────────────────────────────┤
        │ wait_for_save() (exit)  │ 等待 KV 上传完成    │ no-op（无需保存）               │
        └─────────────────────────┴───────────────────┴───────────────────────────────┘
        ```
        
    - 以 ExampleConnector 的 start_load_kv 为例 (example_connector.py:109-189):
    
    ```python
    def start_load_kv(self, forward_context):
    	metadata = self._get_connector_metadata()
      for request in metadata.requests:
          if request.is_store:
              continue  # Prefill 侧跳过
    
          # Decode 侧：逐层从磁盘加载 KV
          for layer_name in forward_context.no_compile_layers:
              kv_cache_layer = layer.kv_cache[forward_context.virtual_engine]
    
              # 从文件加载 KV tensor
              filename = self._generate_filename_debug(
                  layer_name, request.token_ids, request.mm_hashes
              )
              kv_cache = safetensors.torch.load_file(filename)["kv_cache"].cuda()
    
              # 注入到 paged KV cache 的对应 slot
              inject_kv_into_layer(kv_cache_layer, kv_cache, request.slot_mapping)
    ```
    
    - save_kv_layer 在 attention 层的 forward 中被调用 (example_connector.py:202-244):
        
        ```python
        def save_kv_layer(self, layer_name, kv_layer, attn_metadata):
        	for request in connector_metadata.requests:
        	if request.is_store:   # Prefill 侧保存
        		kv_cache = extract_kv_from_layer(kv_layer, request.slot_mapping)
        		tensors = {"kv_cache": kv_cache.detach().cpu()}
        		safetensors.torch.save_file(tensors, filename)
        ```
        
- **Step 5: Scheduler 处理传输完成 — 更新状态**
    
    ```python
    #scheduler.py:2005-2032:
    def _update_from_kv_xfer_finished(self, kv_connector_output):
    	# 通知 scheduler 侧 connector
    	if self.connector is not None:
    		self.connector.update_connector_output(kv_connector_output)
      # 处理接收完成的请求
      for req_id in kv_connector_output.finished_recving or ():
          req = self.requests[req_id]
          if req.status == RequestStatus.WAITING_FOR_REMOTE_KVS:
              # 请求可以被调度了！
              self.finished_recving_kv_req_ids.add(req_id)
          else:
              # 请求已完成，释放 blocks
              self._free_blocks(self.requests[req_id])
    
      # 处理发送完成的请求（Prefill 侧）
      for req_id in kv_connector_output.finished_sending or ():
          self._free_blocks(self.requests[req_id])
    ```
    

### 异步加载的特殊路径

- 如果 get_num_new_matched_tokens 返回 load_kv_async=True，请求会进入一个特殊状态 (scheduler.py:765-770):

```python
if load_kv_async:
	# 分配了内存，但不放入 running 队列
	skipped_waiting_requests.prepend_request(request)
	request.status = RequestStatus.WAITING_FOR_REMOTE_KVS  # 等待远程 KV
	continue
```

- 这意味着请求的 blocks 已经分配好了，KV 会在后台异步加载。等 worker 报告 finished_recving 后，scheduler
在下一步才把它调度进 running 队列。

### 总结

对应图：

![[pd.png]]

```python
Prefill 实例 (cuda:0)                    Decode 实例 (cuda:1)
┌──────────────────┐                    ┌──────────────────┐
│  Engine Core     │                    │  Engine Core     │
│  ┌────────────┐  │                    │  ┌────────────┐  │
│  │  Worker    │  │                    │  │  Worker    │  │
│  │  KV Conn.  │  │                    │  │  KV Conn.  │  │
│  │  (worker)  │  │                    │  │  (worker)  │  │
│  └────────────┘  │                    │  └────────────┘  │
│  ┌────────────┐  │                    │  ┌────────────┐  │
│  │ Scheduler  │  │                    │  │ Scheduler  │  │
│  │ KV Conn.   │  │                    │  │ KV Conn.   │  │
│  │(scheduler) │  │                    │  │(scheduler) │  │
│  └────────────┘  │                    │  └────────────┘  │
└──────────────────┘                    └──────────────────┘
```

- Step 1: Prefill 正常 forward → 计算 KV
- Step 2: save_kv_layer() → 逐层保存到外部存储
- Step 3: wait_for_save() → 确保写完
- Step 4: Decode 的 scheduler 调用 get_num_new_matched_tokens() → 命中！
- Step 5: start_load_kv() → 从外部加载 KV 到 paged memory
- Step 6: Decode forward → 直接用加载的 KV 做 attention，生成 token

核心设计精髓：

- Metadata 驱动：scheduler 做决策，worker 做执行，通过不透明的 metadata 解耦
- 两阶段 connector：scheduler 侧和 worker 侧严格分离，避免进程间共享状态
- 可插拔后端：从 ExampleConnector（文件系统调试）到 NixlConnector（RDMA 高速传输），接口完全一致
- 异步传输支持：load_kv_async + WAITING_FOR_REMOTE_KVS 状态机，避免阻塞 scheduler