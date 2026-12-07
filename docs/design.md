# 智能客服（SaaS 多渠道）详细方案

> 版本：v1.1 · 状态：设计稿 · 日期：2026-11-19（2026-12 整理入公开仓库）
> 技术栈：Python + FastAPI + 向量库（pgvector / Milvus）+ LLM（可切换云/私有化）
> 形态：SaaS 多租户，接入网页、微信（公众号/企微/小程序）、APP(H5/SDK)
> 目标：以 RAG 知识问答为核心，配合意图路由、工单流转、人工坐席接管，形成"AI 优先、人工兜底"的全渠道客服体系。

---

## 1. 背景与目标

### 1.1 业务背景
企业客服面临三大痛点：
- **人力成本高**：80% 咨询是重复性问题（产品用法、订单、售后政策），靠人堆量不经济。
- **响应慢 / 24h 覆盖难**：夜间与非工作时段无人响应，体验差。
- **渠道分散**：网页、微信、APP 各自为政，知识不统一、数据不互通。

### 1.2 产品目标
| 维度 | 目标（可量化） |
|---|---|
| 自助解决率 | AI 独立解决 ≥ 60%（上线 3 个月），≥ 75%（6 个月） |
| 首次响应 | P95 < 1.5s（首字流式 < 800ms） |
| 人工转接率 | 复杂/投诉类以外 < 35% |
| 知识命中准确率 | Top-3 召回 ≥ 90%，答案采纳率 ≥ 85% |
| 可用性 | 99.9%，单渠道故障不影响其他渠道 |
| 多租户 | 数据逻辑隔离，支持按租户配置知识库与模型 |

### 1.3 非目标（本期不做）
- 不做通用大模型训练/微调（先用 RAG + 提示工程，必要时再上微调）。
- 不做语音外呼机器人（预留接口，二期）。
- 不做完整 CRM/ERP（通过接口对接客户已有系统）。

---

## 2. 用户与典型场景

### 2.1 角色
- **终端用户（C 端/B 端客户）**：提问、得到解答、必要时转人工。
- **客服坐席**：接收转人工会话、查看 AI 对话摘要与命中知识、处理工单。
- **知识运营**：维护知识库、审核 AI 答案、查看未命中问题。
- **租户管理员**：配置渠道、机器人人设、知识库、转人工策略、查看数据看板。
- **平台运营方（你方）**：管理租户、计费、监控。

### 2.2 关键场景（用户故事）
1. 用户在网页客服窗口问"你们的退货政策是什么？" → 机器人检索知识库，流式回答并附政策链接与来源。
2. 用户问"我的订单 12345 到哪了？" → 识别为订单查询意图 → 调用订单系统 API → 返回物流状态。
3. 用户情绪激动"你们太差了，我要投诉！" → 情绪/投诉意图识别 → 直接转人工并附上下文摘要。
4. 用户在微信里询问产品选型 → 多轮对话澄清预算/规模 → 推荐方案并留资。
5. 知识运营在后台看到"本周未命中的 Top 20 问题" → 补充知识 → 一键重建索引。

---

## 3. 总体架构

### 3.1 架构分层

```
┌─────────────────────────────────────────────────────────────────────┐
│  接入层 Channel Gateway                                             │
│  网页 Widget(JS) | 微信公众号/企微 | 小程序 | APP SDK | 开放 API      │
│  统一消息模型、签名校验、限流、渠道鉴权、消息去重                     │
└───────────────────────────────┬─────────────────────────────────────┘
                                │ 统一内部事件 (CloudEvents/JSON)
┌───────────────────────────────▼─────────────────────────────────────┐
│  会话编排层 Orchestration                                           │
│  会话管理 | 上下文管理 | 意图识别/路由 | 多轮对话状态机 | 转人工策略   │
│  (LangGraph / 自研 DAG 编排：检索 → 生成 → 工具调用 → 审核)          │
└───────┬───────────────────────────────────────────────┬─────────────┘
        │                                               │
┌───────▼───────────┐                        ┌──────────▼─────────────┐
│  RAG 知识层        │                        │  工具/业务集成层         │
│  文档解析/切分      │                        │  订单/物流/CRM/工单 API │
│  Embedding/索引     │                        │  函数调用 (Function Call)│
│  向量检索+关键词混合 │                        │  鉴权代理、超时/重试     │
│  Rerank/引用溯源    │                        └──────────┬─────────────┘
└───────┬───────────┘                                   │
        │                                               │
┌───────▼───────────────────────────────────────────────▼─────────────┐
│  模型网关 LLM Gateway                                               │
│  多模型路由(云/私有) | 提示模板 | 流式输出 | 敏感词/合规 | 成本控制    │
│  缓存(语义缓存) | 降级 | 日志/trace                                  │
└───────┬───────────────────────────────────────────────┬─────────────┘
        │                                               │
┌───────▼───────────┐   ┌───────────────────┐  ┌────────▼─────────────┐
│  数据层            │   │  人工坐席工作台     │  │  运营后台 Admin       │
│  PostgreSQL(业务)  │   │  实时会话接管       │  │  知识库/渠道/看板     │
│  pgvector/Milvus  │   │  AI 摘要/知识推荐   │  │  审核/A/B/配置        │
│  Redis(会话/缓存)  │   │  工单处理           │  │                      │
│  MinIO(文档/附件)  │   └───────────────────┘  └──────────────────────┘
│  消息队列(Kafka/   │
│  RabbitMQ)         │
└───────────────────┘
```

