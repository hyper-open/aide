# 智能客服 Demo

[![GitLab](https://img.shields.io/badge/GitLab-hyper--business%2Fchatbot--ai-FC6D26?logo=gitlab&logoColor=white)](https://gitlab.com/hyper-business/chatbot-ai)
[![Python](https://img.shields.io/badge/Python-3.11+-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.110+-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![License](https://img.shields.io/badge/License-Private-lightgrey)](#)

> **智能客服 Demo** —— 基于 RAG 知识库 + 大模型的 AI 客服系统：知识问答、引用溯源、业务工具调用、意图路由、转人工、流式输出、会话持久化与多租户，一体化的"AI 优先、人工兜底"全渠道客服底座。

把本地 Docker 里的 **Agentic RAG 知识库**（`rag-app`）包装成可运行的智能客服：
知识问答 + 引用溯源 + **工具调用（查订单/物流/退款/建工单）** + 意图路由 + 转人工 + 流式输出 + **会话持久化** + **多租户**。

## 架构

```
浏览器 Widget ──HTTP/SSE──▶ 本服务(FastAPI:8010)
                                 │  app/api/chat.py         接口层（tenant / session）
                                 │  app/orchestrator.py     编排：意图→工具/知识/转人工
                                 │  app/intent.py           意图识别（规则 + LLM function-calling）
                                 │  app/tools/              工具注册表 + mock 业务后端
                                 │  app/session/store.py    Redis 会话持久化
                                 │  app/integrations/        rag_client / llm_client
                                 ▼
        rag-app 知识库(:8001)   +   LLM 网关(:8317)   +   Redis
```

## 启动

### 方式 A：本地 venv
```bash
.venv/bin/pip install -r requirements.txt
# 需要 LLM key（可复用 rag-app 的 key）
export LLM_API_KEY=sk-xxx
export LLM_BASE_URL=http://127.0.0.1:8317/v1
export RAG_BASE_URL=http://127.0.0.1:8001
export REDIS_URL=redis://127.0.0.1:6379/0
.venv/bin/uvicorn app.main:app --port 8010
# 打开 http://127.0.0.1:8010
```

### 方式 B：Docker Compose
```bash
cp .env.example .env    # 填入 LLM_API_KEY
docker compose up -d --build
# http://127.0.0.1:8010
```

## 接口

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/v1/chat` | 一次性问答：`answer/citations/need_human/tool/tool_result/dept/session_id` |
| POST | `/v1/chat/stream` | SSE 流式：`citations`→`delta`*→`citations_final`→`done`；工具时先发 `tool` |
| GET | `/v1/tools` | 可用工具列表 |
| DELETE | `/v1/session/{id}` | 清空会话 |
| GET | `/v1/rag/health` | 知识库健康 |
| GET | `/healthz` | 本服务健康（含 session backend） |
| GET | `/` | 内置网页 Widget |

**多租户**：请求头 `X-Tenant-Id`（默认 `default`）。
**会话**：请求体 `session_id`；服务端按 `tenant:session` 存 Redis，多轮上下文自动续接。

请求示例：
```bash
curl -X POST http://127.0.0.1:8010/v1/chat \
  -H 'Content-Type: application/json' -H 'X-Tenant-Id: t1' \
  -d '{"question":"订单12345的物流到哪了？","session_id":"s1"}'
```

## 能力说明

- **意图识别**：规则快通道（关键词 + 订单号正则）优先；未命中走 LLM function-calling。
- **工具（wanbao 真实）**：`get_my_orders / get_my_balance / get_my_transactions / get_my_invocations`（需 `wanbao_token`）。
- **工具（演示 mock）**：`get_order / get_logistics / get_refund_status / create_ticket / list_tickets`（mock 后端，替换 `app/tools/mock_backend.py` 即可接真实 API）。
- **知识问答**：调 RAG，带引用；拒答/低置信转人工；消费 `citations_final` 保证引用只含实际用到的来源。
- **降级**：RAG 不可用 → 兜底 + 转人工；Redis 不可用 → 会话降级内存。

## 目录
```
app/
  api/chat.py            接口层
  orchestrator.py        编排
  intent.py              意图识别
  tools/                 工具注册表 + mock 后端
  session/store.py       Redis 会话
  integrations/          rag_client / llm_client
  static/index.html      网页 Widget
docs/                    方案文档 + 任务拆解
patches/                 知识库侧修复记录
```

## 已知局限 / 下一步
- 工具后端为 mock，需接真实业务 API。
- 未接真实人工坐席台、微信渠道、运营后台。
- 见 `docs/任务拆解清单.md`。
