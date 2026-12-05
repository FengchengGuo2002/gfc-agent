# 智能客服 Agent（gfc_agent）

一个可流式、可核验、可转人工的电商客服后端。FastAPI + LangGraph + PostgreSQL(pgvector)，SSE 推送回答，订单查询必须过身份核验，投诉自动建工单转人工。

> 设计依据：项目根目录外部的《项目开始.md》v1.1；与设计文档的偏离见 [docs/实施计划.md](docs/实施计划.md) §0。

## 这个项目能做什么

| 能力 | 说明 |
|---|---|
| 流式问答 | `POST` 消息立即返回 `202`，回答走 SSE；断线带游标续传，刷新不丢 |
| 知识库问答 | Markdown 入库 → 切片 → bge-m3 向量 → pgvector 检索；回答带 `[k1]` 引用 |
| 订单查询 | 必须「订单号 + 手机后四位」核验，HMAC 比对、失败计数、锁定；模型永远拿不到明文手机号 |
| 转人工 | 投诉类自动入队（优先级 1），坐席接口接单/发言，超时未接单自动建工单 |
| 安全 | 注入清洗、话术红线、PII 掩码、输出审核；**未过审文本绝不下发** |
| 可观测 | `/metrics` 四个指标、结构化日志、全链路 `trace_id` |

## 架构

```mermaid
flowchart LR
  C[浏览器 /web] -->|POST /v1/sessions/.../messages| A[FastAPI]
  C -->|GET /stream SSE| A
  A --> S[turn_service]
  S --> G[LangGraph 七节点]
  G -->|retrieve| R[(pgvector)]
  G -->|order_lookup| O[(mock_order)]
  G -->|投诉| H[(handoff 队列)]
  S --> E[(message / message_event)]
  W[handoff_worker] -->|超时| T[(ticket)]
  A -->|/metrics| M[Prometheus 文本]
```

七节点：`intake → guard_in → route → retrieve/act → compose → guard_out → respond`。全部是纯函数（只返回状态增量），副作用留在 `services/`。

## 快速开始（Windows，无 Docker）

前置：Python 3.12、[uv](https://docs.astral.sh/uv/)、Git。数据库用**便携版 PostgreSQL 16 + pgvector**，不需要装服务、不需要管理员。

```powershell
# 1. 依赖（不激活虚拟环境，统一 uv run）
uv sync

# 2. 起数据库（首次会 initdb，之后是 start）
.\scripts\db.cmd init
.\scripts\db.cmd start
.\scripts\db.cmd status          # 期望：accepting connections + vector 0.6.2

# 3. 建表
uv run alembic upgrade head

# 4. 造订单种子（3 条 mock 订单，手机后四位见脚本注释）
uv run python scripts\seed_orders.py

# 5. 知识库入库（首次需在 .env 填 GFC_EMBEDDING_API_KEY）
uv run python -m gfc_agent.rag.ingest --path .\knowledge

# 6. 启动
uv run uvicorn gfc_agent.main:app --port 8011
```

打开 `http://127.0.0.1:8011/web/`。

`.env` 最少要填：`GFC_LLM_API_KEY`（对话模型）、`GFC_EMBEDDING_API_KEY`（向量模型，硅基流动）、`GFC_API_KEY`（坐席接口）。模板见 `.env.example`。

## 质量门禁

```powershell
.\scripts\check.ps1        # ruff check + ruff format --check + mypy + pytest
uv run python evals\run_eval.py   # 100 例评测，通过率 ≥ 85%
```

当前：`mypy` 91 个文件无错、`pytest` 99 passed、评测 100/100。

## 目录

```
src/gfc_agent/
  api/            路由（sessions / handoffs / health）+ SSE + 依赖
  services/       会话、消息、事件、核验、转人工、工单、审计、保留清理
  agent/          LangGraph 图、节点、状态、prompt、运行时
  tools/          工具注册表（权限三级：read / write / danger）
  rag/            解析、切片、向量化、检索、ingest CLI
  llm/            模型网关（唯一出口 + 重试 + 预算）
  storage/        asyncpg 连接、迁移、仓储
  security/       HMAC 核验、PII 掩码
  observability/  日志与指标
knowledge/        知识库语料（Markdown）
evals/            评测集与报告
web/              单文件前端（原生 HTML/JS）
scripts/          db.cmd / db.ps1 / check.ps1 / 种子与冒烟
docs/             开发日志、缺陷台账、实施计划、API 契约、ADR
deploy/           Dockerfile / compose / nginx（已交付，本机未构建验证）
```

## 文档

| 文件 | 内容 |
|---|---|
| [CHANGELOG.md](CHANGELOG.md) | 版本变更记录（当前 v0.1.0） |
| [docs/项目设计.md](docs/项目设计.md) | 完整设计文档：决策、架构、七节点、契约、DDL、验收 |
| [docs/Agent_README.md](docs/Agent_README.md) | 详细技术说明、时序图、不妥协规则 |
| [docs/开发日志.md](docs/开发日志.md) | P0–P8 每阶段完成项、决策、踩坑 |
| [docs/缺陷台账.md](docs/bug.md) | 所有环境/代码/测试/流程缺陷与根因 |
| [docs/实施计划.md](docs/实施计划.md) | 施工顺序、验收标准、与设计文档的偏离 |
| [docs/api.md](docs/api.md) | HTTP 契约、SSE 事件表、错误码 |
| [docs/adr/](docs/adr/) | 架构决策记录 |

## 已知限制

- 单进程事件总线：多 worker / 多实例收不到彼此的事件（接 Redis 后解）
- `/metrics` 是进程内计数，重启归零；多 worker 各算各的
- 用户侧接口无鉴权，仅坐席接口需要 `X-API-Key`
- 会话上下文存在浏览器 `localStorage`，换设备即丢（服务端消息仍在库里）
- 订单为 `mock_order` 种子数据，没有对接真实订单系统
- `deploy/` 下的容器编排未在本机构建验证过

## License

MIT，见 [LICENSE](LICENSE)。
