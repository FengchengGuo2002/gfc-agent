# 变更日志

本文件记录项目的用户可见变更。格式参考 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，
版本号遵循 [语义化版本](https://semver.org/lang/zh-CN/)。

## [0.1.0] - 2026-12-03

首个可运行版本：FastAPI + LangGraph + PostgreSQL(pgvector) 的智能客服 Agent，
实现「问答 → 知识库引用 → 订单核验 → 转人工工单」闭环，带 100 例评测与 GitHub Actions 门禁。

### 新增

- **会话与流式通道**：`POST /v1/sessions` 建会话（自带问候语并入库）、`POST /v1/sessions/{id}/messages`
  立即 202 + `stream_url`、`GET /v1/sessions/{id}/stream` 走 SSE（`last_event_id` 断点续传、
  15s 心跳、队列满推 `STREAM_SLOW`、事件保留 90 天并由后台任务清理）。
- **LangGraph 七节点**：`intake → guard_in → route → retrieve / act → compose → guard_out → respond`，
  单会话 8 轮、单轮 12k token 预算、工具单轮 3 次上限。
- **模型网关**：唯一出口 `llm/client.py`，支持 main/cheap 双档、429/5xx 指数退避、超时分层、
  预算记账；业务代码不得直接实例化 `AsyncOpenAI`。
- **知识库**：`python -m gfc_agent.rag.ingest` 六阶段入库（hash 幂等、`version+1`、先删后插、
  全程 advisory lock）、`【title > heading】` 前缀、bge-m3 1024 维、HNSW + 全文降级；
  回答以 `[k1]` 标注引用，`citation` 事件下发结构化引用。
- **订单核验**：`POST /v1/sessions/{id}/verify`，订单号 + 手机后四位，HMAC-SHA256 常量比较、
  失败计数与 30 分钟锁定（先判锁再比对，不泄露尾号对错）、50ms 对齐防枚举。
- **转人工与工单**：投诉/退款意图自动转人工（`handoff` 表即队列，`FOR UPDATE SKIP LOCKED` 抢占）、
  坐席接口需 `X-API-Key`、超时 worker 自动建单（`T{YYYYMMDD}{4位}`，`handoff_id` 唯一保证幂等）。
- **可观测**：`GET /metrics` 暴露 `sse_reconnect_total` / `handoff_timeout_total` /
  `verify_lock_total` / `kb_ingest_docs_total`；`/healthz` 与 `/readyz` 分离。
- **评测**：`evals/run_eval.py` 100 例（consult 40 / order 20 / complaint 18 / guard 22），
  通过率阈值 85%，支持 `--id` / `--group` / `--limit`。
- **网页**：`web/index.html` 单页（零构建），建会话、流式渲染、引用展示、核验面板、转人工保活。
- **工程**：alembic 四个迁移（`0001_init` / `0002_knowledge` / `0003_orders` / `0004_handoff`）、
  `scripts/db.cmd`（便携 PG 16.2 + pgvector 0.6.2）、`scripts/check.cmd` 门禁、CI 三作业
  （lint / test 带 pgvector 服务 / eval 缺 secrets 显式跳过）。
- **文档**：`docs/api.md`（端点、SSE 事件、21 个错误码）、ADR 0001（LangGraph）与 0002（SSE）、
  `docs/实施计划.md`、`docs/开发日志.md`、`docs/bug.md`。

### 变更

- 检索阈值标定为 **0.55**（正例最低 0.6956、负例最高 0.5175 之间），并加相对下限 0.75；
  设计文档默认的 0.35 会放行「谢谢」这类泛化提问。
- 路由改为「关键词快路 + 模型兜底」：关键词只判意图，不判名词（避免「你们发什么快递」被当成订单查询）。
- compose 先取全文、过 `guard_out` 再审、由 `turn_service` 分片下发，牺牲首字延迟换取「绝不下发未过审文本」。
- 多轮上下文直接读 `message` 表，不启用 LangGraph checkpoint（单一事实源）。

### 修复

- BUG-006：幂等回查移到抢锁之前，重复提交不再返回 409。
- BUG-007：`blocked` 一词双义导致红线兜底被当成空消息。
- BUG-011：`Database` 补齐 `Db` 协议，检索异常不再被吞成 `retrieve_failed`。
- BUG-013：`--prune` 空目录提前返回、`--dry-run` 不预览删除清单。
- BUG-017：`route=order` 不再跑检索，订单事实不再被引用契约误伤。
- BUG-018：前端监听器作用域错误导致整页按钮失效。
- BUG-019/020：关键词快路把「发货」「快递」和「订单」一律判成订单意图。
- TEST-010/011：CI 的 `GFC_ENV=ci` 非法取值、test 作业缺 `mock_order` 种子。
- 其余见 [docs/bug.md](docs/bug.md)（ENV/BUG/TEST/INC 编号不复用）。

### 已知限制

- 事件总线是进程内的，**多 worker 不互通**；Redis 适配层延后。
- `/metrics` 为进程内计数，多进程各算各的。
- 用户侧接口无鉴权（设计如此：会话 ID 即凭证）；坐席接口才有 `X-API-Key`。
- 会话上下文存 `localStorage`，换浏览器即丢；服务端不提供会话列表接口。
- 订单来源是 `mock_order` 种子表，未对接真实 OMS。
- `deploy/` 三件套（Dockerfile / compose / nginx）只做了离线结构校验，**镜像未构建、compose 未真跑**。

### 未验证

- `deploy/docker-compose.yml` 的镜像拉取、`uv sync --frozen` 分层缓存、nginx 关缓冲后的 SSE 逐字到达。
- 多实例部署下的事件广播与限流。