### 3.2 关键设计原则
- **AI 优先、人工兜底**：低置信度、敏感意图（投诉/退款争议/负面情绪）自动升级人工。
- **统一消息模型**：所有渠道归一为内部 `Message` 结构，渠道差异在 Gateway 适配，核心逻辑与渠道解耦。
- **多租户隔离**：数据行级隔离（tenant_id），知识库/模型/人设按租户可配置。
- **可观测**：每条回答可追溯（召回了哪些文档、用了哪个模型、耗时、token、成本）。
- **可降级**：LLM 或向量库故障时，降级为 FAQ 精确匹配 / 转人工，不中断服务。

---

## 4. 核心模块设计

### 4.1 接入层（Channel Gateway）
- **统一消息结构**（内部）：
```json
{
  "tenant_id": "t_001",
  "channel": "wechat_mp|web|app|openapi",
  "user_id": "渠道内唯一用户标识",
  "session_id": "会话ID(跨轮)",
  "message_id": "消息ID(幂等)",
  "type": "text|image|voice|file|event",
  "content": {"text": "..."},
  "timestamp": "2026-11-19T09:00:00+08:00",
  "meta": {"locale": "zh-CN", "client": "ios"}
}
```
- **渠道适配器**：每种渠道实现 `verify_signature / receive / send`，屏蔽微信 XML、网页 WebSocket、开放 API JSON 的差异。
- **幂等与去重**：基于 message_id + Redis SETNX，防重复处理（微信重推）。
- **限流**：按租户/用户/渠道多维度限流，保护后端。
- **消息通道**：入站消息投递到消息队列，异步处理；出站经 WebSocket / 渠道回推。

### 4.2 会话编排层（Orchestration）
核心是一条 **Agent DAG / 状态机**：
```
接收消息 → 加载上下文 → 意图识别(+实体抽取) → 路由
   ├─ 闲聊/寒暄 → 直接生成
   ├─ 知识问答 → 混合检索 → Rerank → 组装提示 → 生成(带引用)
   ├─ 业务查询 → 槽位填充 → 工具调用(订单/物流) → 生成
   ├─ 投诉/负面 → 转人工(附摘要)
   └─ 未知/低置信 → 澄清追问 或 兜底转人工
生成后 → 合规过滤 → 置信度校验 → 是否转人工 → 返回/落库
```
- **上下文管理**：Redis 存最近 N 轮 + 长期摘要（超长时滚动摘要），控制 token。
- **意图识别**：先用轻量分类（小模型/规则/embedding 相似）做粗路由，复杂场景再让 LLM 判意图。
- **多轮状态**：用状态机记录槽位（如"查订单"需要订单号），支持追问补齐。
- **转人工策略**：可配置规则（置信度阈值、关键词、情绪分值、连续 N 次未解决、用户主动要求、VIP 用户）。
- **超时与重试**：工具调用超时降级为"稍后回复/转人工"。

### 4.3 RAG 知识层
- **文档接入**：支持 PDF/Word/网页/Markdown/Excel/FAQ 表格；解析（OCR 可选）→ 清洗 → 切分（按语义/标题层级，overlap 10-15%）→ 元数据打标（租户、分类、时效、权限）。
- **索引**：Embedding（中文建议 bge-m3 / text-embedding-3 类模型）→ 存 pgvector（中小规模）或 Milvus（大规模）；同时建 BM25/关键词索引。
- **检索**：**混合检索**（向量 + 关键词，加权融合/倒数排名融合 RRF）→ **Rerank**（bge-reranker / Cross-Encoder）取 Top-K → 组装上下文。
- **生成**：提示模板强制"仅基于给定资料回答，无法回答就说不知道并建议转人工"，输出**引用来源**。
- **知识治理**：答案审核队列、未命中问题聚类、过期文档提醒、一键重建索引（增量+全量）。
- **多租户**：每个租户独立 collection/分区或 tenant 元数据过滤。

