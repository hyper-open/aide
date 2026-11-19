"""Mock 业务后端：模拟订单/物流/退款/工单系统。

真实场景下这些函数会改成调用企业已有的业务 API（订单系统、WMS、退款系统、工单系统）。
这里用内存数据模拟，保证工具调用链路可端到端跑通与演示。
"""
from __future__ import annotations

from datetime import datetime, timedelta

# ---------- 模拟数据 ----------
_ORDERS: dict[str, dict] = {
    "12345": {
        "order_id": "12345",
        "user_id": "u_1001",
        "product": "智客 CloudFAQ 专业版（年付）",
        "status": "已发货",
        "amount": 7200.00,
        "created_at": "2026-11-10",
        "carrier": "顺丰",
        "tracking_no": "SF1234567890",
    },
    "67890": {
        "order_id": "67890",
        "user_id": "u_1001",
        "product": "蓝牙耳机 Pro",
        "status": "已签收",
        "amount": 899.00,
        "created_at": "2026-11-05",
        "carrier": "京东物流",
        "tracking_no": "JD9876543210",
    },
}

_LOGISTICS: dict[str, list[dict]] = {
    "12345": [
        {"time": "2026-11-16 09:20", "node": "【深圳】已揽收"},
        {"time": "2026-11-16 18:45", "node": "【深圳】发往【杭州】转运中心"},
        {"time": "2026-11-17 08:10", "node": "【杭州】到达转运中心"},
        {"time": "2026-11-18 14:30", "node": "【杭州】派送中，快递员 王师傅 138****0000"},
    ],
    "67890": [
        {"time": "2026-11-07 10:00", "node": "【北京】已签收（本人）"},
    ],
}

_REFUNDS: dict[str, dict] = {
    "12345": {"order_id": "12345", "status": "退款审核中",
              "applied_at": "2026-11-18", "eta": "3-5 个工作日"},
}

# 工单表（内存）
_TICKETS: list[dict] = []
_TICKET_SEQ = {"n": 1000}


# ---------- 工具实现 ----------
def get_order(order_id: str) -> dict:
    o = _ORDERS.get(str(order_id).strip())
    if not o:
        return {"found": False, "order_id": order_id,
                "message": f"未查询到订单 {order_id}，请确认订单号是否正确。"}
    return {"found": True, **o}


def get_logistics(order_id: str) -> dict:
    order_id = str(order_id).strip()
    if order_id not in _ORDERS:
        return {"found": False, "order_id": order_id,
                "message": f"未查询到订单 {order_id}。"}
    nodes = _LOGISTICS.get(order_id, [])
    return {
        "found": True,
        "order_id": order_id,
        "carrier": _ORDERS[order_id]["carrier"],
        "tracking_no": _ORDERS[order_id]["tracking_no"],
        "latest": nodes[-1]["node"] if nodes else "暂无物流信息",
        "nodes": nodes,
    }


def get_refund_status(order_id: str) -> dict:
    order_id = str(order_id).strip()
    r = _REFUNDS.get(order_id)
    if not r:
        # 有订单但没退款记录
        if order_id in _ORDERS:
            return {"found": False, "order_id": order_id,
                    "message": f"订单 {order_id} 暂无退款申请记录。"}
        return {"found": False, "order_id": order_id,
                "message": f"未查询到订单 {order_id}。"}
    return {"found": True, **r}


def create_ticket(issue: str, order_id: str | None = None,
                  contact: str | None = None, priority: str = "normal") -> dict:
    _TICKET_SEQ["n"] += 1
    tid = f"T{datetime.now():%Y%m%d}{_TICKET_SEQ['n']}"
    ticket = {
        "ticket_id": tid,
        "issue": issue,
        "order_id": order_id,
        "contact": contact,
        "priority": priority,
        "status": "已创建，待处理",
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "eta_reply": (datetime.now() + timedelta(hours=2)).strftime("%Y-%m-%d %H:%M"),
    }
    _TICKETS.append(ticket)
    return {"found": True, **ticket}


def list_tickets() -> dict:
    return {"found": True, "count": len(_TICKETS), "tickets": _TICKETS[-20:]}
