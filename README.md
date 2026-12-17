# Daily Orders chatbot (sample)

A small chatbot service built with **Python + Pydantic AI + FastAPI**. It receives a chat message,
lets an AI agent decide which OFBiz tools to call, and returns a reply. It follows the design in the
*Chatbot & WhatsApp Integration* briefing and visual guide:

```
POST /chat  ->  ChatService  ->  Pydantic AI agent  ->  tools  ->  OFBiz REST (/rest/suprabhat/...)
                    |                    |
              session store         LLM (any provider, or the offline "demo" model)
            (Redis or memory)
```

## Run it (no API key needed)

```bash
cd chatbot-agent
python -m venv .venv
.venv\Scripts\activate            # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env            # Linux/macOS: cp .env.example .env
uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000 for a test chat page, or call the API:

```bash
curl -X POST http://127.0.0.1:8000/chat -H "Content-Type: application/json" \
  -d '{"tenant_id":"demo","retailer_id":"R1001","channel":"web","message":"20 toned milk 1 litre and 10 curd tomorrow"}'
```

Reply (abridged):

```json
{"reply": "Please confirm your order for 2026-12-04:\n- 20 x Toned Milk 1 L = Rs 1080.00\n- 10 x Curd 500 g = Rs 350.00\nTotal: Rs 1430.00\n\nReply YES to confirm or NO to cancel.",
 "awaiting_confirmation": true, "pending": [...], "usage": {"input_tokens": 120, "output_tokens": 59, "requests": 1}}
```

Send `"message": "yes"` to place it. Try also: `show products`, `my orders`, `what is my balance`.

Run the tests: `pytest -q`

## Use a real LLM

Set `CHATBOT_MODEL` in `.env` to any Pydantic AI model string and add that provider's key:

| CHATBOT_MODEL | Key |
| --- | --- |
| `demo` | none (keyword rules, for trying the flow only) |
| `anthropic:claude-sonnet-5-5` | `ANTHROPIC_API_KEY` |
| `openai:<model>` | `OPENAI_API_KEY` |
| `openrouter:<vendor>/<model>` | `OPENROUTER_API_KEY` |

No code changes: this is the "switch models by config" rule from the briefing. With a real model the bot
understands free text, Hindi/Telugu and Hinglish ("kal 20 litre toned milk bhejna").

## Connect to live OFBiz

```
CHATBOT_OFBIZ_MODE=live
CHATBOT_OFBIZ_BASE_URL=https://<host>:8443/rest/suprabhat
CHATBOT_OFBIZ_USERNAME=<service account>
CHATBOT_OFBIZ_PASSWORD=<password>
```

Read tools call the existing endpoints in `hot-deploy/rest/.../RetailerApiServices.java`:

| Tool | OFBiz endpoint |
| --- | --- |
| `get_retailer_profile` | `GET /getRetailerDetails` |
| `list_products` | `GET /getRetailerProducts` |
| `get_recent_orders` | `GET /getFacilityOrders` |
| `get_outstanding_balance` | `GET /getRetailerPartyLedger` |
| `place_order` | **not wired yet** in live mode (see TODO in `ofbiz_client.py`: shopping-cart APIs) |

Field names in live responses are passed through trimmed; check them against real data and tighten
`LiveOfbizClient` once you have sample payloads.

## Speak into the chat page (microphone)

The test page has a 🎤 button next to Send. Tap it, speak (Hindi, Telugu, English or a mix), and tap it again.
The recording goes to Sarvam, which returns the text, and that text is sent to `/chat` like a typed message.
Replies to spoken messages are also read aloud; the 🔊 button in the header turns that off.

- **Choose the provider** in the bar above the input: *Listen with* Sarvam or Deepgram, *Speak with* Sarvam or ElevenLabs. Only providers whose key is in `.env` are listed (`SARVAM_API_KEY`, `DEEPGRAM_API_KEY`, `ELEVENLABS_API_KEY`); the choice is remembered. Each message shows who heard or spoke it and how long it took, for comparing. Deepgram has no Telugu; ElevenLabs uses Flash v2.5 for Hindi/English and eleven_v3 for Telugu. env`. With no key the mic button is hidden. Restart uvicorn after adding the key.
- While an order waits for confirmation, a short spoken "haan ji", "theek hai" or "అవును" counts as YES, and "nahi" or "వద్దు" as NO.
- Push to talk only: no live conversation or interrupting the bot. For that, see the voice prototype below.
- Endpoints: `POST /speech/transcribe` (WAV in, text out), `POST /speech/speak` (text in, MP3 out), `GET /speech/status`.
  Code: `app/speech.py` (endpoints, plain httpx, no extra packages) and `app/static/index.html` (recording). Speech is transcribed in Sarvam's codemix mode (Hindi/Telugu words in their own script, English in English) so the bot answers in the language you spoke, and the reply voice follows the reply's script (Telugu, Hindi, else Indian English). If a recording is silent the page says so instead of sending it. Optional overrides: `VOICE_STT_MODEL`, `VOICE_WEB_STT_MODE`, `VOICE_TTS_MODEL`, `VOICE_TTS_VOICE`.

## Talk to it (voice prototype, LiveKit Agents)

