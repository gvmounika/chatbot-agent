"""Web page microphone endpoints (/speech/*), with the speech services faked so no key or network is needed."""

import base64
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app import speech
from app.main import app

REAL_CLIENT = httpx.AsyncClient
KEYS = ("SARVAM_API_KEY", "DEEPGRAM_API_KEY", "ELEVENLABS_API_KEY")


def _fake(monkeypatch, handler):
    monkeypatch.setattr(speech.httpx, "AsyncClient",
                        lambda **kw: REAL_CLIENT(transport=httpx.MockTransport(handler), **kw))


@pytest.fixture
def services(monkeypatch):
    """Fake Sarvam, Deepgram and ElevenLabs: records each request and answers like the real APIs."""
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        host, path = request.url.host, request.url.path
        if host == "api.sarvam.ai" and path == "/speech-to-text":
            return httpx.Response(200, json={"transcript": "Haan jee.", "language_code": "hi-IN"})
        if host == "api.sarvam.ai":
            return httpx.Response(200, json={"audios": [base64.b64encode(b"ID3sarvam").decode()]})
        if host == "api.deepgram.com" and path == "/v1/speak":
            return httpx.Response(200, content=b"ID3aura")
        if host == "api.elevenlabs.io" and path == "/v1/speech-to-text":
            return httpx.Response(200, json={"text": "மீ order தயார்", "language_code": "tam"})
        if host == "api.deepgram.com":
            alt = {"transcript": "बीस packet toned milk भेजना", "languages": ["hi"]}
            return httpx.Response(200, json={"results": {"channels": [{"alternatives": [alt]}]}})
        if host == "api.elevenlabs.io":
            return httpx.Response(200, content=b"ID3eleven")
        return httpx.Response(404)

    for k in KEYS:
        monkeypatch.setenv(k, "test-" + k.split("_")[0].lower())
    _fake(monkeypatch, handler)
    return calls


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def test_status_lists_only_providers_with_keys(client, monkeypatch):
    for k in KEYS:
        monkeypatch.delenv(k, raising=False)
    assert client.get("/speech/status").json() == {"enabled": False, "stt": [], "tts": []}
    monkeypatch.setenv("SARVAM_API_KEY", "x")
    monkeypatch.setenv("ELEVENLABS_API_KEY", "x")
    assert client.get("/speech/status").json() == {"enabled": True, "stt": ["sarvam", "elevenlabs"],
                                                   "tts": ["sarvam", "elevenlabs"]}


def test_sarvam_maps_haan_ji_to_yes_only_while_awaiting(client, services):
    waiting = client.post("/speech/transcribe?awaiting=true", content=b"RIFF....WAVE",
                          headers={"Content-Type": "audio/wav"}).json()
    assert waiting == {"heard": "Haan jee.", "message": "yes", "language": "hi-IN", "provider": "sarvam"}

    idle = client.post("/speech/transcribe", content=b"RIFF....WAVE").json()
    assert idle["message"] == "Haan jee."
    assert services[0].headers["api-subscription-key"] == "test-sarvam"
    assert b'name="language_code"\r\n\r\nunknown' in services[0].content


def test_deepgram_transcribes_with_nova3_multilingual(client, services):
    res = client.post("/speech/transcribe?provider=deepgram", content=b"RIFF....WAVE",
                      headers={"Content-Type": "audio/wav"}).json()
    assert res == {"heard": "बीस packet toned milk भेजना", "message": "बीस packet toned milk भेजना",
                   "language": "hi", "provider": "deepgram"}
    sent = services[0]
    assert sent.url.params["model"] == "nova-3" and sent.url.params["language"] == "multi"
    assert sent.headers["authorization"] == "Token test-deepgram"
    assert sent.content == b"RIFF....WAVE"


def test_transcribe_rejects_empty_audio(client, services):
    assert client.post("/speech/transcribe", content=b"").status_code == 400
    assert services == []


