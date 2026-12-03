"""Runs fully offline: demo model + mock OFBiz + in-memory sessions. No API key needed."""

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from pydantic_ai.messages import ModelRequest, ModelResponse, TextPart, ToolCallPart, UserPromptPart
from pydantic_ai.models.function import FunctionModel
from pydantic_ai.models.test import TestModel

from app.agent import ChatDeps, build_agent, resolve_model
from app.chat_service import ChatRequest, ChatService
from app.config import Settings
from app.ofbiz_client import MockOfbizClient
from app.session_store import InMemorySessionStore, trim_history


def make_service(model=None):
    settings = Settings(model="demo", ofbiz_mode="mock", redis_url=None)
    ofbiz = MockOfbizClient()
    service = ChatService(build_agent(model or resolve_model("demo")), InMemorySessionStore(3600), ofbiz, settings)
    return service, ofbiz


def req(message, retailer="R1001"):
    return ChatRequest(tenant_id="demo", retailer_id=retailer, message=message)


async def test_lists_products_from_ofbiz():
    service, _ = make_service()
    resp = await service.handle(req("show products"))
    assert "Toned Milk 1 L: Rs 54.00" in resp.reply
    assert not resp.awaiting_confirmation


async def test_order_waits_for_confirmation_then_places_once():
    service, ofbiz = make_service()

    resp = await service.handle(req("20 toned milk 1 litre and 10 curd tomorrow"))
    assert resp.awaiting_confirmation
    assert "Total: Rs 1430.00" in resp.reply  # 20 x 54 + 10 x 35, computed from OFBiz prices
    assert ofbiz.orders == {}  # nothing written yet

    resp = await service.handle(req("yes"))
    assert "Order SO-1042 is placed" in resp.reply
    assert len(ofbiz.orders) == 1

    resp = await service.handle(req("yes"))  # a second "yes" must not create another order
    assert len(ofbiz.orders) == 1
    assert not resp.awaiting_confirmation


async def test_cancel_does_not_place_order():
    service, ofbiz = make_service()
    await service.handle(req("5 ghee"))
    resp = await service.handle(req("no"))
    assert ofbiz.orders == {}
    assert "not placed" in resp.reply


async def test_new_message_during_confirmation_drops_pending_order():
    service, ofbiz = make_service()
    await service.handle(req("5 ghee"))
    resp = await service.handle(req("what is my balance"))
    assert "12450.00" in resp.reply
    assert not resp.awaiting_confirmation
    assert ofbiz.orders == {}


async def test_other_retailer_data_is_not_reachable():
    service, _ = make_service()
    resp = await service.handle(req("show products", retailer="R9999"))
    assert "not found" in resp.reply


async def test_past_delivery_date_is_rejected_before_confirmation():
    """A scripted 'LLM' first asks for yesterday, gets a validation retry, then fixes the date."""
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    calls = []

    def llm(messages, info):
        calls.append(len(calls))
        when = yesterday if len(calls) == 1 else tomorrow
        return ModelResponse(parts=[ToolCallPart("place_order", {
            "items": [{"product_id": "TM500", "quantity": 2}], "delivery_date": when})])

    service, _ = make_service(FunctionModel(llm))
    resp = await service.handle(req("2 milk"))
    assert resp.awaiting_confirmation
    assert resp.pending[0].args["delivery_date"] == tomorrow
    assert len(calls) == 2


async def test_read_tools_run_without_errors():
    # TestModel invents arguments (e.g. a 2024 date), which place_order rightly rejects,
    # so this smoke test covers the read tools; place_order has its own tests above.
    read_tools = ["get_retailer_profile", "list_products", "get_recent_orders", "get_outstanding_balance"]
    agent = build_agent(TestModel(call_tools=read_tools))
    result = await agent.run("hi", deps=ChatDeps(tenant_id="demo", retailer_id="R1001", ofbiz=MockOfbizClient()))
    assert result.output is not None


def test_trim_history_never_splits_tool_call_from_result():
    def turn(i):
        return [ModelRequest(parts=[UserPromptPart(f"q{i}")]), ModelResponse(parts=[TextPart(f"a{i}")])]
    history = [m for i in range(10) for m in turn(i)]
    trimmed = trim_history(history, 5)
    assert isinstance(trimmed[0], ModelRequest)
    assert isinstance(trimmed[0].parts[0], UserPromptPart)
    assert len(trimmed) <= 5


def test_http_endpoint():
    from app.main import app

    with TestClient(app) as client:
        assert client.get("/health").json()["status"] == "ok"
        resp = client.post("/chat", json={"tenant_id": "demo", "retailer_id": "R1001", "message": "my orders"})
        assert resp.status_code == 200
        assert "SO-1031" in resp.json()["reply"]
        assert client.post("/chat", json={"tenant_id": "demo", "retailer_id": "R1001", "message": ""}).status_code == 422
