"""客服编排层：把 RAG 问答引擎 + 业务工具包装成客服语义。

处理流程：
1. 意图识别（规则 + LLM function-calling）：human / tool / kb
2. human  → 转人工
3. tool   → 执行工具（查订单/物流/退款/建工单），用结果生成对客回答
4. kb     → 调 RAG 知识库问答（带引用），拒答/低置信转人工
"""
from __future__ import annotations

from dataclasses import dataclass, field

from app.integrations.llm_client import LLMClient
from app.integrations.rag_client import RagClient, RagError
from app.intent import detect_intent
from app.session.store import session_store
from app.tools.registry import run_tool

# 转人工触发词
HUMAN_TRIGGERS = (
    "转人工", "人工客服", "找人工", "要人工", "真人", "投诉", "举报",
    "找你们领导", "太差了", "太烂了", "骗子", "退钱", "要退款", "申请退款", "我要退款",
)

# 知识分区关键词（dept: product / tech / company）
DEPT_HINTS = {
    "product": ("价格", "套餐", "报价", "试用", "退款政策", "功能", "计费", "优惠", "购买", "订阅"),
    "tech": ("部署", "接入", "api", "接口", "架构", "报错", "故障", "运维", "配置", "sla", "排障"),
    "company": ("年假", "考勤", "报销", "差旅", "薪酬", "绩效", "培训", "入职", "请假"),
}


@dataclass
class Outcome:
    answer: str
    citations: list[dict] = field(default_factory=list)
    need_human: bool = False
    reason: str = ""
    dept: str | None = None
    paradigm: str | None = None
    tool: str | None = None          # 命中的工具名
    tool_result: dict | None = None  # 工具原始结果（可观测）


def route_dept(text: str) -> str | None:
    low = text.lower()
    scores = {d: sum(1 for kw in kws if kw in low) for d, kws in DEPT_HINTS.items()}
    best = max(scores, key=scores.get)
    return best if scores[best] > 0 else None


def wants_human(text: str) -> bool:
    low = text.lower()
    return any(kw in low for kw in HUMAN_TRIGGERS)


def to_history(prev: list[dict]) -> list[dict]:
    role_map = {"user": "user", "bot": "assistant", "agent": "assistant"}
    out = []
    for m in prev:
        r = role_map.get(m.get("sender", "user"))
        c = (m.get("content") or {}).get("text") if isinstance(m.get("content"), dict) else m.get("content")
        if r and c:
            out.append({"role": r, "content": c})
    return out


# ---------- 工具结果 → 对客话术 ----------
def _fmt_tool_answer(tool_name: str, res: dict) -> str:
    if res.get("error") == "missing_params":
        miss = res.get("missing") or []
        if "order_id" in miss:
            return "请提供一下订单号，我好帮您查询～"
        return "还差一些信息，请补充：" + "、".join(miss)
    if res.get("error"):
        # 需要登录等可用于对客提示的消息优先
        if res.get("message"):
            return res["message"]
        return "查询时出了点小问题，请稍后再试，或回复「转人工」由人工协助。"

    # ---- wanbao 真实业务 ----
    if tool_name == "get_my_orders":
        if not res.get("found"):
            return res.get("message") or "未查询到订单记录。"
        orders = res.get("orders") or []
        if not orders:
            return "您目前还没有充值/购买订单记录哦。"
        lines = []
        for o in orders:
            lines.append(
                f"  · {o.get('created_at', '')[:10]} {o.get('package_name', '-')} "
                f"¥{o.get('amount', 0):.2f}（{o.get('status', '-')}）"
            )
        return f"您最近的 {len(orders)} 笔订单：\n" + "\n".join(lines)

    if tool_name == "get_my_balance":
        if not res.get("found"):
            return res.get("message") or "未查询到账户信息。"
        return (
            f"您的账户情况：\n"
            f"- 余额：¥{res.get('balance', 0):.2f}\n"
            f"- 积分配额：{res.get('quota_remain', 0)}（总 {res.get('quota_total', 0)}，已用 {res.get('quota_used', 0)}）"
        )

    if tool_name == "get_my_transactions":
        if not res.get("found"):
            return res.get("message") or "未查询到交易流水。"
        items = res.get("transactions") or []
        if not items:
            return "暂无积分流水记录。"
        lines = []
        for t in items:
            delta = t.get("quota_delta")
            delta_s = f"+{delta}" if isinstance(delta, int) and delta >= 0 else str(delta)
            lines.append(f"  · {str(t.get('created_at', ''))[:16]} {t.get('type', '-')} "
                         f"积分{delta_s} {t.get('remark', '')}")
        return f"最近 {len(items)} 条积分流水：\n" + "\n".join(lines)

    if tool_name == "get_my_invocations":
        if not res.get("found"):
            return res.get("message") or "未查询到调用记录。"
        items = res.get("items") or []
        if not items:
            return "暂无工具调用记录。"
        lines = [f"  · {str(i.get('created_at', ''))[:16]} {i.get('tool_id', '-')} [{i.get('status', '-')}]"
                 for i in items]
        return f"最近 {len(items)} 条工具调用记录（共 {res.get('total', len(items))} 条）：\n" + "\n".join(lines)

    if tool_name == "get_order":

        if not res.get("found"):
            return res.get("message") or "未查询到该订单。"
        return (
            f"订单 {res['order_id']} 查询结果：\n"
            f"- 商品：{res['product']}\n"
            f"- 状态：{res['status']}\n"
            f"- 金额：¥{res['amount']:.2f}\n"
            f"- 下单时间：{res['created_at']}"
        )
    if tool_name == "get_logistics":
        if not res.get("found"):
            return res.get("message") or "未查询到物流信息。"
        nodes = "\n".join(f"  · {n['time']} {n['node']}" for n in res.get("nodes", []))
        return (
            f"订单 {res['order_id']} 物流（{res['carrier']} {res['tracking_no']}）：\n"
            f"最新：{res['latest']}\n{nodes}"
        )
    if tool_name == "get_refund_status":
        if not res.get("found"):
            return res.get("message") or "未查询到退款记录。"
        return (
            f"订单 {res['order_id']} 退款状态：{res['status']}\n"
            f"- 申请时间：{res.get('applied_at', '-')}\n"
            f"- 预计到账：{res.get('eta', '-')}"
        )
    if tool_name == "create_ticket":
        if not res.get("found"):
            return res.get("message") or "工单创建失败。"
        return (
            f"已为您创建工单 ✅\n"
            f"- 工单号：{res['ticket_id']}\n"
            f"- 问题：{res['issue']}\n"
            f"- 状态：{res['status']}\n"
            f"- 预计回复：{res['eta_reply']}"
        )
    if tool_name == "list_tickets":
        n = res.get("count", 0)
        if n == 0:
            return "当前没有工单记录。"
        lines = "\n".join(f"  · {t['ticket_id']} [{t['status']}] {t['issue']}" for t in res["tickets"])
        return f"共 {n} 个工单：\n{lines}"
    if tool_name == "list_packages":
        return _fmt_packages(res)
    return "已为您处理。"


