# GFC Agent HTTP API

> 契约以 `src/gfc_agent/api/schemas.py` 为准；本文是该文件的说明版。时间一律 UTC（`timestamptz` 序列化为 ISO 8601）。

## 通用约定

| 项 | 约定 |
|---|---|
| 前缀 | 业务接口统一 `/v1/...` |
| 鉴权 | 用户侧（创建会话、发消息、核验、转人工）不鉴权；坐席侧 `/v1/handoffs*` 需要 `X-API-Key`，值为 `GFC_API_KEY`（未配置时非 prod 放行） |
| 错误体 | `{"error": {"code": "...", "message": "...", "retryable": bool, "details": {...} \| null, "trace_id": "..."}}` |
| 错误码 | 21 个，见文末 |
| 幂等 | `POST .../messages` 传 `client_msg_id`（UUID）后重复提交返回同一条回复 |

## 会话

### POST /v1/sessions

建会话，同时写入一条助手问候语（`last_seq=1`）。

请求：

```json
{ "channel": "web", "user_ref": null }
```

响应 `201`：

```json
{
  "id": "5f0c...",
  "status": "open",
  "last_seq": 1,
  "created_at": "2026-12-03T07:20:00Z",
  "closed_at": null,
  "verified_order_no": null,
  "verified_until": null
}
```

### GET /v1/sessions/{session_id}

返回同上结构。不存在 → `404 SESSION_NOT_FOUND`。

### POST /v1/sessions/{session_id}/close

关会话。已关闭 → `409 SESSION_CLOSED`。

## 消息

### POST /v1/sessions/{session_id}/messages

提交用户消息，立即返回 `202`，回答通过 SSE 推送。**先判幂等（`client_msg_id`）→ 再抢同会话锁 → 最后写库**。

请求：

```json
{ "content": "多久发货？", "client_msg_id": "6d0b1c1e-..." }
```

响应 `202`：

```json
{
  "message_id": "0b1a...",
  "seq": 2,
  "status": "processing",
  "stream_url": "/v1/sessions/5f0c.../stream?last_event_id=41"
}
```

| 情况 | 结果 |
|---|---|
| 同 `client_msg_id` 重复提交 | 仍 `202`，返回第一次的 `message_id`/`seq`/`stream_url` |
| 同会话有回答未结束 | `409 SESSION_BUSY`（同 `client_msg_id` 除外，会走幂等） |
| 会话已关闭 | `409 SESSION_CLOSED` |
| 内容空或 > 4000 字符 | `422`（Pydantic）/ `413 MESSAGE_TOO_LONG` |

### GET /v1/sessions/{session_id}/messages?limit=50&before_seq=

倒序分页，`next_before_seq` 为下一页游标：

```json
{
  "items": [
    { "id": "...", "seq": 3, "role": "assistant", "content": "…", "status": "done", "created_at": "..." }
  ],
  "next_before_seq": 2
}
```

## 流式（SSE）

### GET /v1/sessions/{session_id}/stream?last_event_id=N

- 游标也可用 `Last-Event-ID` 头；两者都没有按 0 处理（全量重放）。
- **先订阅再回放**：先挂上总线，再按 id 顺序回放 `message_event`，回放期间的实时事件不会丢。
- 每条事件的 `id` 是全局单调的 `message_event.id`，客户端按「`id <= 已处理游标` 丢弃」去重。
- 心跳：每 `GFC_SSE_PING_S`（默认 15s）一行 `: ping` 注释。
- 单连接最长 `GFC_SSE_MAX_CONN_S`（默认 3600s），到点服务端主动断开，客户端应带游标重连。

事件格式：

```
id: 42
event: delta
data: {"text":"一般"}

```

| event | data | 何时 |
|---|---|---|
| `ack` | `{"message_id": "...", "seq": 2}` | 消息落库、开始生成前 |
| `route` | `{"route": "consult"}` | 路由完成（consult / order / complaint / other） |
| `citation` | `{"citations": [{"kid":"k1","chunk_id":7,"title":"常见问题","heading":"发货时间","score":0.71,"text":"…"}]}` | 仅 consult 且召回到资料时 |
| `handoff` | `{"handoff_id":"...","status":"queued","priority":1,"queue_size":1}` | 投诉类转人工落库后 |
| `delta` | `{"text":"一般"}` | 回答切片（默认 4 字符/片，按 `GFC_SSE_DELTA_BATCH_MS` 合并） |
| `done` | `{"message_id":"...","latency_ms":1240,"route":"consult","blocked":false,"guard_flags":[],"handoff":null}` | 本轮结束 |
| `handoff_message` | `{"assignee":"seat-1","text":"我是人工客服"}` | 转人工后坐席发言（**不受 `ack` 门闩限制**） |
| `error` | `{"code":"LLM_TIMEOUT","message":"..."}` | 本轮失败；随后不再有 `done` |

`error` 事件里的 `code` 与 HTTP 错误码同表；`STREAM_SLOW`（消费太慢、队列溢出）与 `STREAM_EXPIRED`（游标早于保留窗口）只以事件形式出现。

## 身份核验

### POST /v1/sessions/{session_id}/verify

请求：

```json
{ "order_no": "SO20261201001", "phone_tail": "8866" }
```

响应 `200`：

```json
{
  "verified": true,
  "order_no": "SO20261201001",
  "expires_at": "2026-12-03T08:00:00Z",
  "order": {
    "order_no": "SO20261201001",
    "status": "shipped",
    "status_text": "已发货",
    "amount_yuan": "199.00",
    "carrier": "顺丰",
    "tracking_no": "SF1234567890",
    "address_masked": "北京市朝阳区****"
  }
}
```

