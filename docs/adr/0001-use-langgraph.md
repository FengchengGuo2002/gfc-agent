# ADR-0001 · 用 LangGraph 编排对话回合

- 状态：已采纳（2026-11-28）
- 决策者：项目作者
- 相关：设计文档 §4（选型）、§7.1（七节点图）、`src/gfc_agent/agent/graph.py`

## 背景

一个对话回合要经过：输入清洗 → 安全守卫 → 意图路由 → 检索 → 工具调用 → 生成 → 输出审核。这不是一条直线，而是带条件分支与兜底边的流程：

- `guard_in` 拦下时直接结束，不进路由；
- `route=consult` 才检索，`route=order` 走工具；
- `compose` 之后必须过 `guard_out` 才能下发，过审失败要转兜底。

需要选一种「编排结构」来表达它，并且要满足：单测能不起服务、不连网就跑；节点可以被单独替换；流程变更时改动集中在一处。

## 备选方案

| 方案 | 优点 | 为什么没选 |
|---|---|---|
| 手写 `if/else` 串函数 | 零依赖、最直白 | 七节点 + 三条条件边后，主流程会变成 200 行的过程式代码；每个节点都直接拿 db/bus，单测必须起整套依赖 |
| LangChain AgentExecutor | 生态成熟、工具协议现成 | 全家桶依赖重；ReAct 循环把「控制流」交给模型，本项目要的是**确定性流程**（退款式完全不进生成、核验必须在代码里） |
| 纯状态机库（如 transitions） | 状态转换显式 | 没有现成的「图 + 条件边 + 每节点只返回状态增量」抽象，要自己写调度与并发 |
| **LangGraph**（选中） | 图即代码、条件边、节点纯函数、可单测、可 `ainvoke` 一次跑完 | 引入了 `langgraph` 依赖；版本升级有破坏风险（已遇 BUG-008） |

## 决策

用 LangGraph 的 `StateGraph` 编排，但**限制它的影响半径**：

1. `langgraph` 只允许出现在 `agent/` 目录（README「不妥协规则」第 1 条，CI 的 grep 规则兜底）；
2. 节点签名固定为 `async def node(state: TurnState, deps: NodeDeps) -> dict[str, object]`——**只返回状态增量**，不直接读写数据库、不直接发事件；
3. 所有副作用（写消息、发 SSE、转人工、审计）留在 `services/`，由 `turn_service` 在 `runtime.run()` 之外执行；
4. 运行时不使用 checkpoint：多轮上下文直接读 `message` 表（`message` 是唯一事实源），`thread_id` 只用于日志关联。

## 后果

**得到**

- `tests/unit/test_graph.py` 不需要数据库、不需要模型，注入 `FakeRuntime`/假 `complete` 即可测七种路径；
- 加一个节点（例如 P6 的转人工、P7 的引用校验）只改 `graph.py` 一处边定义；
- 「先审后发」这种硬要求可以用「compose 与 guard_out 的固定顺序」表达，而不是靠 prompt 约束。

**付出**

- `add_node` 的类型签名不接受变量化的 `Callable`（见 bug.md BUG-008），包装器必须写成可调用对象；
- LangGraph 的小版本升级可能改变类型标注，升级时要单独跑一遍 `mypy`；
- 对不熟悉图抽象的读者，读代码要先看 `graph.py` 的边定义再看节点。

**被否决的做法**（留档，避免以后重新讨论）

- 不用 `create_react_agent`：控制流必须确定，不能让模型决定「要不要核验」；
- 不用 AgentExecutor 的 memory：会话状态在 Postgres，进程重启不能丢；
- 不引入 `langgraph-checkpoint-postgres` 作为运行时依赖（已安装但未启用）：checkpoint 与 `message` 表会形成双事实源。
