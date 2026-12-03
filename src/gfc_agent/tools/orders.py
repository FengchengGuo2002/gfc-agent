"""order_lookup：按订单号查状态。参数只有订单号，订单号来自核验结果，不由模型提供。"""

from __future__ import annotations

import time
from datetime import datetime

from gfc_agent.services.order_provider import status_text
from gfc_agent.tools.base import ToolContext, ToolResult, ToolSpec

ORDER_LOOKUP = ToolSpec(
    name="order_lookup",
    description="按订单号查询订单状态、金额与物流信息。",
    permission="read",
    requires_verification=True,
)


def _fmt_time(value: datetime | None) -> str:
    return "-" if value is None else value.strftime("%Y-%m-%d %H:%M")


async def run_order_lookup(ctx: ToolContext, args: dict[str, object]) -> ToolResult:
    started = time.monotonic()
    order_no = str(args.get("order_no") or "")
    order = await ctx.provider.get_order(order_no)
    elapsed = int((time.monotonic() - started) * 1000)

    if order is None:
        return ToolResult(
            ok=False, content="未找到该订单", error_code="TOOL_ERROR", latency_ms=elapsed
        )

    lines = [
        f"订单号：{order.order_no}",
        f"状态：{status_text(order.status)}",
        f"金额：{order.amount_yuan} 元",
        f"下单时间：{_fmt_time(order.created_at)}",
    ]
    if order.carrier:
        lines.append(f"承运商：{order.carrier}")
    if order.tracking_no:
        lines.append(f"运单号：{order.tracking_no}")
    if order.delivered_at:
        lines.append(f"签收时间：{_fmt_time(order.delivered_at)}")
    if order.address_masked:
        lines.append(f"收货地址：{order.address_masked}")
    return ToolResult(ok=True, content="\n".join(lines), latency_ms=elapsed)
