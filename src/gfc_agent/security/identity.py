"""身份相关的密码学原语：订单手机尾号哈希、常量时间比较。

为什么不用明文/普通哈希：
- 手机后四位只有 1 万种组合，普通 sha256 可被彩虹表枚举；
- 加服务端密钥做 HMAC 后，拿到数据库也没法离线爆破；
- 比较必须用 hmac.compare_digest，避免逐字节短路泄露前缀。
"""

from __future__ import annotations

import hashlib
import hmac


def phone_hash(order_no: str, phone_tail: str, *, secret: str) -> str:
    """HMAC-SHA256(secret, "订单号:手机后四位") 的十六进制串。"""
    message = f"{order_no}:{phone_tail}".encode()
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


def hashes_equal(left: str, right: str) -> bool:
    """常量时间比较；长度不同也走同一条路径。"""
    return hmac.compare_digest(left, right)
