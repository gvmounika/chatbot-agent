"""Offline tests for the voice layer: text adaptation and the LiveKit adapter (no audio, no keys)."""

import pytest

pytest.importorskip("livekit.agents")  # voice extras are optional (requirements-voice.txt)

from livekit.agents import llm  # noqa: E402

from app.agent import build_agent, resolve_model  # noqa: E402
from app.chat_service import ChatService  # noqa: E402
from app.config import Settings  # noqa: E402
from app.ofbiz_client import MockOfbizClient  # noqa: E402
from app.session_store import InMemorySessionStore  # noqa: E402
from voice.livekit_agent import ChatServiceLLM  # noqa: E402
from voice.speech_text import normalize_spoken_reply, to_speech  # noqa: E402


@pytest.mark.parametrize("said", ["yes", "Haan ji.", "theek hai", "हाँ जी", "అవును", "ok, confirm"])
def test_spoken_yes(said):
    assert normalize_spoken_reply(said, awaiting_confirmation=True) == "yes"


@pytest.mark.parametrize("said", ["no", "nahi", "नहीं।", "వద్దు", "haan nahi"])
def test_spoken_no(said):
    assert normalize_spoken_reply(said, awaiting_confirmation=True) == "no"


def test_long_sentence_and_no_pending_pass_through():
    long = "haan, 10 curd bhi add karo aur paneer"
    assert normalize_spoken_reply(long, awaiting_confirmation=True) == long
    assert normalize_spoken_reply("ok", awaiting_confirmation=False) == "ok"


def test_to_speech_reads_naturally():
    text = to_speech("Please confirm your order for 2026-12-05:\n- 20 x Toned Milk 1 L = Rs 1080.00\n"
                     "Total: Rs 1080.00\n\nReply YES to confirm or NO to cancel.")
    assert text == ("Please confirm your order for 05/12/2026. 20 Toned Milk 1 L, 1080 rupees. "
                    "Total: 1080 rupees. Shall I place it? Please say yes or no.")


async def _say(adapter, ctx, text):
    ctx.add_message(role="user", content=text)
    out = ""
    async with adapter.chat(chat_ctx=ctx) as stream:
        async for chunk in stream:
            out += chunk.delta.content or ""
    ctx.add_message(role="assistant", content=out)
    return out


async def test_livekit_adapter_orders_and_confirms_by_voice():
    settings = Settings(model="demo", ofbiz_mode="mock", redis_url=None)
    ofbiz = MockOfbizClient()
    service = ChatService(build_agent(resolve_model("demo")), InMemorySessionStore(3600), ofbiz, settings)
    adapter = ChatServiceLLM(service, "demo", "R1001")
    ctx = llm.ChatContext.empty()

    first = await _say(adapter, ctx, "20 toned milk 1 litre tomorrow")
    assert "Please say yes or no" in first and adapter.awaiting_confirmation
    second = await _say(adapter, ctx, "Haan ji.")
    assert "placed" in second and not adapter.awaiting_confirmation
    assert len(ofbiz.orders) == 1


@pytest.fixture
def speech_keys(tmp_path, monkeypatch):
    """Placeholder keys plus a well-formed (fake) Google service-account file. Nothing is called."""
    import json

    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    pem = rsa.generate_private_key(public_exponent=65537, key_size=2048).private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
    creds = tmp_path / "gcp.json"
    creds.write_text(json.dumps({"type": "service_account", "project_id": "demo", "private_key_id": "x",
                                 "private_key": pem, "client_email": "demo@demo.iam.gserviceaccount.com",
                                 "client_id": "1", "token_uri": "https://oauth2.googleapis.com/token"}))
    for name, value in {"GOOGLE_APPLICATION_CREDENTIALS": str(creds), "SARVAM_API_KEY": "x",
                        "AZURE_SPEECH_KEY": "x", "AZURE_SPEECH_REGION": "centralindia",
                        "DEEPGRAM_API_KEY": "x", "ELEVENLABS_API_KEY": "x"}.items():
        monkeypatch.setenv(name, value)
    for name in ("VOICE_STT", "VOICE_TTS"):
        monkeypatch.delenv(name, raising=False)


async def test_every_speech_provider_builds_and_google_is_default(speech_keys):
    from voice.providers import STT_PROVIDERS, TTS_PROVIDERS, build_stt, build_tts

    assert "google" in type(build_stt()).__module__ and "google" in type(build_tts()).__module__
    for name in STT_PROVIDERS:
        assert name in type(build_stt(name)).__module__
    for name in TTS_PROVIDERS:
        assert name in type(build_tts(name)).__module__


def test_missing_key_names_the_variable(monkeypatch):
    from voice.providers import build_stt

    monkeypatch.delenv("DEEPGRAM_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="DEEPGRAM_API_KEY"):
        build_stt("deepgram")
    with pytest.raises(ValueError, match="choose one of"):
        build_stt("whisper")
