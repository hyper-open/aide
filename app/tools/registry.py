"""工具注册表：定义智能客服可调用的业务工具及其参数。

工具分两类数据源：
- mock_backend：本地内存模拟（物流/工单），用于无外部依赖的演示。
- billing_client：业务后台真实接口（充值订单/账户/流水/套餐/下单），
  通过会话透传的用户 token 鉴权（查"当前用户"）。

执行约定：
- run_tool(name, args, ctx) 支持同步与异步工具；ctx 传运行时上下文（如 token）。
- 需要 token 的工具在工具签名里声明 token 参数，由 run_tool 从 ctx 注入。
"""
from __future__ import annotations

import inspect
from dataclasses import dataclass, field
from typing import Any, Callable

from app.integrations import billing_client as billing
from app.tools import mock_backend as backend


@dataclass
class Tool:
    name: str
    description: str
    params: dict[str, str] = field(default_factory=dict)
    require: list[str] = field(default_factory=list)
    fn: Callable[..., dict] | None = None
    needs_token: bool = False       # 是否需要注入 ctx["token"]
    source: str = "mock"            # mock / billing

    def to_spec(self) -> dict:
        props = {k: {"type": "string", "description": v} for k, v in self.params.items()}
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": {"type": "object", "properties": props, "required": self.require},
            },
        }


# ---------------- 工具定义 ----------------
TOOLS: dict[str, Tool] = {
    # ---- 业务后台（billing，需 token）----
    "get_my_orders": Tool(
        name="get_my_orders",
        description="查询当前用户的充值/购买订单记录（购买积分包的订单）。用户问“我的订单/充值记录/买了什么/订单状态”时使用。",
        params={"limit": "返回条数，默认10"},
        require=[],
        fn=billing.billing_client.list_orders,
        needs_token=True,
        source="billing",
    ),
    "get_my_balance": Tool(
        name="get_my_balance",
        description="查询当前用户的账户余额与积分配额（剩余积分、已用积分、余额）。用户问“我还有多少积分/余额/额度”时使用。",
        params={},
        require=[],
        fn=billing.billing_client.get_account,
        needs_token=True,
        source="billing",
    ),
    "get_my_transactions": Tool(
        name="get_my_transactions",
        description="查询当前用户的积分流水（充值/消耗/退款/签到奖励等交易记录）。用户问“我的积分流水/消费记录/扣了多少积分”时使用。",
        params={"limit": "返回条数，默认10"},
        require=[],
        fn=billing.billing_client.list_transactions,
        needs_token=True,
        source="billing",
    ),
    "get_my_invocations": Tool(
        name="get_my_invocations",
        description="查询当前用户最近的 AI 工具调用记录。用户问“我最近用过哪些工具/调用记录”时使用。",
        params={"size": "返回条数，默认5"},
        require=[],
        fn=billing.billing_client.list_invocations,
        needs_token=True,
        source="billing",
    ),
    "list_packages": Tool(
        name="list_packages",
        description="查询可充值的积分套餐列表（套餐名、积分、价格）。用户问“有哪些套餐/怎么充值/套餐价格”时使用。",
        params={},
        require=[],
        fn=billing.billing_client.list_packages,
        source="billing",
    ),
    "recharge": Tool(
        name="recharge",
        description="为当前用户创建充值订单（购买积分套餐）。用户要充值/购买积分套餐时使用。参数 package_id 为套餐ID；若用户未指明套餐，应先查询套餐再确认。",
        params={"package_id": "套餐ID（数字）", "platform": "平台 android/ios，默认android"},
        require=["package_id"],
        fn=billing.billing_client.create_recharge,
        needs_token=True,
        source="billing",
    ),

    # ---- 演示：mock 电商类（保留，用于无外部业务后端时的演示）----
    "get_logistics": Tool(
        name="get_logistics",
        description="（演示）查询电商订单的物流/快递进度。",
        params={"order_id": "订单号"},
        require=["order_id"],
        fn=backend.get_logistics,
        source="mock",
    ),
    "create_ticket": Tool(
        name="create_ticket",
        description="创建售后工单/提交问题。用户要反馈问题、报修、要求跟进处理时使用。",
        params={"issue": "问题描述", "order_id": "关联订单号(可选)", "contact": "联系方式(可选)"},
        require=["issue"],
        fn=backend.create_ticket,
        source="mock",
    ),
}


def tool_specs() -> list[dict]:
    return [t.to_spec() for t in TOOLS.values()]


async def run_tool(name: str, args: dict[str, Any], ctx: dict | None = None) -> dict:
    """执行工具，做参数校验、token 注入、同步/异步兼容与异常兜底。"""
    tool = TOOLS.get(name)
    if not tool:
        return {"found": False, "error": f"未知工具: {name}"}

    missing = [p for p in tool.require if not str((args or {}).get(p, "")).strip()]
    if missing:
        return {"found": False, "error": "missing_params", "missing": missing}

    ctx = ctx or {}
    if tool.needs_token and not ctx.get("token"):
        return {"found": False, "error": "no_token",
                "message": "该功能需要登录账号，请在客户端内使用客服。"}

    sig = inspect.signature(tool.fn)
    kwargs = {k: v for k, v in (args or {}).items() if k in sig.parameters}
    if tool.needs_token and "token" in sig.parameters:
        kwargs["token"] = ctx.get("token")
    try:
        result = tool.fn(**kwargs)
        if inspect.isawaitable(result):
            result = await result
        return result
    except Exception as e:  # noqa: BLE001
        return {"found": False, "error": f"tool_error: {e}"}