### 4.4 工具/业务集成层
- **函数调用框架**：工具注册表（参数 schema、鉴权、超时、幂等、限流）。
- 典型工具：查订单、查物流、退款进度、预约回访、创建工单、留资/发送链接。
- **安全**：工具以"服务账号+租户鉴权"代理调用，用户不可直接传参越权；写操作（退款）需二次确认 + 人工审批开关。

### 4.5 模型网关（LLM Gateway）
- **多模型抽象**：统一 `chat/completion/embedding/rerank` 接口，支持云端（多家）与私有化部署切换。
- **提示模板管理**：按租户/场景/版本管理，支持 A/B。
- **流式输出**：SSE / WebSocket 首字快速返回。
- **语义缓存**：对高频相同/近义问题命中缓存，降本提速（需注意时效性知识失效策略）。
- **合规过滤**：入站敏感词、出站合规检查（承诺/价格/隐私）、PII 脱敏。
- **成本控制**：按租户配额、token 统计、超限告警/降级。

### 4.6 人工坐席工作台
- 实时会话列表、接管/释放、AI 对话摘要、命中知识推荐、快捷回复、工单联动。
- **人机协同**：AI 起草回复 → 坐席确认发送（Copilot 模式）；坐席接管后 AI 静默观察。
- 会话质检：抽检、自动质检评分（可选）。

### 4.7 运营后台（Admin）
- 知识库管理、渠道配置、机器人人设与提示管理、转人工规则、数据看板（解决率/转接率/满意度/未命中问题）、租户与计费（平台侧）。

---

## 5. 关键技术选型

| 领域 | 选型建议 | 理由 |
|---|---|---|
| 后端框架 | FastAPI + Pydantic v2 | 异步、类型安全、OpenAPI 自动文档、生态成熟 |
| 关系库 | PostgreSQL 16 | 业务数据 + 天然支持 pgvector |
| 向量库 | pgvector（起步）→ Milvus（规模化） | 先简后强，避免过早引入复杂组件 |
| 缓存/会话 | Redis 7 | 会话上下文、限流、语义缓存、消息去重 |
| 消息队列 | RabbitMQ（起步）/ Kafka（高吞吐） | 异步解耦、削峰 |
| 对象存储 | MinIO / S3 | 文档与附件 |
| 编排 | LangGraph 或自研轻量 DAG | 多步 Agent 流程可控可观测 |
| Embedding | bge-m3 / 云厂商 embedding | 中文效果好、可私有化 |
| Rerank | bge-reranker-v2 | 提升 Top-K 精度 |
| LLM | 云端 API + 私有化可选 | 通过网关抽象，随时切换 |
| 前端 | React + TypeScript（Admin/坐席台）+ 轻量 Widget SDK | 生态好 |
| 部署 | Docker + K8s + Helm | 多租户弹性伸缩 |
| 可观测 | OpenTelemetry + Prometheus + Grafana + Loki | trace/指标/日志统一 |

> 原则：**起步用最简单的可行组件，保留规模化演进路径**（pgvector→Milvus、RabbitMQ→Kafka）。

---

## 6. 数据模型（核心表，PostgreSQL）