# ---------- 充值（写操作二次确认）----------
_CONFIRM_WORDS = ("确认", "确定", "是的", "好的", "好", "嗯", "可以", "就这个", "没错", "充值吧", "下单", "支付")
_CANCEL_WORDS = ("取消", "不要了", "算了", "不充了", "不了", "再想想", "别")

# 套餐关键词 -> 套餐ID（用于从自然语言识别套餐）
_PACKAGE_HINTS = {
    "100积分": 1, "100积分包": 1, "9.9": 1,
    "300积分": 2, "300积分包": 2, "24.9": 2,
    "1000积分": 3, "1000积分包": 3, "69": 3,
}


def _is_confirm(text: str) -> bool:
    t = text.strip().lower()
    return t in _CONFIRM_WORDS


def _is_cancel(text: str) -> bool:
    t = text.strip().lower()
    return any(w in t for w in _CANCEL_WORDS)


def _detect_package(text: str) -> int | None:
    t = text.replace(" ", "")
    for kw, pid in sorted(_PACKAGE_HINTS.items(), key=lambda x: -len(x[0])):
        if kw.replace(" ", "") in t:
            return pid
    return None


def _fmt_packages(res: dict) -> str:
    ps = res.get("packages") or []
    if not ps:
        return "套餐信息暂时不可用。"
    lines = [f"  · [{p['id']}] {p['name']} {p['quota']}积分 ¥{p['price']}" for p in ps]
    return "可选套餐：\n" + "\n".join(lines) + "\n回复「充值 套餐名」即可，例如「充值1000积分」"


