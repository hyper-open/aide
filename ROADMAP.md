# Roadmap

> English summary: Aide already covers the orchestration core (RAG answers with citations,
> tool calls, human handoff, streaming, multi-tenant sessions). Next up are channel adapters,
> an agent console, an admin back-end, evaluation, and production hardening (auth, tests,
> observability). Details below are in Chinese.

## 已完成

- 接入 Docker 版 Agentic RAG 知识库，`/api/chat` 与 `/api/chat/stream` 双通道。
- 引用溯源；流式结束后补发 `citations_final`，按答案实际引用过滤来源。
- 意图路由（product / tech / company 知识分区）+ 转人工判断。
- 工具注册表与双层意图识别（规则快通道 + LLM function-calling）。
- 业务后台适配层：订单、余额、积分流水、工具调用记录、套餐列表。
- 充值写操作二次确认（待确认动作落会话存储，超时自动失效）。
- Redis 会话持久化 + 内存降级；多租户（`X-Tenant-Id`）。
- SSE 流式输出、内置网页 Widget、Dockerfile 与 docker-compose 一键启动。

## 下一步

### P0 · 渠道与接入

- **可嵌入 Widget SDK**：产出独立的 `widget.js`（而非整页），提供一行 script 的嵌入方式，
  支持流式、引用、转人工展示。
- **渠道网关**：微信公众号 / 企微 / 小程序适配器，含验签、收发、基于 `message_id` 的幂等去重。
- **请求鉴权**：把当前"信任 `X-Tenant-Id`"改为网关校验后的可信租户上下文；补充 CORS 配置。

### P1 · 人机协同与运营

- **坐席工作台**：实时会话列表、接管/释放、AI 对话摘要、命中知识推荐、快捷回复、工单联动。
- **运营后台**：文档上传与重建索引、未命中问题聚类与一键补知识、机器人人设与转人工规则配置。
- **LLM 润色工具结果**：在事实约束下把模板话术改写得更自然，避免编造数据。

### P2 · 质量与工程化

- **评测集与回归**：构建问答评测集，改提示或换模型前跑回归，量化 Top-3 召回与引用准确率。
- **可观测性**：一次问答一个 `trace_id`，记录召回的文档、模型、耗时与 token。
- **自动化测试**：编排层、意图路由、会话存储、二次确认流程的单测。
- **配置化**：把知识分区关键词与充值套餐识别从代码中移到配置文件。

## 已知缺口

- RAG 服务、LLM 网关、业务后台不在本仓库内，需要按 README 的契约自行接入。
- 目前只支持文本渠道，没有语音、图片或文件消息。
- 只有进程内的摘要/上下文裁剪，没有跨会话的长期记忆。
