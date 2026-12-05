# 智能客服 Agent（gfc_agent）

按《项目开始.md》(v1.1) 从 0 到 1 实现的智能客服后端：先打通基础问答，再逐步加知识库、订单核验、转人工。

- 目标与设计：`项目开始.md`（本地设计文档，不在仓库内）
- 本项目设计文档：`docs/项目设计.md`（v1.0，按实际实现成文）
- 施工计划：`docs/实施计划.md`（P0–P8 顺序、验收、决策点）
- 进度与决策：`docs/开发日志.md`
- 缺陷记录：`docs/bug.md`

## 技术栈

| 项 | 选择 | 说明 |
|---|---|---|
| 语言/包管理 | Python 3.12 + uv | venv 不激活，统一 `uv run` |
| Web | FastAPI + sse-starlette | SSE 流式，不用 WebSocket |
| 编排 | LangGraph | 只在 `agent/` 内使用 |
| 数据库 | PostgreSQL 16.2（便携，`.local\pgsql`） | 端口 55432，`trust` 认证 |
| 向量 | pgvector 0.6.2 | `vector(1024)` + HNSW |
| 迁移 | alembic（async 模板） | 迁移内手写 SQL，不做 ORM |
| 模型 | DeepSeek `deepseek-chat` | key 走 `.env`，不入库 |
| 日志 | structlog | dev 彩色 / prod JSON |

无 Docker、无 Redis：便携 PG 替代容器；Redis 缺失时走单进程/DB 兜底。

## 目录（当前）

```
src/gfc_agent/
  config.py            Settings（前缀 GFC_）+ get_settings()
  errors.py            ErrorCode / AppError（§8.4 15 条 + 3 条扩展）
  main.py              app = create_app()
  api/
    app.py             create_app(*, db, runtime)、lifespan、异常处理、/web 挂载
    deps.py            get_db / get_bus / get_turns
    schemas.py         请求/响应模型（message / session / stream）
    routes/health.py   /healthz、/readyz
    routes/sessions.py 会话 CRUD、发消息(202)、SSE /stream
  agent/
    state.py           TurnState / Citation / Route / ToolObservation
    deps.py            NodeDeps（settings / budget / complete / retrieve / run_tool 注入）
    graph.py           StateGraph 装配（8 节点：intake→guard_in→route→act→retrieve→compose→guard_out→respond）
    runtime.py         TurnResult / Runtime 协议 / GraphRuntime（含工具门禁 _run_tool）
    nodes/             intake guard_in route act retrieve compose guard_out respond
    prompts/           system / route / compose_consult / compose_order / verify_required / verify_locked / order_unavailable / fallback
  tools/
    base.py            ToolSpec / ToolResult / ToolContext
    registry.py        名称 → 规格 + 实现
    orders.py          order_lookup（read，需核验）
  security/identity.py HMAC-SHA256 手机号哈希 / compare_digest
  llm/
    client.py          唯一模型出口：complete / stream、重试、超时、预算
    router.py          main / cheap 选型与降级
    budget.py          Budget / BudgetExceeded
  services/
    session_service.py 会话创建/读取/关闭
    message_service.py 用户消息、回答占位、历史裁剪、client_msg_id 幂等回查
    event_service.py   事件落库 → 广播 → 重放
    event_bus.py       同会话订阅者队列（背压 + 慢客户端断流）
    turn_service.py    单轮执行：route/citation/handoff/delta/done、失败落库
    order_provider.py  OrderProvider 协议 + MockOrderProvider（读 mock_order）
    identity_service.py 核验（HMAC 比对 / 失败计数 / 锁定 / 滑动续期）
    handoff_service.py  入队 / 接单 / 结单 / 坐席消息（写 handoff_message 事件）
    handoff_worker.py   超时扫描：先建工单再改超时状态，每 5s 一轮
    audit_service.py    审计落库（失败只 warning，不影响业务）
  domain/policy.py      HANDOFF_RULES（complaint 1 / manual 2 / other 3）
  observability/logging.py
  storage/
    db.py              Database(asyncpg)、DbProbe、Db(Protocol)、jsonb codec
    models.py          SessionRow / MessageRow / MessageEventRow / HandoffRow / TicketRow
    repos/             sessions / messages / events / knowledge / handoffs / tickets / audit
web/index.html         聊天页（原生 JS，EventSource + 断线重连带游标 + 转人工保活流）
migrations/            alembic（0001_init / 0002_knowledge / 0003_orders / 0004_handoff）
rag/                   ingest / parsers / chunker / embedding / retriever / pgvector
knowledge/             faq.md、policy.md（示例语料，12 个 chunk）
evals/                 calibrate.py、thresholds.json
tests/                 conftest + unit/ + integration/
scripts/db.ps1         便携 PG 启停（PowerShell 实现）
scripts/db.cmd         同上的 .cmd 包装，绕执行策略，推荐入口
scripts/check.ps1      一键门禁
scripts/llm_smoke.py   模型连通性冒烟（非流式 / 流式 / 预算）
```

