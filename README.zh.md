# Aide · 智客云

[English](README.md) | 中文

[![Python](https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.110%2B-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Docker](https://img.shields.io/badge/docker-compose-2496ED?logo=docker&logoColor=white)](docker-compose.yml)

> **AI 优先、人工兜底**的智能客服编排层：RAG 知识问答 + 引用溯源、意图路由、业务工具调用、
> 写操作二次确认、转人工、SSE 流式输出、多租户会话持久化。

Aide 是一个轻量的 FastAPI 服务，夹在聊天入口和你已有的两个东西之间：**RAG 知识库**与
**OpenAI 兼容的 LLM 接口**。它把"检索"包装成客服语义——判断用户要的是知识、账户查询还是
人工，调用对应工具，记住会话，并在置信度不足时干净地转人工。

## 它是什么 / 不是什么

- **是**：可运行的编排层参考实现——内置网页 Widget、工具注册表、可替换的业务适配层，以及
  一份写清楚的 RAG 接口契约。
- **不是**：开箱即用的成品。RAG 服务、LLM 网关、业务后台都是**外部依赖**，不在本仓库内。
  缺了它们服务仍能启动，但知识问答会降级为转人工，账户类工具会返回友好提示。

## 能力

- **带引用的知识问答**：流式返回答案，最终只保留模型真正引用过的来源（`citations_final`）。
- **业务工具调用**：订单、余额、积分流水、工具调用记录、套餐列表、充值下单；另附演示用的
  物流查询与工单创建。
- **写操作二次确认**：`recharge` 先在会话里存一个待确认动作，用户回复「确认」才真正下单，
  回复「取消」即撤销。
- **双层意图识别**：规则关键词/正则快通道优先，未命中再走 LLM function calling，常见请求
  不依赖模型延迟与波动。
- **转人工**：用户明确要求、投诉类措辞、RAG 拒答/低置信、RAG 故障，都会带原因码转人工。
- **SSE 流式**：`citations` → `delta`* → `citations_final` → `done`；工具调用时先发 `tool`。
- **服务端会话**：Redis 按租户 + 会话存储多轮上下文，Redis 不可用时自动降级进程内内存。
- **多租户**：请求头 `X-Tenant-Id` 隔离会话 key 与工具上下文。
- **内置 Widget**：`/` 提供一个单文件聊天界面，用于端到端体验。

## 架构

```
浏览器 Widget (app/static/index.html)
        │  HTTP / SSE
        ▼
Aide · FastAPI :8010
  ├─ app/api/chat.py         路由 · X-Tenant-Id · 会话 key
  ├─ app/orchestrator.py     充值 → 意图 → 工具 / 知识 / 人工
  ├─ app/intent.py           规则快通道 → LLM function calling
  ├─ app/tools/registry.py   工具注册表（业务后台 + mock）
  ├─ app/session/store.py    Redis 会话（内存降级）
  └─ app/integrations/       rag_client · llm_client · billing_client
        │                    │                      │
        ▼                    ▼                      ▼
   RAG 知识库            LLM 网关               业务后台
   :8001                :8317/v1               （可选）
```

## 环境要求

- Python **3.11+**，或 Docker + Compose
- 一个 **OpenAI 兼容**的 chat-completions 接口（base URL、key、模型名）
- 可选：实现下方契约的 RAG 服务（没有则知识问答转人工）
- 可选：Redis（没有则会话降级为进程内内存）

## 快速开始

### Docker Compose

```bash
cp .env.example .env      # 填入 LLM_API_KEY
docker compose up -d --build
# http://127.0.0.1:8010
```

Compose 会启动本服务和一个独立 Redis。容器通过 `host.docker.internal` 访问宿主机上的
RAG 服务、LLM 网关与业务后台。

### 本地 venv

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

export LLM_API_KEY=sk-xxx
export LLM_BASE_URL=http://127.0.0.1:8317/v1
export RAG_BASE_URL=http://127.0.0.1:8001
export REDIS_URL=redis://127.0.0.1:6379/0

uvicorn app.main:app --port 8010
# http://127.0.0.1:8010
```

## 配置项

所有配置在模块导入时从环境变量读取。

| 变量 | 默认值 | 说明 |
|---|---|---|
| `RAG_BASE_URL` | `http://127.0.0.1:8001` | 知识库服务地址 |
| `RAG_TIMEOUT` | `60` | RAG 请求超时（秒） |
| `LLM_BASE_URL` | `http://127.0.0.1:8317/v1` | OpenAI 兼容网关地址 |
| `LLM_API_KEY` | *(空)* | 有值时以 `Authorization: Bearer …` 发送 |
| `LLM_MODEL` | `deepseek-v4-flash` | 意图识别使用的模型 |
| `LLM_TIMEOUT` | `30` | LLM 请求超时（秒） |
| `REDIS_URL` | `redis://127.0.0.1:6379/0` | 会话存储；不可用时降级内存 |
| `BILLING_BASE_URL` | `http://127.0.0.1:8001` | 可选，业务后台地址 |
| `BILLING_TIMEOUT` | `15` | 业务后台请求超时（秒） |

## 外部服务契约

### RAG 知识库

Aide 相对 `RAG_BASE_URL` 调用以下路径：

| 方法 | 路径 | 用途 |
|---|---|---|
| `GET` | `/health` | `/v1/rag/health` 与 Widget 状态点 |
| `POST` | `/api/chat` | 一次性知识问答 |
| `POST` | `/api/chat/stream` | SSE 流式知识问答 |
| `GET` | `/api/search` | 检索（客户端已封装，暂未挂路由） |
| `POST` | `/api/ingest/text`、`/api/ingest/file` | 入库辅助 |
| `GET` | `/api/documents`、`POST /api/feedback` | 管理辅助 |

`POST /api/chat` 的请求与响应：

```jsonc
// 请求
{ "question": "...", "dept": "product|tech|company|null", "paradigm": null, "history": [] }

// 响应
{
  "answer": "…",
  "citations": [{ "idx": 1, "title": "…", "snippet": "…" }],
  "refused": false,
  "paradigm": "hybrid",
  "route_reason": "answered"
}
```

`POST /api/chat/stream` 需返回 SSE，`data` 为带 `type` 的 JSON：

```
data: {"type":"citations","citations":[...]}
data: {"type":"delta","content":"…"}
data: {"type":"citations_final","citations":[...]}
data: {"type":"done","paradigm":"hybrid"}
```

`refused: true` 视为低置信，触发转人工。

### LLM 网关

标准的 `POST {LLM_BASE_URL}/chat/completions`，带 `tools` 与 `tool_choice: "auto"`。
function calling 只用于意图识别与工具选择；答案来自 RAG 或工具结果模板。

### 业务后台（可选）

基于 token 的"查自己"接口，请求头 `Authorization: Bearer <user_token>`：

| 方法 | 路径 |
|---|---|
| `GET` | `/api/billing/orders?limit=` |
| `GET` | `/api/billing/account/me` |
| `GET` | `/api/billing/transactions?limit=` |
| `GET` | `/api/agent/records?size=` |
| `GET` | `/api/billing/packages`（公开） |
| `POST` | `/api/billing/recharge/create` |

接入自己的系统时替换 `app/integrations/billing_client.py` 的端点与字段映射即可，工具层
无需改动。

## 接口

| 方法 | 路径 | 说明 |
|---|---|---|
| `POST` | `/v1/chat` | 一次性问答：`answer/citations/need_human/reason/tool/tool_result/session_id` |
| `POST` | `/v1/chat/stream` | SSE：`citations` → `delta`* → `citations_final` → `done`；工具时先发 `tool` |
| `GET` | `/v1/tools` | 已注册工具列表 |
| `DELETE` | `/v1/session/{session_id}` | 清空会话 |
| `GET` | `/v1/rag/health` | 知识库健康 |
| `GET` | `/healthz` | 本服务健康（含会话后端） |
| `GET` | `/` | 内置网页 Widget |

`/v1/chat` 与 `/v1/tools` 的返回统一包一层 `{"code": 0, "message": "ok", "data": …}`；
`/healthz` 返回 `{"ok": true, "session_backend": "redis|memory"}`。

请求体：

```jsonc
{
  "question": "订单 12345 到哪了？",
  "session_id": "s1",        // 可选；不传则不持久化
  "history": [],              // 仅当服务端无已存会话时使用
  "user_token": "<jwt>"       // 可选；账户类工具需要
}
```

```bash
curl -X POST http://127.0.0.1:8010/v1/chat \
  -H 'Content-Type: application/json' \
  -H 'X-Tenant-Id: t1' \
  -d '{"question":"查一下我的订单","session_id":"s1"}'
```

会话按租户存为 `cs:{tenant}:{session_id}`，保留最近 12 条消息、1 天过期；待确认的写操作
单独存储 5 分钟。

## 工具

| 工具 | 来源 | 鉴权 | 说明 |
|---|---|---|---|
| `get_my_orders` | 业务后台 | token | 用户充值/购买订单 |
| `get_my_balance` | 业务后台 | token | 余额与剩余配额 |
| `get_my_transactions` | 业务后台 | token | 积分/交易流水 |
| `get_my_invocations` | 业务后台 | token | 最近的工具调用记录 |
| `list_packages` | 业务后台 | — | 可购买套餐 |
| `recharge` | 业务后台 | token | 创建充值订单（先二次确认） |
| `get_logistics` | mock | — | 演示物流（订单 `12345` / `67890`） |
| `create_ticket` | mock | — | 创建售后工单 |

新增工具：在 `app/tools/registry.py` 里注册一个 `Tool`，JSON schema 会由 `params` 自动生成
并暴露给 LLM。

## 目录

```
app/
  main.py                 FastAPI 应用与生命周期
  config.py               RAG 配置
  api/chat.py             路由、租户头、SSE 流
  orchestrator.py         意图 → 工具 / 知识 / 人工，充值流程
  intent.py               规则快通道 + LLM function calling
  tools/registry.py       工具注册与执行
  tools/mock_backend.py   内存演示数据
  session/store.py        Redis 会话存储，内存降级
  integrations/           rag_client / llm_client / billing_client
  static/index.html       单文件网页 Widget
docs/
  design.md               完整方案文档
ROADMAP.md                后续计划
```

## 已知限制

- RAG 服务、LLM 网关、业务后台都在本仓库之外。
- `X-Tenant-Id` 是**被信任而非被鉴权**的，且未配置 CORS。请放在自己的网关之后，不要直接
  暴露到公网。
- 工具结果由模板渲染，尚未交给 LLM 二次润色。
- 知识分区（`product/tech/company`）与充值套餐识别是演示用的启发式规则，生产环境应改为
  配置驱动。
- 仅文本渠道——没有微信/企微接入、没有坐席工作台、没有运营后台。
- 暂无自动化测试。

## 路线图

见 [ROADMAP.md](ROADMAP.md)。近期方向：真实渠道适配、坐席工作台、运营后台、评测集，
以及由 LLM 润色工具结果。

## 参与贡献

欢迎 Issue 和 Pull Request。涉及行为变更的改动，建议先开 Issue 对齐方案。请保持
RAG / LLM / 业务后台三个边界不变——这个仓库的价值就在于编排层可以在每个边缘被替换。

## 联系作者

- 技术问题 / Bug 反馈：请提 [Issue](https://github.com/hyper-open/aide/issues)，方便沉淀给后来人
- 交流 / 合作 / 授权：扫码添加微信（备注 GitHub）

<p align="center"><img src="docs/images/wechat-qrcode.jpg" width="220" alt="作者微信"></p>

## 许可证

[MIT](LICENSE)