async def _handle_recharge(text: str, *, token: str | None,
                           session_key: str | None) -> Outcome | None:
    """充值二次确认流程。返回 Outcome 表示已处理；None 表示与本流程无关。

    流程：
    - 有 pending（之前已发起充值待确认）：
        · 用户确认 -> 执行 recharge
        · 用户取消 -> 撤销
        · 否则 -> 提示"请确认或取消"
    - 无 pending 且识别到充值意图：
        · 若能确定套餐 -> 存 pending，返回确认提示（先展示套餐名/价格）
        · 若不能确定套餐 -> 列出套餐供选择
    """
    low = text.lower()
    pending = session_store.get_pending(session_key) if session_key else None

    # --- 有未决充值，处理确认/取消 ---
    if pending and pending.get("action") == "recharge":
        if _is_cancel(text):
            if session_key:
                session_store.clear_pending(session_key)
            return Outcome(answer="好的，已取消本次充值。", reason="recharge_cancelled")
        if _is_confirm(text):
            res = await run_tool("recharge", {"package_id": pending["package_id"]},
                                 {"token": token})
            if session_key:
                session_store.clear_pending(session_key)
            if not res.get("found"):
                return Outcome(answer=res.get("message") or "充值下单失败，请稍后再试。",
                               tool="recharge", tool_result=res, reason="recharge_failed")
            return Outcome(
                answer=(f"已为您创建充值订单 ✅\n"
                        f"- 订单号：{res.get('order_id')}\n"
                        f"- 金额：¥{float(res.get('amount', 0)):.2f}\n"
                        f"请在支付页面完成付款，付款后积分自动到账。"),
                tool="recharge", tool_result=res, reason="recharge_created")
        # 既非确认也非取消
        return Outcome(answer=f"请回复「确认」支付{pending.get('label', '')}，或回复「取消」放弃本次充值。",
                       reason="recharge_awaiting_confirm")

    # --- 无 pending，识别是否涉及"充值/购买套餐" ---
    # 注意区分（判断顺序很重要）：
    #  · 怎么升级套餐 / 升级规则          -> 知识问答，不归本流程（返回 None）
    #  · 查套餐 / 有哪些套餐 / 套餐价格     -> 只读查询，走 list_packages（无需 token）
    #  · 我要充值 / 充值X积分 / 买X积分     -> 写操作，需 token + 二次确认
    if "升级" in low:
        return None

    has_action = any(k in low for k in ("充值", "购买", "买"))
    has_package_word = "套餐" in low or "价格" in low or "多少钱" in low
    # "问套餐清单"类疑问（有哪些/有什么/价格/多少钱/能充哪些）优先按只读处理，
    # 即使句中出现"充值"（如"有哪些充值套餐"）也不算充值动作。
    asking_list = any(k in low for k in ("哪些", "有什么", "有什么套餐", "价格", "多少钱",
                                         "能充", "可以充", "套餐有"))
    # 只读：问套餐（不是明确的"我要充值X"）
    if has_package_word and (not has_action or asking_list):
        res = await run_tool("list_packages", {}, {})
        return Outcome(answer=_fmt_packages(res), tool="list_packages",
                       tool_result=res, reason="list_packages")

    is_recharge = ("充值" in low) or ("买" in low and "积分" in low) \
        or ("购买" in low and "积分" in low)
    if not is_recharge:
        return None

    # 需 token（写操作）
    if not token:
        return Outcome(answer="充值需要先登录万宝账号，请在小程序/APP 内使用客服。",
                       reason="recharge_need_login")

    pid = _detect_package(text)
    if pid is None:
        # 没说清买哪个，列套餐引导
        res = await run_tool("list_packages", {}, {})
        return Outcome(answer=_fmt_packages(res), tool="list_packages",
                       tool_result=res, reason="recharge_list_packages")

    # 拉套餐信息确定 label 与金额
    pk = await run_tool("list_packages", {}, {})
    label, price = f"套餐{pid}", None
    for p in (pk.get("packages") or []):
        if p.get("id") == pid:
            label = f"{p['name']}（{p['quota']}积分 / ¥{p['price']}）"
            price = p.get("price")
            break
    if session_key:
        session_store.set_pending(session_key, {"action": "recharge", "package_id": pid, "label": label})
    return Outcome(answer=f"确认要充值 {label} 吗？\n回复「确认」立即下单支付，回复「取消」放弃。",
                   reason="recharge_awaiting_confirm")


async def answer(
    rag: RagClient,
    question: str,
    *,
    history: list[dict] | None = None,
    llm: LLMClient | None = None,
    tenant: str = "default",
    token: str | None = None,
    session_key: str | None = None,
) -> Outcome:
    """完整一次客服答复（非流式）。"""
    # 0) 处理"充值"相关的二次确认（写操作）——优先于一切
    charge = await _handle_recharge(question, token=token, session_key=session_key)
    if charge is not None:
        return charge

    # 1) 意图识别
    intent = None
    if llm is not None:
        intent = await detect_intent(llm, question, history)

    # 1a) 转人工
    if (intent and intent.kind == "human") or wants_human(question):
        return Outcome(answer="好的，正在为您转接人工客服，请稍候……",
                       need_human=True, reason="user_requested_human")

    # 1b) 工具调用
    if intent and intent.kind == "tool" and intent.tool_name:
        res = await run_tool(intent.tool_name, intent.args, {"token": token, "tenant": tenant})
        ans = _fmt_tool_answer(intent.tool_name, res)
        return Outcome(answer=ans, tool=intent.tool_name, tool_result=res,
                       reason=f"tool:{intent.tool_name}")

    # 2) 知识问答（RAG）
    dept = route_dept(question)
    hist = to_history(history or [])
    try:
        res = await rag.chat(question=question, dept=dept, history=hist)
    except RagError as e:
        return Outcome(answer="抱歉，知识库暂时不可用，已为您转接人工客服。",
                       need_human=True, reason=f"rag_error:{e}", dept=dept)

    if res.get("refused"):
        return Outcome(answer=res.get("answer") or "抱歉，这个问题我暂时无法准确回答，已为您转接人工客服。",
                       citations=res.get("citations") or [], need_human=True,
                       reason="kb_refused", dept=dept, paradigm=res.get("paradigm"))

    return Outcome(answer=res.get("answer", ""), citations=res.get("citations") or [],
                   need_human=False, reason=res.get("route_reason") or "answered",
                   dept=dept, paradigm=res.get("paradigm"))


# 兼容旧名
KbOutcome = Outcome