`voice/livekit_agent.py` puts a voice in front of the same `ChatService`, using
[LiveKit Agents](https://docs.livekit.io/agents/) for the live audio and a speech provider of your
choice (Google by default):

```
mic -> Silero VAD -> speech-to-text -> ChatService (channel="voice") -> text-to-speech -> speaker
```

```bash
pip install -r requirements-voice.txt
# add the speech provider key to .env (Google: GOOGLE_APPLICATION_CREDENTIALS, see below)
python -m voice.livekit_agent console     # talk through this computer's mic and speakers
```

Say "kal 20 packet toned milk aur 10 curd bhejna", then "haan ji" to confirm. Works with
`CHATBOT_MODEL=demo` too (English keywords only). `dev` mode joins rooms on a LiveKit server or LiveKit
Cloud instead (set `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET`); phone calls come in through
LiveKit SIP from a telephony provider such as Exotel or Plivo.

### Choose the speech providers

Listening (`VOICE_STT`) and speaking (`VOICE_TTS`) are chosen separately in `.env`, so you can compare
providers or mix them without code changes (`voice/providers.py`). Default: **Google** for both.

| Provider | `VOICE_STT` | `VOICE_TTS` | Keys in `.env` | Default model / voice |
| --- | --- | --- | --- | --- |
| **Google Cloud** | `google` | `google` | `GOOGLE_APPLICATION_CREDENTIALS` (service-account JSON path; enable Speech-to-Text and Text-to-Speech APIs) | Chirp 3, auto-detects among `VOICE_STT_LANGUAGES`; voice `hi-IN-Chirp3-HD-Charon` |
| **Sarvam** | `sarvam` | `sarvam` | `SARVAM_API_KEY` | saaras:v4 (`translit` mode); bulbul:v3 voice `shubh` |
| **Azure Speech** | `azure` | `azure` | `AZURE_SPEECH_KEY`, `AZURE_SPEECH_REGION` | auto-detect up to 4 languages; voice `hi-IN-SwaraNeural` (`te-IN-ShrutiNeural` for Telugu) |
| **Deepgram** | `deepgram` | – | `DEEPGRAM_API_KEY` | nova-3 multilingual (Hindi-English mix; no Telugu) |
| **ElevenLabs** | – | `elevenlabs` | `ELEVENLABS_API_KEY` | eleven_flash_v2_5, stock voice |

`VOICE_LANGUAGE` (default `hi-IN`) is the language the bot speaks; `VOICE_STT_MODEL`, `VOICE_TTS_MODEL`
and `VOICE_TTS_VOICE` override the defaults. A missing key stops start-up with the variable to set.
Suggested comparison: say the same 5 sentences (Hindi, Telugu, Hinglish, numbers, "haan ji") with each
`VOICE_STT`, and note what was heard (it is logged as `heard=...`).

| Piece | What it does |
| --- | --- |
| `ChatServiceLLM` | Adapter that makes `ChatService` look like a LiveKit LLM. Sends only the latest utterance: the chat service keeps the real history. No retries, and the turn is shielded from interruptions so a "yes" is never lost or sent twice |
| `voice/providers.py` | Builds the STT/TTS chosen by `VOICE_STT` / `VOICE_TTS` |
| `voice/speech_text.py` | `to_speech()` turns "- 20 x Milk = Rs 1080.00" into "20 Milk, 1080 rupees"; `normalize_spoken_reply()` maps short spoken answers ("haan ji", "theek hai", "हाँ जी", "అవును", "nahi") to yes/no, only while an order is waiting |
| `preemptive_generation=False` | The bot never starts answering before the caller has finished |
| `VOICE_MODEL` | Optional faster model for calls only (Sonnet or Haiku); text channels keep `CHATBOT_MODEL` |

Still to do for production: look the retailer up from the caller's phone number (now `VOICE_RETAILER_ID`),
voice-specific reply instructions in the agent (short sentences, numbers in words), and latency tuning.

## How it is built

| File | What it does |
| --- | --- |
| `app/main.py` | FastAPI app: `POST /chat`, `DELETE /sessions/{tenant}/{channel}/{retailer}`, `GET /health`, test page |
| `app/chat_service.py` | One turn: load session, handle YES/NO for a pending order, run agent, save session |
| `app/agent.py` | Pydantic AI agent: instructions and 5 tools; `place_order` has `requires_approval=True` |
| `app/ofbiz_client.py` | `LiveOfbizClient` (REST) and `MockOfbizClient` (sample data) |
| `app/session_store.py` | Message history in Redis or memory, 24 h TTL, safe history trimming |
| `app/demo_model.py` | Offline keyword "model" so the demo runs without an API key |
| `tests/test_chat.py` | Offline tests: order + confirm, cancel, change of mind, tenant isolation, date validation |

Design points shown in the code:

- **Confirm before write:** `place_order` pauses (Pydantic AI deferred tools). The confirmation text and
  total are computed from OFBiz prices, not written by the model.
- **Idempotency:** the tool call id is the idempotency key, so a double "yes" cannot create two orders.
- **Tenant isolation:** tenant and retailer come from the request context (`ChatDeps`), never from tool
  arguments, so the model cannot ask for another retailer's data.
- **Validation:** quantities must be 1 to 1000 and delivery dates cannot be in the past; invalid calls go
  back to the model to fix before the user is asked to confirm.
- **Limits:** at most 8 model requests per turn; OFBiz errors return to the model as data so it can explain.

## Not production-ready yet

- `tenant_id` / `retailer_id` are taken from the request body. In production they must come from a verified
  identity (WhatsApp sender phone lookup or app JWT).
- No auth on `/chat`, no rate limiting, no WhatsApp webhook signature check yet.
- Live `place_order` is not implemented; the OFBiz password is sent as a query parameter because that is
  how the current REST module works. Move to token auth (`getAuthToken`) when wiring production.
