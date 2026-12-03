"""写入演示订单（mock_order）。

幂等：按 order_no upsert，重复执行不产生重复行。
用法：uv run python scripts/seed_orders.py
"""

from __future__ import annotations

import asyncio

from gfc_agent.config import get_settings
from gfc_agent.security.identity import phone_hash
from gfc_agent.storage.db import Database

# 订单号, 手机后四位, 状态, 金额(分), 承运商, 运单号, 脱敏地址, 下单于 N 小时前
ORDERS: list[tuple[str, str, str, int, str | None, str | None, str, int]] = [
    (
        "SO20261201001",
        "8866",
        "shipped",
        19900,
        "顺丰",
        "SF1234567890",
        "上海市浦东新区****路 88 号",
        50,
    ),
    (
        "SO20261201002",
        "1357",
        "paid",
        8900,
        None,
        None,
        "北京市朝阳区****街 12 号",
        5,
    ),
    (
        "SO20261201003",
        "2468",
        "delivered",
        35900,
        "京东物流",
        "JD9876543210",
        "广州市天河区****道 6 号",
        240,
    ),
]


async def main() -> None:
    settings = get_settings()
    database = Database(settings)
    await database.connect()
    try:
        async with database.pool.acquire() as conn:
            for no, tail, status, cents, carrier, tracking, address, hours in ORDERS:
                await conn.execute(
                    """
                    INSERT INTO mock_order (
                        order_no, phone_hash, status, amount_cents,
                        address_masked, carrier, tracking_no,
                        created_at, shipped_at, delivered_at
                    )
                    VALUES (
                        $1::text, $2::text, $3::text, $4::int,
                        $5::text, $6::text, $7::text,
                        now() - make_interval(hours => $8::int),
                        CASE WHEN $3::text IN ('shipped', 'delivered')
                             THEN now() - make_interval(hours => ($8::int - 24)) END,
                        CASE WHEN $3::text = 'delivered'
                             THEN now() - make_interval(hours => ($8::int - 48)) END
                    )
                    ON CONFLICT (order_no) DO UPDATE
                       SET phone_hash     = EXCLUDED.phone_hash,
                           status         = EXCLUDED.status,
                           amount_cents   = EXCLUDED.amount_cents,
                           address_masked = EXCLUDED.address_masked,
                           carrier        = EXCLUDED.carrier,
                           tracking_no    = EXCLUDED.tracking_no,
                           shipped_at     = EXCLUDED.shipped_at,
                           delivered_at   = EXCLUDED.delivered_at,
                           updated_at     = now()
                    """,
                    no,
                    phone_hash(no, tail, secret=settings.verify_hmac_secret),
                    status,
                    cents,
                    address,
                    carrier,
                    tracking,
                    hours,
                )
                print(f"ok  {no}  {status}  phone_tail={tail}")
    finally:
        await database.close()
    print(f"seeded {len(ORDERS)} orders")


if __name__ == "__main__":
    asyncio.run(main())