```sql
-- 租户
CREATE TABLE tenants (
  id            TEXT PRIMARY KEY,
  name          TEXT NOT NULL,
  plan          TEXT,                    -- 套餐
  status        TEXT DEFAULT 'active',
  created_at    TIMESTAMPTZ DEFAULT now()
);

-- 渠道
CREATE TABLE channels (
  id            TEXT PRIMARY KEY,
  tenant_id     TEXT NOT NULL REFERENCES tenants(id),
  type          TEXT NOT NULL,           -- wechat_mp/web/app/openapi
  config        JSONB NOT NULL,          -- 密钥/回调地址等（加密存储）
  status        TEXT DEFAULT 'active'
);

-- 终端用户
CREATE TABLE end_users (
  id            TEXT PRIMARY KEY,
  tenant_id     TEXT NOT NULL,
  channel       TEXT NOT NULL,
  external_id   TEXT NOT NULL,           -- 渠道内 user id
  profile       JSONB,
  UNIQUE (tenant_id, channel, external_id)
);

-- 会话
CREATE TABLE conversations (
  id            TEXT PRIMARY KEY,
  tenant_id     TEXT NOT NULL,
  end_user_id   TEXT NOT NULL,
  channel       TEXT NOT NULL,
  status        TEXT DEFAULT 'ai',       -- ai|human|closed
  assignee_id   TEXT,                    -- 坐席
  summary       TEXT,                    -- AI 滚动摘要
  created_at    TIMESTAMPTZ DEFAULT now(),
  updated_at    TIMESTAMPTZ DEFAULT now()
);

-- 消息
CREATE TABLE messages (
  id            TEXT PRIMARY KEY,
  conversation_id TEXT NOT NULL REFERENCES conversations(id),
  sender        TEXT NOT NULL,           -- user|bot|agent
  type          TEXT NOT NULL,
  content       JSONB NOT NULL,
  meta          JSONB,                   -- 意图/置信度/召回引用/耗时/token/成本
  created_at    TIMESTAMPTZ DEFAULT now()
);

-- 知识文档 & 分片
CREATE TABLE documents (
  id            TEXT PRIMARY KEY,
  tenant_id     TEXT NOT NULL,
  title         TEXT,
  source_url    TEXT,
  category      TEXT,
  status        TEXT DEFAULT 'active',   -- active|expired|archived
  effective_at  TIMESTAMPTZ,
  expired_at    TIMESTAMPTZ,
  created_at    TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE chunks (
  id            TEXT PRIMARY KEY,
  document_id   TEXT NOT NULL REFERENCES documents(id),
  tenant_id     TEXT NOT NULL,
  content       TEXT NOT NULL,
  embedding     VECTOR(1024),            -- pgvector
  metadata      JSONB,
  created_at    TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX ON chunks USING ivfflat (embedding vector_cosine_ops);

-- 工单
CREATE TABLE tickets (
  id            TEXT PRIMARY KEY,
  tenant_id     TEXT NOT NULL,
  conversation_id TEXT,
  title         TEXT,
  category      TEXT,
  priority      INT DEFAULT 3,
  status        TEXT DEFAULT 'open',     -- open|pending|resolved|closed
  assignee_id   TEXT,
  created_at    TIMESTAMPTZ DEFAULT now()
);

-- 未命中问题 & 答案审核
CREATE TABLE unanswered_questions (
  id            TEXT PRIMARY KEY,
  tenant_id     TEXT NOT NULL,
  question      TEXT NOT NULL,
  intent        TEXT,
  count         INT DEFAULT 1,
  last_seen_at  TIMESTAMPTZ DEFAULT now()
);
```

---

## 7. 接口设计（REST + WebSocket 摘要）

### 7.1 对外开放/Widget
- `POST /v1/chat/completions` — 发送消息，支持 `stream=true`(SSE 流式)。
  - 入参：`{session_id?, channel, user_id, message:{type,content}, meta}`
  - 出参(流式)：`data: {delta, citations[], need_human, conversation_id}` / `[DONE]`
- `WS /v1/ws/chat?token=...` — 双向实时会话。
- `POST /v1/webhooks/{channel}` — 渠道回调（微信验证 + 消息接收）。
- `POST /v1/feedback` — 用户对回答点赞/踩 + 反馈原因（用于评估与优化）。

### 7.2 坐席/运营后台
- 会话：`GET /admin/conversations`、`GET /admin/conversations/{id}/messages`、`POST /admin/conversations/{id}/takeover|release|reply`
- 知识库：`POST /admin/documents`(上传)、`POST /admin/documents/{id}/reindex`、`GET /admin/documents`
- 未命中：`GET /admin/unanswered`、`POST /admin/unanswered/{id}/create-doc`
- 配置：`PUT /admin/tenants/{id}/bot-config`（人设、提示、转人工规则、模型）
- 看板：`GET /admin/metrics?range=7d`（解决率、转接率、满意度、token 成本）

### 7.3 统一返回规范
```json
{ "code": 0, "message": "ok", "data": {...}, "trace_id": "..." }
```

---

## 8. 关键流程（时序）

### 8.1 一次 AI 问答
```
User → Gateway(校验/去重) → MQ → Orchestrator
  Orchestrator: 载入上下文 → 意图识别
  → (知识问答) 向量+关键词混合检索 → Rerank → 组装提示含引用
  → LLM Gateway 流式生成 → 合规过滤 → 置信度校验
  → 返回 Gateway → 渠道回推（流式）
  → 落库 messages(含引用/耗时/token) + 埋点
```