def test_sarvam_reads_a_cleaned_reply_in_english(client, services):
    reply = "Order summary:\n- 20 x Toned Milk 1L = Rs 1080.00\nReply YES to confirm or NO to cancel."
    res = client.post("/speech/speak", json={"text": reply})
    assert res.status_code == 200 and res.headers["content-type"] == "audio/mpeg"
    assert res.content == b"ID3sarvam"
    sent = json.loads(services[0].content)
    assert sent["text"] == "Order summary. 20 Toned Milk 1L, 1080 rupees. Shall I place it? Please say yes or no."
    assert sent["target_language_code"] == "en-IN"


@pytest.mark.parametrize("reply, model, lang", [
    ("Your order is placed.", "eleven_flash_v2_5", "en"),
    ("आपका ऑर्डर हो गया।", "eleven_flash_v2_5", "hi"),
    ("மீ ஆர்டர் தயார்.", "eleven_flash_v2_5", "ta"),
    ("మీ ఆర్డర్ పూర్తయింది.", "eleven_v3", "te"),  # Flash has no Telugu
])
def test_elevenlabs_picks_a_model_that_speaks_the_language(client, services, reply, model, lang):
    res = client.post("/speech/speak", json={"text": reply, "provider": "elevenlabs"})
    assert res.status_code == 200 and res.content == b"ID3eleven"
    sent = services[0]
    assert sent.headers["xi-api-key"] == "test-elevenlabs"
    assert json.loads(sent.content) == {"text": reply, "model_id": model, "language_code": lang}


def test_unknown_or_unconfigured_provider_is_a_clear_error(client, monkeypatch):
    assert client.post("/speech/speak", json={"text": "hi", "provider": "acme"}).status_code == 400
    monkeypatch.delenv("DEEPGRAM_API_KEY", raising=False)
    res = client.post("/speech/transcribe?provider=deepgram", content=b"RIFF")
    assert res.status_code == 503 and "DEEPGRAM_API_KEY" in res.json()["detail"]


@pytest.mark.parametrize("reply, voice", [
    ("Your order is placed.", "en-IN"),
    ("आपका ऑर्डर हो गया।", "hi-IN"),
    ("మీ ఆర్డర్ పూర్తయింది.", "te-IN"),
    ("உங்கள் ஆர்டர் தயார்.", "ta-IN"),
    ("ನಿಮ್ಮ ಆರ್ಡರ್ ಸಿದ್ಧವಾಗಿದೆ.", "kn-IN"),
    ("আপনার অর্ডার তৈরি।", "bn-IN"),
])
def test_reply_voice_follows_the_reply_script(reply, voice):
    assert speech.reply_language(reply) == voice


def test_noise_transcript_is_not_sent_to_the_agent(client, services, monkeypatch):
    _fake(monkeypatch, lambda request: httpx.Response(200, json={"transcript": "A.", "language_code": "mni-IN"}))
    assert client.post("/speech/transcribe", content=b"RIFF").json()["message"] == ""


def test_elevenlabs_scribe_transcribes(client, services):
    res = client.post("/speech/transcribe?provider=elevenlabs", content=b"RIFF....WAVE",
                      headers={"Content-Type": "audio/wav"}).json()
    assert res == {"heard": "மீ order தயார்", "message": "மீ order தயார்", "language": "tam", "provider": "elevenlabs"}
    sent = services[0]
    assert sent.headers["xi-api-key"] == "test-elevenlabs"
    assert b'name="model_id"\r\n\r\nscribe_v1' in sent.content


def test_deepgram_aura_speaks_with_the_english_voice(client, services):
    res = client.post("/speech/speak", json={"text": "Your order is placed.", "provider": "deepgram"})
    assert res.status_code == 200 and res.content == b"ID3aura"
    sent = services[0]
    assert sent.url.params["model"] == "aura-2-thalia-en" and sent.url.params["encoding"] == "mp3"
    assert json.loads(sent.content) == {"text": "Your order is placed."}


def test_provider_reason_is_passed_to_the_page(client, services, monkeypatch):
    msg = "The API key you used is missing the permission speech_to_text to execute this operation."
    _fake(monkeypatch, lambda request: httpx.Response(401, json={"detail": {"status": "missing_permissions", "message": msg}}))
    res = client.post("/speech/transcribe?provider=elevenlabs", content=b"RIFF")
    assert res.status_code == 502 and "speech_to_text" in res.json()["detail"]
