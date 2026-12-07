# Aide · 智客云

English | [中文](README.zh.md)

[![Python](https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.110%2B-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Docker](https://img.shields.io/badge/docker-compose-2496ED?logo=docker&logoColor=white)](docker-compose.yml)

> An **AI-first, human-fallback** customer-service layer: RAG answers with citations,
> intent routing, business tool calls, two-step confirmation for write actions,
> human handoff, SSE streaming, and multi-tenant server-side sessions.

Aide is a compact FastAPI service that sits between a chat surface and two things you
already have: a **RAG knowledge base** and an **OpenAI-compatible LLM endpoint**. It turns
raw retrieval into support semantics — decide whether the user wants knowledge, an account
lookup, or a human; call the right tool; keep the conversation; and hand off cleanly when
confidence drops.

## What it is (and isn't)

- **Is**: a runnable reference implementation of the orchestration layer, with a built-in
  web widget, a tool registry, a billing adapter you can replace, and a documented RAG contract.
- **Isn't**: a turnkey product. The RAG service, the LLM gateway and the business backend are
  **external dependencies** and are not included. Without them the service still starts, but
  knowledge answers degrade to a human handoff and account tools return a friendly prompt.

## Features

- **Knowledge answers with citations** — streams the answer and only keeps the sources the
  model actually cited (`citations_final`).
- **Business tool calls** — order history, balance, transactions, tool-usage records, package
  list, and recharge ordering; plus demo logistics and ticket tools.
- **Two-step confirmation for writes** — `recharge` stores a pending action per session and
  only creates the order after the user replies "confirm"; "cancel" clears it.
- **Two-layer intent routing** — a deterministic keyword/regex fast path first, then LLM
  function calling, so common requests never depend on model latency or variance.
- **Human handoff** — explicit requests, complaint wording, low-confidence/refused RAG
  answers, and RAG outages all transfer to a human with a reason code.
- **SSE streaming** — `citations` → `delta`* → `citations_final` → `done`, with a `tool`
  event ahead of tool answers.
- **Server-side sessions** — Redis-backed multi-turn context keyed by tenant and session,
  automatic in-process fallback when Redis is unavailable.
- **Multi-tenant by header** — `X-Tenant-Id` isolates session keys and tool context.
- **Built-in widget** — a single-file chat UI at `/` for trying the whole loop.

## Architecture

```
Browser widget (app/static/index.html)
        │  HTTP / SSE
        ▼
Aide · FastAPI :8010
  ├─ app/api/chat.py         routes · X-Tenant-Id · session key
  ├─ app/orchestrator.py     recharge → intent → tool / RAG / human
  ├─ app/intent.py           rule fast path → LLM function calling
  ├─ app/tools/registry.py   tool registry (billing + mock)
  ├─ app/session/store.py    Redis sessions (memory fallback)
  └─ app/integrations/       rag_client · llm_client · billing_client
        │                    │                      │
        ▼                    ▼                      ▼
   RAG service          LLM gateway            billing backend
   :8001                :8317/v1               (optional)
```

## Requirements

- Python **3.11+**, or Docker with Compose
- An **OpenAI-compatible** chat-completions endpoint (`base_url`, key, model name)
- Optional: a RAG service implementing the contract below (otherwise knowledge answers fall
  back to human handoff)
- Optional: Redis (sessions fall back to in-process memory without it)

## Quick start

### Docker Compose

```bash
cp .env.example .env      # then set LLM_API_KEY
docker compose up -d --build
# http://127.0.0.1:8010
```

Compose starts the service plus a private Redis. It reaches the RAG service, LLM gateway and
billing backend on the host via `host.docker.internal`.

### Local virtualenv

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

## Configuration

All settings are read from the environment at import time.

| Variable | Default | Purpose |
|---|---|---|
| `RAG_BASE_URL` | `http://127.0.0.1:8001` | Knowledge base service |
| `RAG_TIMEOUT` | `60` | RAG request timeout (seconds) |
| `LLM_BASE_URL` | `http://127.0.0.1:8317/v1` | OpenAI-compatible gateway base URL |
| `LLM_API_KEY` | *(empty)* | Sent as `Authorization: Bearer …` when set |
| `LLM_MODEL` | `deepseek-v4-flash` | Model name for intent detection |
| `LLM_TIMEOUT` | `30` | LLM request timeout (seconds) |
| `REDIS_URL` | `redis://127.0.0.1:6379/0` | Session store; falls back to memory |
| `BILLING_BASE_URL` | `http://127.0.0.1:8001` | Optional business backend |
| `BILLING_TIMEOUT` | `15` | Billing request timeout (seconds) |

## External service contracts

### RAG service

Aide calls these paths relative to `RAG_BASE_URL`:

| Method | Path | Used for |
|---|---|---|
| `GET` | `/health` | `/v1/rag/health` and the widget status dot |
| `POST` | `/api/chat` | One-shot knowledge answer |
| `POST` | `/api/chat/stream` | SSE knowledge answer |
| `GET` | `/api/search` | Retrieval (client helper, not wired to a route) |
| `POST` | `/api/ingest/text`, `/api/ingest/file` | Ingestion helpers |
| `GET` | `/api/documents`, `POST /api/feedback` | Admin helpers |

`POST /api/chat` request and response:

```jsonc
// request
{ "question": "...", "dept": "product|tech|company|null", "paradigm": null, "history": [] }

// response
{
  "answer": "…",
  "citations": [{ "idx": 1, "title": "…", "snippet": "…" }],
  "refused": false,
  "paradigm": "hybrid",
  "route_reason": "answered"
}
```

`POST /api/chat/stream` must emit SSE frames whose `data` is JSON with a `type`:

```
data: {"type":"citations","citations":[...]}
data: {"type":"delta","content":"…"}
data: {"type":"citations_final","citations":[...]}
data: {"type":"done","paradigm":"hybrid"}
```

`refused: true` is treated as low confidence and escalates to a human.

### LLM gateway

Standard `POST {LLM_BASE_URL}/chat/completions` with `tools` / `tool_choice: "auto"`.
Function calling is used only for intent detection and tool selection; answers come from the
RAG service or from tool-result templates.

### Billing backend (optional)

Token-authenticated "self" endpoints, called with `Authorization: Bearer <user_token>`:

| Method | Path |
|---|---|
| `GET` | `/api/billing/orders?limit=` |
| `GET` | `/api/billing/account/me` |
| `GET` | `/api/billing/transactions?limit=` |
| `GET` | `/api/agent/records?size=` |
| `GET` | `/api/billing/packages` *(public)* |
| `POST` | `/api/billing/recharge/create` |

Replace `app/integrations/billing_client.py` with your own endpoints and field mapping; the
tool layer does not need to change.

## API

| Method | Path | Description |
|---|---|---|
| `POST` | `/v1/chat` | One-shot answer: `answer/citations/need_human/reason/tool/tool_result/session_id` |
| `POST` | `/v1/chat/stream` | SSE stream: `citations` → `delta`* → `citations_final` → `done`; `tool` before tool answers |
| `GET` | `/v1/tools` | Registered tools |
| `DELETE` | `/v1/session/{session_id}` | Clear a session |
| `GET` | `/v1/rag/health` | Knowledge base health |
| `GET` | `/healthz` | Service health, including session backend |
| `GET` | `/` | Built-in web widget |

`/v1/chat` and `/v1/tools` wrap payloads as `{"code": 0, "message": "ok", "data": …}`.
`/healthz` returns `{"ok": true, "session_backend": "redis|memory"}`.

Request body:

```jsonc
{
  "question": "订单 12345 到哪了？",
  "session_id": "s1",        // optional; omit to disable persistence
  "history": [],              // used only when the server has no saved session
  "user_token": "<jwt>"       // optional; required by account tools
}
```

```bash
curl -X POST http://127.0.0.1:8010/v1/chat \
  -H 'Content-Type: application/json' \
  -H 'X-Tenant-Id: t1' \
  -d '{"question":"查一下我的订单","session_id":"s1"}'
```

Sessions are stored per tenant as `cs:{tenant}:{session_id}`; the last 12 messages are kept
with a one-day TTL. A pending write action is stored separately for 5 minutes.

## Tools

| Tool | Source | Auth | Description |
|---|---|---|---|
| `get_my_orders` | billing | token | User's purchase/recharge orders |
| `get_my_balance` | billing | token | Balance and remaining quota |
| `get_my_transactions` | billing | token | Quota/transaction history |
| `get_my_invocations` | billing | token | Recent AI tool-usage records |
| `list_packages` | billing | — | Purchasable packages |
| `recharge` | billing | token | Create a recharge order (confirmed first) |
| `get_logistics` | mock | — | Demo shipment tracking (order `12345` / `67890`) |
| `create_ticket` | mock | — | Create an after-sales ticket |

Add a tool by registering a `Tool` in `app/tools/registry.py`; its JSON schema is derived
from the `params` field and exposed to the LLM automatically.

## Project layout

```
app/
  main.py                 FastAPI app and lifespan
  config.py               RAG settings
  api/chat.py             routes, tenant header, SSE stream
  orchestrator.py         intent → tool / RAG / human, recharge flow
  intent.py               rule fast path + LLM function calling
  tools/registry.py       tool registry and executor
  tools/mock_backend.py   in-memory demo data
  session/store.py        Redis session store, memory fallback
  integrations/           rag_client / llm_client / billing_client
  static/index.html       single-file web widget
docs/
  design.md               full design notes (in Chinese)
ROADMAP.md                planned work
```

## Known limitations

- The RAG service, LLM gateway and billing backend live outside this repository.
- `X-Tenant-Id` is **trusted, not authenticated**, and CORS is not configured. Put the
  service behind your own gateway; do not expose it directly.
- Tool answers are rendered from templates, not re-written by the LLM.
- Knowledge-partition routing (`product/tech/company`) and recharge package hints are demo
  heuristics; move them to configuration for production.
- Text only — no WeChat/enterprise channels, no agent console, no admin UI.
- No automated tests yet.

## Roadmap

See [ROADMAP.md](ROADMAP.md). Near-term: real channel adapters, an agent console, an admin
back-end, an evaluation set, and LLM-polished tool answers.

## Contributing

Issues and pull requests are welcome. For behavior changes, open an issue first so the
approach can be agreed on. Keep the RAG/LLM/billing boundaries intact — the point of this
repo is that the orchestration layer stays replaceable at each edge.

## Contact

- Technical questions / bug reports: please open an [Issue](https://github.com/hyper-open/aide/issues)
  so the answer stays searchable for others.
- Chat / collaboration / licensing: add me on WeChat (scan the QR code, note "GitHub").

<p align="center"><img src="docs/images/wechat-qrcode.jpg" width="220" alt="Author WeChat"></p>

## License

[MIT](LICENSE)