### 8.2 转人工
```
触发(低置信/投诉/用户要求/VIP/连续未解决)
  → Orchestrator 生成对话摘要 → 置 conversation.status=human
  → 分配坐席(技能路由/轮询) → 推送坐席台 → 通知用户"正在接入人工"
  → 坐席接管(AI 静默) → 处理/建工单 → 关闭会话
```

### 8.3 知识更新
```
上传/编辑文档 → 解析切分 → 打标签 → embedding → 增量入库
  → 审核(可选) → 生效；过期文档定时提醒/自动下线
```

---

## 9. 非功能设计

### 9.1 性能与容量（初始目标）
- 单实例支撑 QPS 200（AI 问答 20 QPS/并发会话 500），水平扩展。
- 首字延迟 P95 < 800ms（依赖 LLM，设置流式+超时）。
- 检索 P95 < 150ms（万级分片）。
- 容量规划：知识分片约百万级 → 迁移 Milvus 阈值提前预留。

### 9.2 安全与合规
- **多租户隔离**：行级 tenant_id + 查询强制注入；向量检索带 tenant 过滤。
- **数据安全**：渠道密钥加密（KMS/加密字段）；PII 脱敏；日志不落原始敏感对话。
- **访问控制**：RBAC（平台/租户管理员/坐席/知识运营）；API 鉴权 JWT + 租户 scope。
- **合规**：内容过滤、留痕审计、数据保留策略、用户可撤回/删除。
- **模型安全**：提示注入防护（输入隔离、工具权限最小化）、输出违规拦截。

### 9.3 可观测与评估
- 全链路 trace（一次问答一个 trace_id），指标：解决率、转接率、首响、token/会话成本、检索命中率。
- **离线评估集**：构建问答评测集，回归测试准确率；**线上 A/B** 对比提示/模型版本。
- 告警：错误率、时延、LLM 配额、未命中率突增。

### 9.4 降级与容灾
- LLM 故障 → 降级 FAQ 精确匹配 + 提示可转人工。
- 向量库故障 → 关键词 BM25 兜底。
- MQ 堆积 → 限流 + 排队提示；渠道故障隔离。

---

## 10. 里程碑与排期（建议 12 周 MVP → 迭代）

| 阶段 | 周期 | 交付物 |
|---|---|---|
| M0 需求与设计 | 1 周 | 本方案评审、接口/数据模型定稿、评测集雏形 |
| M1 骨架 | 2 周 | FastAPI 骨架、多租户、统一消息模型、网页 Widget 打通 |
| M2 RAG 核心 | 2 周 | 文档接入/切分/索引、混合检索+Rerank、带引用问答（流式） |
| M3 编排与转人工 | 1.5 周 | 意图路由、多轮槽位、转人工策略、坐席工作台基础 |
| M4 渠道 | 1.5 周 | 微信公众号/企微/APP SDK 接入 |
| M5 运营后台 | 1.5 周 | 知识库管理、未命中、看板、机器人配置 |
| M6 评测与上线 | 1.5 周 | 评测集回归、压测、安全审计、灰度上线 |
| 缓冲 | 1 周 | 修复与打磨 |

**MVP 范围**：网页 + 微信单渠道、FAQ/知识问答、人工转接、基础运营后台。
**二期**：工具调用（订单/物流）、多轮复杂业务、语音、私有化部署、A/B 平台、自动质检。

---

## 11. 团队与分工（参考）
- 后端 2（Gateway/编排/RAG/工具）
- 前端 1（Widget + 后台）
- 算法/AI 1（检索/提示/评测）
- 产品/运营 1（知识库、评测集、话术）
- 测试/运维 0.5~1

---

## 12. 成本估算（粗算，按云 API）
- LLM：按平均每次问答 input 2k / output 300 token 估，结合语义缓存与 FAQ 直答可降 30-50%。
- Embedding/Rerank：一次性建库 + 增量，成本较低。
- 基础设施：K8s + PG + Redis + 对象存储，起步可单机/小集群。
- **建议**：上线前设定每租户 token 配额与成本看板，避免失控。

---

## 13. 风险与应对

