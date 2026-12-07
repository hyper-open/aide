"""业务后台（billing）适配层。

职责：把业务后台的「用户侧」接口包装成客服工具可用的能力。
- 订单：查用户充值/购买记录（计费订单，非电商物流）
- 余额：账户余额 + 配额
- 流水：充值/消耗/退款等交易流水
- 套餐：可购买的套餐列表
- 充值：创建充值订单（写操作，应在用户二次确认后调用）

鉴权模式（推荐 token 透传）：
    客服会话携带「当前用户的 JWT」，适配层用它调用业务后台的用户接口
    （/api/billing/* 均为"查自己"，天然按用户隔离，无需额外身份映射）。

所有方法在成功时返回 {"found": True, ...}，失败/无凭证返回 {"found": False, "error": ...}
以便工具层/编排层统一兜底。

接入自己的业务系统时，只需替换本文件里的端点与字段映射，工具层无需改动。
"""
from __future__ import annotations

import os

import httpx


class BillingError(Exception):
    pass


class BillingClient:
    def __init__(self, base_url: str | None = None):
        self.base_url = (base_url or os.getenv("BILLING_BASE_URL", "http://127.0.0.1:8001")).rstrip("/")
        self.timeout = float(os.getenv("BILLING_TIMEOUT", "15"))
        self._client = httpx.AsyncClient(base_url=self.base_url, timeout=self.timeout)

    async def aclose(self) -> None:
        await self._client.aclose()

    # ---------- 内部：带 token 的 GET ----------
    async def _get(self, path: str, token: str | None, params: dict | None = None) -> object:
        if not token:
            return {"_error": "no_token"}
        try:
            r = await self._client.get(
                path, params=params,
                headers={"Authorization": f"Bearer {token}"},
            )
            if r.status_code == 401:
                return {"_error": "unauthorized"}
            r.raise_for_status()
            return r.json()
        except httpx.HTTPError as e:  # noqa: BLE001
            return {"_error": f"http_error: {e}"}

    @staticmethod
    def _fail(data: object, what: str) -> dict:
        if isinstance(data, dict) and "_error" in data:
            err = data["_error"]
            if err == "no_token":
                return {"found": False, "error": "no_token",
                        "message": "需要先登录账号才能查询，请在客户端内打开客服。"}
            if err == "unauthorized":
                return {"found": False, "error": "unauthorized",
                        "message": "登录状态已失效，请重新登录后再试。"}
            return {"found": False, "error": err, "message": f"查询{what}失败，请稍后再试。"}
        return {}

    # ---------- 订单 ----------
    async def list_orders(self, token: str | None, limit: int = 10) -> dict:
        """用户充值/购买订单（计费订单），按时间倒序。"""
        data = await self._get("/api/billing/orders", token, {"limit": limit})
        fail = self._fail(data, "订单")
        if fail:
            return fail
        orders = data if isinstance(data, list) else []
        return {"found": True, "count": len(orders), "orders": orders}

    # ---------- 余额/配额 ----------
    async def get_account(self, token: str | None) -> dict:
        data = await self._get("/api/billing/account/me", token)
        fail = self._fail(data, "账户")
        if fail:
            return fail
        d = data or {}
        return {
            "found": True,
            "balance": d.get("balance", 0),
            "quota_total": d.get("quota_total", 0),
            "quota_used": d.get("quota_used", 0),
            "quota_remain": d.get("quota_remain", 0),
            "phone": d.get("phone", ""),
            "nickname": d.get("nickname", ""),
        }

    # ---------- 流水 ----------
    async def list_transactions(self, token: str | None, limit: int = 10) -> dict:
        data = await self._get("/api/billing/transactions", token, {"limit": limit})
        fail = self._fail(data, "流水")
        if fail:
            return fail
        items = data if isinstance(data, list) else []
        return {"found": True, "count": len(items), "transactions": items}

    # ---------- 工具调用记录 ----------
    async def list_invocations(self, token: str | None, size: int = 5) -> dict:
        """用户的 AI 工具调用记录。"""
        data = await self._get("/api/agent/records", token, {"size": size})
        fail = self._fail(data, "调用记录")
        if fail:
            return fail
        d = data or {}
        return {"found": True, "total": d.get("total", 0), "items": d.get("items", [])}

    # ---------- 可用套餐（公开，无需 token）----------
    async def list_packages(self) -> dict:
        try:
            r = await self._client.get("/api/billing/packages")
            r.raise_for_status()
            return {"found": True, "packages": r.json()}
        except httpx.HTTPError as e:  # noqa: BLE001
            return {"found": False, "error": str(e), "message": "套餐信息暂时不可用。"}

    # ---------- 充值下单（写操作，需 token）----------
    async def create_recharge(self, token: str | None, package_id: int,
                              platform: str = "android", channel: str = "wechat") -> dict:
        """创建充值订单，返回 {order_id, amount, prepay_params}。

        注意：这是写操作（生成待支付订单，尚未扣款），应在用户二次确认后调用。
        """
        if not token:
            return {"found": False, "error": "no_token",
                    "message": "充值需要先登录账号，请在客户端内使用客服。"}
        try:
            r = await self._client.post(
                "/api/billing/recharge/create",
                json={"package_id": package_id, "platform": platform, "channel": channel},
                headers={"Authorization": f"Bearer {token}"},
            )
            if r.status_code == 401:
                return {"found": False, "error": "unauthorized",
                        "message": "登录状态已失效，请重新登录后再试。"}
            if r.status_code == 400:
                detail = ""
                try:
                    detail = r.json().get("detail", "")
                except Exception:  # noqa: BLE001
                    pass
                return {"found": False, "error": "rejected", "message": f"下单失败：{detail}"}
            r.raise_for_status()
            return {"found": True, **(r.json() or {})}
        except httpx.HTTPError as e:  # noqa: BLE001
            return {"found": False, "error": f"http_error: {e}", "message": "充值时出了点问题，请稍后再试。"}


billing_client = BillingClient()
