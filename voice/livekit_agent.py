"""Voice front end for the chatbot, built on LiveKit Agents.

    caller audio -> Silero VAD -> STT -> ChatService (Pydantic AI + tools) -> TTS
    (STT and TTS providers are chosen in .env, see voice/providers.py; default Google)

The "brain" is the same ChatService the /chat API uses, called in-process with channel="voice",
so tools, OFBiz calls, YES/NO confirmation and session memory all behave exactly as in text.
LiveKit only handles the live audio: turn detection, interruptions, and (later) phone calls.

Run (from the repo root):
    python -m voice.livekit_agent console     # talk through this computer's mic and speakers
    python -m voice.livekit_agent dev         # join rooms on a LiveKit server (LIVEKIT_URL etc.)
"""

from __future__ import annotations

import asyncio
import logging
import os
import uuid

from livekit.agents import (
    DEFAULT_API_CONNECT_OPTIONS,
    Agent,
    AgentServer,
    AgentSession,
    APIConnectOptions,
    JobContext,
    cli,
    llm,
)
from livekit.agents.types import NOT_GIVEN, NotGivenOr
from livekit.plugins import silero

from app.agent import build_agent, resolve_model
from app.chat_service import ChatRequest, ChatService
from app.config import get_settings  # also loads .env (SARVAM_API_KEY, ANTHROPIC_API_KEY, ...)
from app.ofbiz_client import build_client
from app.session_store import build_store

from .providers import build_stt, build_tts
from .speech_text import normalize_spoken_reply, to_speech

log = logging.getLogger("chatbot.voice")

GREETING = os.getenv("VOICE_GREETING", "Namaste! Daily Orders here. What would you like to order today?")


def build_service() -> ChatService:
    settings = get_settings()
    # Voice needs a fast first reply; VOICE_MODEL lets you pick a quicker model (Sonnet/Haiku)
    # for calls while the text channels keep CHATBOT_MODEL.
    model = os.getenv("VOICE_MODEL") or settings.model
    log.info("voice model=%s ofbiz=%s", model, settings.ofbiz_mode)
    return ChatService(build_agent(resolve_model(model)), build_store(settings), build_client(settings), settings)


class ChatServiceLLM(llm.LLM):
    """Adapter that lets LiveKit treat our ChatService as its "LLM".

    LiveKit keeps its own transcript in chat_ctx, but we only send the latest user utterance:
    the ChatService already stores the real conversation (with tool calls) per retailer.
    """

    def __init__(self, service: ChatService, tenant_id: str, retailer_id: str) -> None:
        super().__init__()
        self.service = service
        self.tenant_id = tenant_id
        self.retailer_id = retailer_id
        self.awaiting_confirmation = False

    @property
    def model(self) -> str:
        return "daily-orders-chat-service"

    @property
    def provider(self) -> str:
        return "chatbot-agent"

    def chat(self, *, chat_ctx: llm.ChatContext, tools: list[llm.Tool] | None = None,
             conn_options: APIConnectOptions = DEFAULT_API_CONNECT_OPTIONS,
             parallel_tool_calls: NotGivenOr[bool] = NOT_GIVEN, tool_choice: NotGivenOr[llm.ToolChoice] = NOT_GIVEN,
             extra_kwargs: NotGivenOr[dict] = NOT_GIVEN) -> llm.LLMStream:
        # No automatic retries: a retried "yes" must never reach the service twice.
        return _ChatServiceStream(self, chat_ctx=chat_ctx, tools=tools or [],
                                  conn_options=APIConnectOptions(max_retry=0, timeout=conn_options.timeout))

    async def reply(self, heard: str) -> str:
        message = normalize_spoken_reply(heard, self.awaiting_confirmation)
        log.info("heard=%r -> sent=%r", heard, message)
        req = ChatRequest(tenant_id=self.tenant_id, retailer_id=self.retailer_id, channel="voice",
                          message=message[:2000])
        # shield(): if the caller interrupts while an order is being placed, LiveKit cancels this
        # reply, but the chat turn itself must still finish and save its state.
        res = await asyncio.shield(self.service.handle(req))
        self.awaiting_confirmation = res.awaiting_confirmation
        log.info("reply=%r usage=%s", res.reply, res.usage)
        return to_speech(res.reply)


class _ChatServiceStream(llm.LLMStream):
    async def _run(self) -> None:
        owner: ChatServiceLLM = self._llm  # type: ignore[assignment]
        user_turns = [m for m in self._chat_ctx.items if getattr(m, "role", None) == "user"]
        heard = (user_turns[-1].text_content or "").strip() if user_turns else ""
        if not heard:
            return
        text = await owner.reply(heard)
        self._event_ch.send_nowait(
            llm.ChatChunk(id=str(uuid.uuid4()), delta=llm.ChoiceDelta(role="assistant", content=text)))


class DailyOrdersVoiceAgent(Agent):
    def __init__(self) -> None:
        # The instructions are unused by ChatService (it has its own); LiveKit requires a value.
        super().__init__(instructions="Daily Orders voice assistant.")

    async def on_enter(self) -> None:
        self.session.say(GREETING)


def prewarm(proc) -> None:
    proc.userdata["vad"] = silero.VAD.load()


server = AgentServer(setup_fnc=prewarm)


@server.rtc_session()
async def entrypoint(ctx: JobContext) -> None:
    # Prototype: one fixed retailer. In production, look the retailer up from the caller's
    # phone number (SIP participant attributes) the same way the WhatsApp webhook would.
    tenant_id = os.getenv("VOICE_TENANT_ID", "demo")
    retailer_id = os.getenv("VOICE_RETAILER_ID", "R1001")

    session = AgentSession(
        vad=ctx.proc.userdata["vad"],
        stt=build_stt(),  # VOICE_STT in .env: google | sarvam | azure | deepgram
        llm=ChatServiceLLM(build_service(), tenant_id, retailer_id),
        tts=build_tts(),  # VOICE_TTS in .env: google | sarvam | azure | elevenlabs
        # Never start answering before the caller has finished: a guessed "yes" would place an order.
        preemptive_generation=False,
    )
    await session.start(agent=DailyOrdersVoiceAgent(), room=ctx.room)


if __name__ == "__main__":
    cli.run_app(server)