| 风险 | 影响 | 应对 |
|---|---|---|
| 知识质量差导致答非所问 | 解决率低、体验差 | 知识治理流程 + 未命中闭环 + Rerank + 人工兜底 |
| LLM 幻觉 | 错误承诺/合规风险 | 强制"仅依据资料"、引用溯源、敏感场景转人工、出站合规 |
| 提示注入/越权工具调用 | 安全事故 | 输入隔离、工具最小权限、写操作双确认与审批 |
| 多租户数据泄露 | 严重合规问题 | 行级隔离 + 检索过滤 + 渗透测试 |
| 延迟高/成本高 | 体验与成本 | 流式、语义缓存、模型路由（简单问题小模型） |
| 渠道政策变化（微信） | 接入受限 | 适配层解耦，多渠道并行 |
| 坐席接管体验断层 | 用户重复描述 | 转人工附 AI 摘要与上下文 |

---

## 13.1 实战踩坑记录（已落地项目真实问题）

> 以下为在本项目接入 Docker 版 Agentic RAG 知识库时实际遇到并修复的问题，供后续复用参考。

### 坑 1：RAG 混合检索的"精排"把正确答案挤下去
- **现象**：短查询（如"上下班时间是几点"）的参考来源出现大量无关文档（差旅报销、架构设计、故障SLA）。
- **根因**：
  1. 精排用 `set(query.lower())` 把中文**拆成单字**算覆盖率，高频字（时/间/是）制造噪音；
  2. 覆盖率量纲（`cover*0.5`）**压过** RRF 排名分（`rrf≈0.03`），排序被覆盖率主导。
- **修复**：中文按"实词+二元组+短语"提关键词（过滤停用字与通用词），RRF 分数 min-max 归一后与覆盖率 **7:3 加权**。
- **教训**：混合检索的"融合排序"必须**统一分数量纲**；中文关键词**绝不能按单字**算匹配度。

### 坑 2：流式接口未做引用过滤
- **现象**：网页（走 `/api/chat`）引用正常，但第三方/客服走 `/api/chat/stream` 时把全部召回当来源返回。
- **根因**：`/api/chat` 生成后有 `filter_cited()` 只留答案实际引用的 `[n]`；而流式接口在答案生成前就把全部 citations 发出，无法事后过滤。
- **修复**：流式结束后补发 `citations_final` 事件（按答案 `[n]` 过滤），前端以其覆盖展示。
- **教训**：**同一能力有多条接口路径时，要保证语义一致**；流式场景下"引用过滤"需专门设计（延后确认）。

### 坑 3：知识问答 vs 业务工具的意图边界
- **现象**："退款政策是怎样的"（知识查询）不应触发"退款进度"工具；"我要退款"（办事）才应转人工/工具。
- **应对**：意图识别采**规则快通道 + LLM function-calling 兜底**双层；工具触发词收窄为明确动作（我要退款/申请退款/退钱），政策类查询走知识库。

---

## 14. 验收标准（MVP）
- [ ] 网页 + 微信渠道可收发消息，会话连贯。
- [ ] 知识问答 Top-3 召回 ≥ 85%，答案带引用来源。
- [ ] 低置信/投诉可自动转人工，坐席可见 AI 摘要。
- [ ] 运营后台可上传文档并重建索引，未命中问题可见。
- [ ] 首字延迟 P95 < 1s，可用性达标，有全链路 trace。
- [ ] 多租户隔离与权限通过安全测试。
- [ ] 评测集回归通过率达标，具备降级预案。

---

## 15. 后续建议
1. 先做 **最小闭环**（单渠道 + RAG 问答 + 转人工 + 后台），快速拿到真实数据与反馈。
2. 用真实未命中问题驱动知识补齐与提示优化，形成"数据飞轮"。
3. 再逐步叠加工具调用、多渠道、语音与私有化，避免一次性铺大摊子。

### 15.1 当前落地进展（Aide Demo）
- [x] 接入 Docker 版 Agentic RAG 知识库（`/api/chat` + `/api/chat/stream`）。
- [x] 引用溯源 + 流式输出 + `citations_final` 引用过滤。
- [x] 意图路由（product/tech/company 知识分区）+ 转人工判断。
- [x] **工具调用**：查订单 / 查物流 / 建工单（规则 + LLM function-calling 双层意图识别，
  业务后台通过 `app/integrations/billing_client.py` 适配，mock 后端可替换为真实 API）。
- [x] 会话持久化（Redis，不可用时降级内存）、多租户、Docker 化。
- [ ] 渠道接入（网页独立 Widget、微信公众号/企微）、坐席工作台、运营后台 —— 见 `ROADMAP.md`。
