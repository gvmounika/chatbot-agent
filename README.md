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
