"""One chat turn: load session -> resolve pending confirmation -> run agent -> save session."""

from __future__ import annotations

import asyncio
import logging
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from typing import Literal

from pydantic import BaseModel, Field
from pydantic_ai import Agent, AgentRunError, DeferredToolRequests, DeferredToolResults, ToolDenied, UsageLimits
from pydantic_ai.messages import ToolCallPart

from .agent import ChatDeps, ChatOutput
from .config import Settings
from .confirm_text import NO_WORDS, YES_WORDS, confirm_prompt, order_header, reply_word, script_language, total_label
from .ofbiz_client import OfbizClient, OfbizError
from .session_store import PendingApproval, SessionStore, session_key

log = logging.getLogger("chatbot")

class ChatRequest(BaseModel):
    # In production tenant_id / retailer_id come from the verified caller (WhatsApp phone
    # lookup, JWT), not from the request body. They are in the body here to keep the sample simple.
    tenant_id: str = Field(min_length=1, max_length=40)
    retailer_id: str = Field(min_length=1, max_length=40)
    channel: Literal["web", "whatsapp", "voice"] = "web"
    message: str = Field(min_length=1, max_length=2000)


class ChatResponse(BaseModel):
    reply: str
    awaiting_confirmation: bool = False
    pending: list[PendingApproval] = Field(default_factory=list)
    usage: dict[str, int] = Field(default_factory=dict)


class ChatService:
    def __init__(self, agent: Agent[ChatDeps, ChatOutput], store: SessionStore, ofbiz: OfbizClient,
                 settings: Settings) -> None:
        self.agent = agent
        self.store = store
        self.ofbiz = ofbiz
        self.settings = settings
        # Users often send several messages quickly; process one turn per session at a time.
        self._locks: defaultdict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

    async def handle(self, req: ChatRequest) -> ChatResponse:
        key = session_key(req.tenant_id, req.channel, req.retailer_id)
        async with self._locks[key]:
            return await self._turn(key, req)

    async def _turn(self, key: str, req: ChatRequest) -> ChatResponse:
        session = await self.store.load(key)
        deps = ChatDeps(tenant_id=req.tenant_id, retailer_id=req.retailer_id, ofbiz=self.ofbiz)

        prompt: str | None = req.message
        deferred: DeferredToolResults | None = None
        if session.pending:
            word = reply_word(req.message)
            if word in YES_WORDS:
                deferred = DeferredToolResults(approvals={p.tool_call_id: True for p in session.pending})
                prompt = None
            elif word in NO_WORDS:
                deferred = DeferredToolResults(
                    approvals={p.tool_call_id: ToolDenied("The user cancelled. Do not place it.") for p in session.pending})
                prompt = None
            else:  # user changed their mind mid-confirmation: deny, then pass on what they said
                deferred = DeferredToolResults(
                    approvals={p.tool_call_id: ToolDenied("Not confirmed; see the user's new message.")
                               for p in session.pending})

        try:
            result = await self.agent.run(
                prompt,
                message_history=session.history,
                deferred_tool_results=deferred,
                deps=deps,
                usage_limits=UsageLimits(request_limit=8),  # stops runaway tool loops
            )
        except AgentRunError as exc:
            log.exception("agent run failed for %s", key)
            return ChatResponse(reply=f"Sorry, I am having trouble right now ({type(exc).__name__}). Please try again.")

        session.pending = []
        if isinstance(result.output, DeferredToolRequests):
            # The confirmation is written in the language of the message that asked for the order.
            language = script_language(req.message)
            session.pending = [await self._pending(call, deps, language) for call in result.output.approvals]
            reply = "\n\n".join(p.summary for p in session.pending) + "\n\n" + confirm_prompt(language)
        else:
            reply = result.output

        session.set_history(result.all_messages(), self.settings.max_history_messages)
        await self.store.save(session)

        u = result.usage
        log.info("turn %s tokens in=%s out=%s requests=%s", key, u.input_tokens, u.output_tokens, u.requests)
        return ChatResponse(
            reply=reply,
            awaiting_confirmation=bool(session.pending),
            pending=session.pending,
            usage={"input_tokens": u.input_tokens, "output_tokens": u.output_tokens, "requests": u.requests},
        )

    async def _pending(self, call: ToolCallPart, deps: ChatDeps, language: str = "en") -> PendingApproval:
        args = call.args_as_dict()
        summary = f"Please confirm {call.tool_name}: {args}"
        if call.tool_name == "place_order":
            summary = await self._order_summary(args, deps, language)
        return PendingApproval(tool_call_id=call.tool_call_id, tool_name=call.tool_name, args=args, summary=summary)

    async def _order_summary(self, args: dict, deps: ChatDeps, language: str = "en") -> str:
        """Build the confirmation text from OFBiz prices, not from the model, so totals are exact."""
        try:
            catalogue = {p.get("product_id"): p for p in await self.ofbiz.list_products(deps.tenant_id, deps.retailer_id)}
        except OfbizError:
            catalogue = {}
        lines, total = [], Decimal(0)
        for item in args.get("items", []):
            product = catalogue.get(item["product_id"], {})
            name = product.get("name", item["product_id"])
            try:
                amount = Decimal(str(product["unit_price"])) * int(item["quantity"])
                total += amount
                lines.append(f"- {item['quantity']} x {name} = Rs {amount:.2f}")
            except (KeyError, InvalidOperation, ValueError):
                lines.append(f"- {item['quantity']} x {name}")
        total_line = f"\n{total_label(language)}: Rs {total:.2f}" if total else ""
        return order_header(language, str(args.get("delivery_date"))) + "\n" + "\n".join(lines) + total_line
