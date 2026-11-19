"""意图识别与工具选择。

策略：规则快通道（明确关键词 + 正则抽订单号）优先，未命中再用 LLM function-calling。
返回 IntentResult：kind = kb / tool / human，tool 时带 tool_name + args。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.integrations.llm_client import LLMClient
from app.tools.registry import TOOLS, tool_specs

ORDER_ID_RE = re.compile(r"\b(\d{4,})\b")
# 明确转人工
_HUMAN = ("转人工", "人工客服", "找人工", "要人工", "真人", "投诉", "举报", "找你们领导")


@dataclass
class IntentResult:
    kind: str                      # kb / tool / human
    tool_name: str | None = None
    args: dict = field(default_factory=dict)
    reason: str = ""


def _extract_order_id(text: str) -> str | None:
    m = ORDER_ID_RE.search(text)
    return m.group(1) if m else None


def rule_intent(text: str) -> IntentResult | None:
    """规则快通道：高确定性场景直接命中，避免 LLM 波动与延迟。"""
    low = text.lower()
    if any(h in low for h in _HUMAN):
        return IntentResult(kind="human", reason="rule:human")

    # ---- wanbao 业务（无需订单号，查"当前用户"）----
    # 注意判断顺序：先具体（流水/订单/调用记录），再泛化（余额），避免误判。
    # 查可充值套餐（只读，无需 token）；"升级/记录"不归此，避免误判
    if "套餐" in low and "记录" not in low and "升级" not in low:
        return IntentResult("tool", "list_packages", {}, "rule:list_packages")
    # 积分流水/消费记录
    if any(k in low for k in ("流水", "消费记录", "扣了多少", "积分记录", "充值记录明细")):
        return IntentResult("tool", "get_my_transactions", {}, "rule:wanbao_tx")
    # 充值/购买订单
    if any(k in low for k in ("我的订单", "充值记录", "买了什么", "订单记录", "充值订单",
                              "订单状态", "查订单", "我的充值", "订单")):
        return IntentResult("tool", "get_my_orders", {}, "rule:wanbao_orders")
    # 工具调用记录
    if any(k in low for k in ("调用记录", "用过哪些工具", "工具记录", "使用记录")):
        return IntentResult("tool", "get_my_invocations", {}, "rule:wanbao_invocations")
    # 余额/积分/额度（收窄：需明确问"多少/余额/额度/剩"）
    if any(k in low for k in ("余额", "多少积分", "积分剩", "剩余积分", "额度", "还剩", "还有多少")):
        return IntentResult("tool", "get_my_balance", {}, "rule:wanbao_balance")

    oid = _extract_order_id(text)
    # 物流（演示 mock）
    if any(k in low for k in ("物流", "快递", "到哪", "到货", "配送", "什么时候到", "发货")):
        if oid:
            return IntentResult("tool", "get_logistics", {"order_id": oid}, "rule:logistics+id")
    return None
    if any(k in low for k in ("订单", "买了什么", "我的订单", "订单详情")) and oid:
        return IntentResult("tool", "get_my_orders", {}, "rule:order")
    return None


async def llm_intent(llm: LLMClient, text: str,
                     history: list[dict] | None = None) -> IntentResult:
    """LLM function-calling 判定。未命中工具则视为知识问答(kb)。"""
    system = (
        "你是客服意图识别器。根据用户消息，判断是否需要调用业务工具。"
        "业务查询/办理类请调用相应工具：查充值订单/购买记录用 get_my_orders；"
        "查余额/积分配额用 get_my_balance；查积分流水/消费记录用 get_my_transactions；"
        "查工具调用记录用 get_my_invocations；创建售后工单用 create_ticket；"
        "查电商物流（需订单号）用 get_logistics。"
        "若用户只是咨询产品/政策/制度等知识性问题，或要求转人工，则不要调用任何工具。"
    )
    msgs = [{"role": "system", "content": system}]
    for h in (history or [])[-4:]:
        role = "assistant" if h.get("sender") in ("bot", "agent") else "user"
        c = h.get("content", {})
        txt = c.get("text") if isinstance(c, dict) else str(c)
        if txt:
            msgs.append({"role": role, "content": txt})
    msgs.append({"role": "user", "content": text})

    try:
        message = await llm.chat_with_tools(msgs, tool_specs())
    except Exception as e:  # noqa: BLE001
        return IntentResult(kind="kb", reason=f"llm_error_fallback:{e}")

    calls = message.get("tool_calls") or []
    if calls:
        fn = calls[0].get("function", {})
        name = fn.get("name")
        import json
        try:
            args = json.loads(fn.get("arguments") or "{}")
        except json.JSONDecodeError:
            args = {}
        if name in TOOLS:
            return IntentResult("tool", name, args, "llm:tool_call")
    return IntentResult("kb", reason="llm:no_tool")


async def detect_intent(llm: LLMClient, text: str,
                        history: list[dict] | None = None) -> IntentResult:
    """先规则，命中即返回；否则走 LLM。"""
    r = rule_intent(text)
    if r is not None:
        return r
    return await llm_intent(llm, text, history)
