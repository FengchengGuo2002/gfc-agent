"""进程内事件总线。

原则：先落库、再广播。广播只是「加速器」，丢了也能从 message_event 重放，
因此发布者绝不阻塞、绝不因为某个慢客户端而失败。
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

from gfc_agent.storage.models import MessageEventRow

# None 是哨兵：队列满时塞进去，消费者据此推 STREAM_SLOW 后断开。
EventQueue = asyncio.Queue[MessageEventRow | None]


class EventBus:
    """单进程广播器；一个会话可同时有多个订阅者（多标签页、重连并存）。"""

    def __init__(self, *, queue_max: int) -> None:
        self._queue_max = queue_max
        self._subscribers: dict[UUID, set[EventQueue]] = {}

    @asynccontextmanager
    async def subscribe(self, session_id: UUID) -> AsyncIterator[EventQueue]:
        queue: EventQueue = asyncio.Queue(maxsize=self._queue_max)
        self._subscribers.setdefault(session_id, set()).add(queue)
        try:
            yield queue
        finally:
            subscribers = self._subscribers.get(session_id)
            if subscribers is not None:
                subscribers.discard(queue)
                if not subscribers:
                    self._subscribers.pop(session_id, None)

    def publish(self, event: MessageEventRow) -> None:
        subscribers = self._subscribers.get(event.session_id)
        if not subscribers:
            return
        for queue in list(subscribers):
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                # 慢客户端：丢弃积压、留一个哨兵。宁可断流让前端重连，
                # 也不能让发布者（正在写库的请求）被拖住。
                while not queue.empty():
                    queue.get_nowait()
                queue.put_nowait(None)