## 快速开始

```powershell
uv sync                                                  # 建/同步 venv
.\scripts\db.cmd start                                   # 启便携 PG（16.2 + pgvector 0.6.2）
uv run alembic upgrade head                              # 建表
uv run uvicorn gfc_agent.main:app --port 8011            # 启服务（必须在上一步之后）
```

浏览器打开 **http://127.0.0.1:8011/web/**（不要双击 `index.html`，`file://` 下 `fetch` 会被安全策略拒绝）。

自检：

```powershell
curl.exe http://127.0.0.1:8011/healthz                   # {"status":"ok"}
curl.exe http://127.0.0.1:8011/readyz                    # db/vector 就绪
curl.exe -o NUL -w "%{http_code}`n" http://127.0.0.1:8011/web/   # 200
uv run pytest -q                                         # 全绿（以实际输出为准；数据库未起会 skip 集成用例）
```

## 当前进度

| 阶段 | 交付 | 状态 |
|---|---|---|
| P0 | 仓库 / 便携 PG / 依赖 | ✅ 2026-11-28 |
| P1 | 骨架 + healthz/readyz + 门禁 | ✅ 2026-11-28 |
| P2-1 | alembic + session/message/message_event | ✅ 2026-11-29 |
| P2-2 | 仓储层（原子 seq / 幂等 / 事件重放） | ✅ 2026-11-29 |
| P2-3 | 消息接口 + SSE 流 + 事件重放 | ✅ 2026-11-30 |
| P3 | 模型网关 + LangGraph 7 节点 + 网页问答闭环 | ✅ 2026-11-30 |
| P4 | RAG ingest / retriever / 引用 | ✅ 2026-12-01 |
| P5 | mock_order + 身份核验 + 工具拦截 | ✅ 2026-12-02 |
| P6 | 转人工 + 工单（complaint 自动入队 / 坐席接口 / 超时建单） | ✅ 2026-12-02 |
| P7 | 评测（100 例）+ 4 指标 + 事件保留清理 | ✅ 2026-12-03 |
| P8 | CI / 根 README / API 契约 / ADR / MIT / v0.1.0 | ✅ 2026-12-03 |

## 不妥协规则

1. `langgraph` 只允许出现在 `agent/`
2. 模型调用只走 `llm/client.py`
3. 图节点是纯函数，副作用由 services 注入
4. 工具三级权限：`read` / `write` / `danger`
5. 退款类只建工单转人工，不让模型执行
6. 身份核验写在代码里，不依赖 prompt
7. 评测进 CI

## 质量门禁

```powershell
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest -q
```

四项全绿才算一个阶段完成；集成用例需要数据库在跑，否则会 skip（`7 skipped`）。

## 已知限制

- 单进程内会话锁 + 进程内事件总线：多实例部署未验证，多进程下 SSE 收不到别的进程发布的事件（P8 处理）
- 用户侧接口无鉴权；坐席接口（`/v1/handoffs*`）需 `X-API-Key`（`GFC_API_KEY`，未配置时非 prod 放行）；无限流
- 事件表有清理任务（`services/event_retention.py`，默认保留 90 天，每小时一批 1 万条）；多进程部署时每个 worker 都会跑一份
- 先审后发：整段回答过审后才切片下发，首字延迟≈一次完整模型调用（增量审核留待后续评估）
- 多轮上下文按条数/字符裁剪，无 token 级裁剪、无摘要
- `/metrics` 是进程内计数：单进程 uvicorn 下准确，多 worker 会各算各的（P8 上 Redis 后统一）
- 数据库不可用时创建会话返回 400，语义应为 503（BUG-009 待修）
- 网页无 Markdown 渲染；引用以正文 `[k1]` 呈现，无侧栏溯源列表（P6 后按需补）
- 知识库问答依赖云端 embedding API（硅基流动）；离线环境需 `GFC_EMBEDDING_PROVIDER=hash`（仅验证链路，无语义）
- 订单数据来自 `mock_order` 种子表（3 条，`scripts/seed_orders.py`）；接真实 OMS 只需实现 `OrderProvider.get_order/get_phone_hash`
- 会话上下文存在浏览器 `localStorage`（`gfc.cursor` = 会话 ID + 事件游标），换浏览器或清缓存即丢；无服务端会话列表/登录态（P8 处理）


# 时序图

> 约定：任何改变事件顺序/参与方的改动，必须在同一轮同步本图（P4 已更新到「检索 + 引用」形态）。

``` mermaid
sequenceDiagram
    autonumber
    participant C as 浏览器 (web/index.html)
    participant A as FastAPI (routes/sessions.py)
    participant S as services (session/message/turn)
    participant G as LangGraph (agent/)
    participant B as EventBus (进程内)
    participant D as PostgreSQL
    participant E as Embedding API (硅基流动 bge-m3)
    participant O as OrderProvider (mock_order)
    participant L as DeepSeek

    C->>A: POST /v1/sessions
    A->>S: session_service.create
    S->>D: INSERT session
    A-->>C: 201 {session_id}

    opt 身份核验（P5）
        C->>A: POST /v1/sessions/{id}/verify<br/>{order_no, phone_tail}
        A->>S: identity_service.verify（先 sleep 50ms，订单不存在也等这么久）
        S->>D: SELECT count(*) FROM identity_verification<br/>WHERE result='fail' AND created_at > now()-30min
        alt 失败 ≥ 3 次
            A-->>C: 429 VERIFY_LOCKED（锁定判定先于比对，不泄露尾号对错）
        end
        S->>D: SELECT phone_hash FROM mock_order WHERE order_no=$1
        S->>S: HMAC-SHA256("{order_no}:{tail}") + hmac.compare_digest
        alt 不匹配 / 订单不存在
            S->>D: INSERT identity_verification(result='fail')
            A-->>C: 401 VERIFY_FAILED {remaining_attempts}
        else 匹配
            S->>D: INSERT identity_verification(result='ok')<br/>UPDATE session SET verified_order_no, verified_until=now()+30min
            A-->>C: 200 {verified, order_no, expires_at, order}
        end
    end

    C->>A: POST /v1/sessions/{id}/messages<br/>{content, client_msg_id}
    A->>S: session_service.get
    S->>D: SELECT session
    alt 会话不存在/已关闭
        A-->>C: 404 / 409
    end
    A->>S: find_by_client_id
    S->>D: SELECT message WHERE client_msg_id=...
    alt 幂等命中
        A-->>C: 202 原 reply（不重复生成）
    end
    A->>S: turns.try_acquire(session_id)
    alt 同会话已有轮次在跑
        A-->>C: 409 SESSION_BUSY
    end
    A->>S: receive_user_message
    S->>D: UPDATE session SET last_seq+1 RETURNING
    S->>D: INSERT message(user) + INSERT message(assistant, status=processing)
    A->>S: start_reply(message_id, seq)
    A->>S: emit ack
    S->>D: INSERT message_event(ack)
    S->>B: publish(ack)
    A-->>C: 202 {message_id, seq, stream_url}

    par 后台执行
        A->>S: create_task(run_turn)
    and 客户端订阅
        C->>A: GET /stream?last_event_id=N
        A->>D: SELECT message_event WHERE id > N LIMIT 500（回放）
        A->>B: subscribe(session_id)（先订阅后回放，防丢事件）
        B-->>C: 历史事件
    end

    S->>S: message_service.history（最近 N 条，倒序翻正）
    S->>G: graph.ainvoke(TurnState)

    Note over G: intake → guard_in → route
    G->>L: route 未命中关键词时调 cheap 模型（JSON）
    S->>D: INSERT message_event(route)

    opt route = order（P5）
        Note over G: act → runtime._run_tool("order_lookup")<br/>权限 read + requires_verification
        G->>D: identity_service.ensure_verified（读 verified_order_no / verified_until）
        alt 无有效核验或已过期
            G-->>G: tool.ok=false（VERIFY_REQUIRED / VERIFY_LOCKED）→ compose 走核验话术
        else 核验有效
            G->>O: get_order(order_no)（订单号只来自核验结果，不由模型提供）
            O-->>G: 状态 / 金额 / 承运商 / 运单号 / 脱敏地址
            G->>D: 滑动续期 verified_until（上限 2h）
        end
    end

    Note over G: retrieve：RAG 开启时检索
    G->>E: embed(query)
    E-->>G: vector(1024)
    G->>D: SELECT chunk ORDER BY embedding <=> $1<br/>（阈值 + 相对下限 0.8，CTE 外层过滤）
    G-->>S: citations（k1..kN，可为空；异常→retrieve_failed 不抛）
    S->>D: INSERT message_event(citation)
    S->>B: publish(citation)

    opt route = complaint（P6：turn_service 层转人工，不进图）
        S->>S: handoff_service.enqueue（priority=1；队列满 → RATE_LIMITED 只改文案）
        S->>D: INSERT handoff(status=queued) + audit_log(handoff.enqueue)
        S->>D: INSERT message_event(handoff)
        S->>B: publish(handoff)
        B-->>C: event: handoff（气泡标「已转人工 · 排队 N 位」）
        Note over C: handoffActive=true，done 之后不关流（坐席回复还要用）
    end

    opt 坐席处理（P6，坐席工具，X-API-Key）
        C->>A: GET /v1/handoffs?status=queued
        A->>S: handoffs.list_by_status（priority, created_at 排序）
        C->>A: POST /v1/handoffs/{id}/accept {assignee}
        A->>S: handoff_service.accept（仅 queued 可接；被抢 → 409）
        C->>A: POST /v1/handoffs/{id}/messages {assignee, content}
        A->>S: post_seat_message（assistant 落库 + audit + 事件）
        B-->>C: event: handoff_message（浅绿气泡，实时到达）
    end

    opt 超时无人接（worker 每 5s 扫一轮）
        S->>D: SELECT handoff WHERE status='queued' AND created_at < now()-GFC_HANDOFF_TIMEOUT_S
        S->>D: INSERT ticket(ticket_no=T+日期+4位, handoff_id UNIQUE)
        S->>D: UPDATE handoff SET status='timeout'（先建单后改状态）
    end

    Note over G: compose：拼资料块，非流式取全文<br/>（route=order 时改为拼【订单事实】，投诉仍走兜底）
    G->>L: complete(system + [k1] 资料 + 历史 + 本轮)
    L-->>G: 全文回答
    Note over G: guard_out：红线 → 引用校验 → PII → 空内容<br/>（有资料无 [k1] 且含数字 → 兜底话术）
    G-->>S: draft / guard_flags / blocked

    loop 4 字 / 20ms 切片
        S->>D: INSERT message_event(delta)
        S->>B: publish(delta)
        B-->>C: event: delta
    end
    S->>D: INSERT message_event(done) + UPDATE message(status=done, latency_ms)
    S->>B: publish(done)
    B-->>C: event: done（释放气泡、显示耗时/引用）
    S->>S: turns.release(session_id)
```

P6 已落地的三条顺序不变量（改代码时别破坏）：

1. **先建工单、再改超时状态**：`ticket.handoff_id` 唯一约束让重复扫描只成功一次；反过来会出现「handoff 已 timeout 但没工单」的窗口，进程此刻崩掉这单就永久丢失。
2. **坐席消息不经过图**：`post_seat_message` 直接以 assistant 落库并发 `handoff_message`，不跑 guard_out（坐席是可信来源），但照样进 `message` 表做历史。
3. **转人工期间 SSE 保活**：`handoffActive` 时 `finishTurn()` 不关流，否则「done 就断连」会让坐席几分钟后的回复永远收不到；断线重连仍带 `last_event_id` 去重。

P5 已落地的两条顺序不变量（改代码时别破坏）：

1. **核验锁定判定在 HMAC 比对之前**：第 4 次请求即锁定，正确尾号也一样拒，避免通过响应差异反推尾号。
2. **订单号只来自 `ensure_verified` 的返回值**，绝不从用户输入或模型输出取；用户说「查 SO2026…002」也不能绕过核验。