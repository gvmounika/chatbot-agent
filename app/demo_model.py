"""An offline stand-in for an LLM (CHATBOT_MODEL=demo).

It uses simple keyword rules to pick tools, so you can try the whole flow (API, tools,
sessions, confirmation) with no API key. Swap in a real model for real understanding.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    RetryPromptPart,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel

HELP = (
    "Hi! I can help with:\n"
    "- prices: \"show products\"\n"
    "- orders: \"20 toned milk 1 litre and 10 curd tomorrow\"\n"
    "- status: \"my orders\"\n"
    "- balance: \"what is my balance\""
)

# keyword -> product_id (checked in order, first match wins)
_PRODUCT_WORDS = [
    (("ghee",), "GHEE1L"),
    (("curd", "dahi", "perugu"), "CURD500"),
    (("full cream", "fcm"), "FCM500"),
    (("toned 1", "1 l", "1l", "litre", "liter"), "TM1L"),
    (("toned", "milk", "doodh", "paalu"), "TM500"),
]


def demo_model() -> FunctionModel:
    return FunctionModel(_respond, model_name="demo")


def _respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    parts = messages[-1].parts if isinstance(messages[-1], ModelRequest) else []
    if any(isinstance(p, RetryPromptPart) for p in parts):
        return _text("Sorry, I could not understand that order. Try: \"20 toned milk 1 litre tomorrow\".")
    returns = [p for p in parts if isinstance(p, ToolReturnPart)]
    user = next((p for p in reversed(parts) if isinstance(p, UserPromptPart)), None)
    if returns and user is None:
        return _text(_describe(returns[-1]))
    text = str(user.content).lower() if user else ""

    if any(w in text for w in ("price", "product", "rate", "list")):
        return _call("list_products", {})
    if any(w in text for w in ("balance", "due", "outstanding", "owe")):
        return _call("get_outstanding_balance", {})
    items = _parse_items(text)
    if items:
        when = date.today() if "today" in text else date.today() + timedelta(days=1)
        return _call("place_order", {"items": items, "delivery_date": when.isoformat()})
    if any(w in text for w in ("my order", "status", "last order", "orders")):
        return _call("get_recent_orders", {})
    if any(w in text for w in ("who am i", "profile", "my shop")):
        return _call("get_retailer_profile", {})
    return _text(HELP)


def _parse_items(text: str) -> list[dict[str, Any]]:
    items = []
    for chunk in re.split(r",| and | aur |\+", text):
        qty = re.search(r"\b(\d{1,4})\b", chunk)
        if not qty:
            continue
        rest = chunk[: qty.start()] + chunk[qty.end():]
        for words, product_id in _PRODUCT_WORDS:
            if any(w in rest for w in words):
                items.append({"product_id": product_id, "quantity": int(qty.group(1))})
                break
    return items


def _describe(part: ToolReturnPart) -> str:
    data = part.content
    if isinstance(data, dict) and "error" in data:
        return f"Sorry, that did not work: {data['error']}"
    if part.tool_name == "list_products" and isinstance(data, list):
        lines = [f"- {p.get('name', p.get('product_id'))}: Rs {p.get('unit_price', '?')}" for p in data]
        return "Today's products:\n" + "\n".join(lines)
    if part.tool_name == "get_outstanding_balance" and isinstance(data, dict):
        return f"Your outstanding balance is Rs {data.get('net_amount_due')}."
    if part.tool_name == "get_recent_orders" and isinstance(data, list):
        lines = [f"- {o.get('order_id')} on {o.get('date')}: Rs {o.get('total')} ({o.get('status')})" for o in data]
        return "Your recent orders:\n" + "\n".join(lines) if lines else "No orders this month."
    if part.tool_name == "place_order" and isinstance(data, dict) and "order_id" in data:
        return (f"Order {data['order_id']} is placed for {data['delivery_date']}. "
                f"Total Rs {data['total']}. Thank you!")
    if part.tool_name == "place_order":
        return "Okay, I have not placed the order. What would you like instead?"
    if part.tool_name == "get_retailer_profile" and isinstance(data, dict):
        return f"You are {data.get('name', data.get('retailer_id'))}."
    return str(data)


def _text(s: str) -> ModelResponse:
    return ModelResponse(parts=[TextPart(s)])


def _call(name: str, args: dict[str, Any]) -> ModelResponse:
    return ModelResponse(parts=[ToolCallPart(name, args)])
