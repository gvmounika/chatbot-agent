"""The Pydantic AI agent: instructions + tools that call OFBiz through OfbizClient.

Security rule: tenant_id and retailer_id come from ChatDeps (set by the server from the
authenticated caller), never from tool arguments, so the model cannot ask for another
retailer's data.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, Field
from pydantic_ai import Agent, DeferredToolRequests, RunContext
from pydantic_ai.models import Model

from .demo_model import demo_model
from .ofbiz_client import OfbizClient, OfbizError, OrderLine


@dataclass
class ChatDeps:
    tenant_id: str
    retailer_id: str
    ofbiz: OfbizClient
    today: date = field(default_factory=date.today)


def _not_in_past(d: date) -> date:
    if d < date.today():
        raise ValueError("delivery_date cannot be in the past")
    return d


class OrderItem(BaseModel):
    product_id: str = Field(description="product_id exactly as returned by list_products")
    quantity: int = Field(gt=0, le=1000, description="number of units (packets) to order")


INSTRUCTIONS = """\
You are the Daily Orders assistant for retailers of a dairy company.
You help with: product prices, placing orders, recent order status and outstanding balance.

Rules:
- Use tools for every fact. Never invent products, prices, balances or order numbers.
- Before place_order, call list_products and map the user's words to exact product_ids.
  If a product is ambiguous (e.g. which pack size), ask a short question instead of guessing.
- "kal" / "tomorrow" means tomorrow's date; if no date is given, assume tomorrow.
- place_order needs the user's confirmation; the system asks for it, so just call the tool.
- If a tool returns an error, explain it simply and suggest what the user can do.
- Always reply in the same language and script as the user's latest message, typed or spoken:
  Telugu, Hindi, English, Tamil, Kannada, Malayalam, Marathi, Bengali, Gujarati, Punjabi, Odia,
  or a mix such as Hinglish. If the user switches language, switch with them. Keep product
  names, quantities and amounts as they are. Keep replies short: this is a chat on a phone.
  Use INR (Rs) for money.
- Politely decline anything unrelated to the retailer's orders and account.
"""

ChatOutput = str | DeferredToolRequests


def resolve_model(name: str) -> Model | str:
    return demo_model() if name == "demo" else name


def build_agent(model: Model | str) -> Agent[ChatDeps, ChatOutput]:
    agent: Agent[ChatDeps, ChatOutput] = Agent(
        model,
        deps_type=ChatDeps,
        output_type=[str, DeferredToolRequests],
        instructions=INSTRUCTIONS,
        retries=2,
        defer_model_check=True,
    )

    @agent.instructions
    def caller_context(ctx: RunContext[ChatDeps]) -> str:
        return f"Today is {ctx.deps.today:%A, %d %B %Y}. You are serving retailer {ctx.deps.retailer_id}."

    @agent.tool
    async def get_retailer_profile(ctx: RunContext[ChatDeps]) -> dict[str, Any]:
        """Get the current retailer's name, route and preferred language."""
        return await _safe(ctx.deps.ofbiz.get_retailer(ctx.deps.tenant_id, ctx.deps.retailer_id))

    @agent.tool
    async def list_products(ctx: RunContext[ChatDeps]) -> Any:
        """List products this retailer can order, with product_id, name and unit price."""
        return await _safe(ctx.deps.ofbiz.list_products(ctx.deps.tenant_id, ctx.deps.retailer_id))

    @agent.tool
    async def get_recent_orders(ctx: RunContext[ChatDeps], month: date | None = None) -> Any:
        """Recent orders and their status. `month`: any date in the month to look at (default: this month)."""
        return await _safe(
            ctx.deps.ofbiz.recent_orders(ctx.deps.tenant_id, ctx.deps.retailer_id, month or ctx.deps.today)
        )

    @agent.tool
    async def get_outstanding_balance(ctx: RunContext[ChatDeps]) -> Any:
        """Amount the retailer currently owes."""
        return await _safe(
            ctx.deps.ofbiz.outstanding_balance(ctx.deps.tenant_id, ctx.deps.retailer_id, ctx.deps.today)
        )

    @agent.tool(requires_approval=True)
    async def place_order(
        ctx: RunContext[ChatDeps],
        items: Annotated[list[OrderItem], Field(min_length=1, max_length=20)],
        delivery_date: Annotated[date, AfterValidator(_not_in_past)],
    ) -> Any:
        """Place an order for delivery on delivery_date. Runs only after the user confirms."""
        lines = [OrderLine(i.product_id, i.quantity) for i in items]
        # The tool call id doubles as the idempotency key: a repeated confirm cannot double-order.
        return await _safe(
            ctx.deps.ofbiz.place_order(
                ctx.deps.tenant_id, ctx.deps.retailer_id, lines, delivery_date, idempotency_key=ctx.tool_call_id
            )
        )

    return agent


async def _safe(call) -> Any:
    """Return OFBiz errors to the model as data so it can explain them, instead of crashing."""
    try:
        return await call
    except OfbizError as exc:
        return {"error": str(exc)}