| 情况 | 结果 |
|---|---|
| 订单不存在 / 尾号错 | `401 VERIFY_FAILED`，`details.remaining_attempts` 递减 |
| 失败 `GFC_VERIFY_MAX_ATTEMPTS` 次后 | `429 VERIFY_LOCKED`（锁定 `GFC_VERIFY_LOCK_S` 秒，**比对前就拒绝**，不泄露尾号对错） |
| 会话已关闭 | `409 SESSION_CLOSED` |

核验有效期 `GFC_VERIFY_TTL_MIN`（默认 30 分钟），每次通过校验的操作会滑动续期。

## 转人工

### POST /v1/sessions/{session_id}/handoff

用户主动转人工。请求 `{"reason": "转人工"}`，响应 `201`：

```json
{
  "id": "...", "session_id": "...", "reason": "转人工", "priority": 3,
  "status": "queued", "summary": null, "assignee": null,
  "created_at": "...", "accepted_at": null, "resolved_at": null
}
```

同一会话已有活动单（`queued`/`accepted`）时复用该单（部分唯一索引保证）。队列满（`GFC_HANDOFF_MAX_QUEUE`）→ `429 RATE_LIMITED`。

### GET /v1/handoffs?status=queued&limit=50  🔑

`status` ∈ `queued|accepted|resolved|timeout`，按 `priority, created_at` 排序。响应 `{"items": [HandoffOut...]}`。

### GET /v1/handoffs/{handoff_id}  🔑

### POST /v1/handoffs/{handoff_id}/accept  🔑

请求 `{"assignee": "seat-1"}`。非 `queued` 或已被抢 → `409 HANDOFF_ALREADY_TAKEN`。

### POST /v1/handoffs/{handoff_id}/messages  🔑

请求 `{"assignee": "seat-1", "content": "…"}`，响应 `201 {"message_id","seq","content","created_at"}`。落库为 `assistant` 消息并广播 `handoff_message` 事件。接单者必须与 `assignee` 一致，否则 `409`。

### POST /v1/handoffs/{handoff_id}/resolve  🔑

请求 `{"assignee": "seat-1", "summary": "已解决"}`，状态转 `resolved` 并写审计。

超时未接单由后台 worker 处理：建 `ticket`（`ticket_no = T{YYYYMMDD}{4位}`），`handoff.status → timeout`，**先建单后改状态**，`ticket.handoff_id` 唯一保证重复扫描幂等。

## 运维接口

| 接口 | 返回 |
|---|---|
| `GET /healthz` | `{"status":"ok"}`，不查依赖 |
| `GET /readyz` | `{"status":"ok","checks":{"db":true,"vector":"0.6.2"}}`；未就绪 `503` |
| `GET /metrics` | Prometheus 文本：`sse_reconnect_total`、`handoff_timeout_total`、`verify_lock_total`、`kb_ingest_docs_total` |

## 错误码

| code | HTTP | retryable | 说明 |
|---|---|---|---|
| `SESSION_NOT_FOUND` | 404 | 否 | 会话不存在 |
| `SESSION_CLOSED` | 409 | 否 | 会话已关闭 |
| `SESSION_BUSY` | 409 | 是 | 同会话上一轮未结束 |
| `RATE_LIMITED` | 429 | 是 | 队列满 / 限流 |
| `DUPLICATE_MESSAGE` | 200 | 否 | 幂等命中（返回原结果，不视为错误） |
| `VERIFY_REQUIRED` | 403 | 否 | 未核验或已过期 |
| `VERIFY_FAILED` | 401 | 是 | 订单号或尾号错 |
| `VERIFY_LOCKED` | 429 | 否 | 失败次数过多，锁定中 |
| `LLM_TIMEOUT` | 504 | 是 | 模型超时 |
| `LLM_BUDGET_EXCEEDED` | 400 | 否 | 单轮 token 预算耗尽 |
| `TOOL_ERROR` | 502 | 是 | 工具执行失败 |
| `CONTEXT_OVERFLOW` | 400 | 否 | 上下文超限 |
| `GUARDRAIL_BLOCKED` | 400 | 否 | 审核拦截 |
| `STREAM_EXPIRED` | 409 | 否 | 游标早于保留窗口（仅 SSE `error` 事件） |
| `STREAM_SLOW` | — | 是 | 客户端消费过慢（仅 SSE `error` 事件） |
| `HANDOFF_ALREADY_TAKEN` | 409 | 否 | 工单已被接走 |
| `MESSAGE_TOO_LONG` | 413 | 否 | 超 4000 字符 |
| `UNAUTHORIZED` | 401 | 否 | 坐席接口缺 / 错 `X-API-Key` |
| `INTERNAL` | 500 | 是 | 未预期错误 |

## 端到端示例

```powershell
$s = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8011/v1/sessions -ContentType 'application/json' -Body '{"channel":"web"}'
$body = [Text.Encoding]::UTF8.GetBytes('{"content":"多久发货","client_msg_id":"6d0b1c1e-1111-2222-3333-444455556666"}')
$m = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8011/v1/sessions/$($s.id)/messages" -ContentType 'application/json; charset=utf-8' -Body $body
curl.exe -N "http://127.0.0.1:8011$($m.stream_url)"
```

> PowerShell 里 `-Body '{"content":"中文"}'` 会被编码成 `?`（ENV-007），必须用 `[Text.Encoding]::UTF8.GetBytes(...)`。
