---
created: 2026-04-09
tags:
  - 0🌲
  - kvdpu
categories:
  - "[[Evergreen]]"
projects:
  - "[[KVDPU]]"
sources:
  - "[[kvdpu_request_segment_session_architecture_schema]]"
---
# KVDPU的本质

- 利用KVCache总是顺序访问的特性:
	1. 添加 segment 这个语义来以一定的容量聚合顺序的KVCache（1PB/1MB）1SEGMENT=1GB=1024MB
	2. 添加 Request 这个语义来控制 segment linkedlist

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
原文在 [[kvdpu_request_segment_session_architecture_schema#1.5 GET 行为契约]] 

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