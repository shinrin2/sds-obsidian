---
created: 2026-04-16
tags:
  - kvdpu
  - meta
projects:
  - "[[KVDPU]]"
cssclasses:
  - wide-page
---

# KVDPU 全流程文档

> 本文汇总了 KVDPU 项目的所有核心笔记。在 Obsidian 中用 `Ctrl+P → Export to PDF` 导出。

## 目录

1. [全流程对比](#全流程对比) — 用一个例子把传统 LMCache 和 KVDPU 的做法并排对比
2. [vLLM 存储侧接口](#vllm-存储侧接口) — vLLM 如何向 connector 传递 KV cache
3. [LMCache 存储侧](#lmcache-存储侧) — LMCache 如何接收、转换、存储 KV cache
4. [KVDPU V1 API Schema](#kvdpu-v1-api-schema) — KVDPU V1 的精简数据结构和 API 定义
5. [KVDPU V1 API 实例](#kvdpu-v1-api-实例) — 6 个 walk-through 实例
6. [KVDPU 基本假设](#kvdpu-基本假设) — 用 request 换掉完整索引的核心假设

---

## 全流程对比

![[KVDPU 全流程对比 -- vLLM+LMCache vs KVDPU (AI draft)]]

---

## vLLM 存储侧接口

![[vLLM 存储侧接口阅读笔记 -- PUT GET Prefix]]

---

## LMCache 存储侧

![[LMCache 存储侧阅读笔记 -- 关键数据结构与 PUT GET 流向]]

---

## KVDPU V1 API Schema

![[KVDPU V1 Simulator API Schema]]

---

## KVDPU V1 API 实例

![[KVDPU V1 Simulator API 实例]]

---

## KVDPU 基本假设

![[KVDPU 基本假设 -- 用REQUEST换掉完整索引]]
