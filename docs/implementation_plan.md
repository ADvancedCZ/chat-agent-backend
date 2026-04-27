# Chat Agent Backend — Implementation Plan

## Goal

Add session-based chat history so the LLM receives full conversation context, with automatic session naming, context window management, streaming responses, model selection, and token usage reporting.

---

## Project Structure

```
chat-agent-backend/
├── main.py                     # Entry point — app creation + router includes
├── app/
│   ├── __init__.py
│   ├── config.py               # Env vars, constants, model registry
│   ├── models/
│   │   ├── __init__.py
│   │   ├── domain.py           # Core domain classes (ChatTurn, Session)
│   │   └── schemas.py          # Pydantic request/response schemas
│   ├── services/
│   │   ├── __init__.py
│   │   ├── llm_client.py       # LLM interaction (chat + streaming + naming)
│   │   └── session_manager.py  # Session CRUD + context trimming + token tracking
│   └── routes/
│       ├── __init__.py
│       ├── chat.py             # POST /chat, POST /chat/stream (SSE)
│       ├── sessions.py         # GET /sessions, GET /sessions/{id}
│       └── models.py           # GET /models
├── docs/
├── .env
└── venv/
```

---

## Proposed Changes

### 1. Configuration — `app/config.py` [NEW]

- Load `.env` via `dotenv`
- Expose: `DEEPSEEK_API_KEY`, `DEEPSEEK_API_BASE_URL`
- Constants: `MAX_CONTEXT_TOKENS = 60000`, `SYSTEM_PROMPT`
- Model registry:
  ```python
  AVAILABLE_MODELS = [
      {"id": "deepseek-v4-pro", "name": "DeepSeek V4 Pro"},
      {"id": "deepseek-chat",   "name": "DeepSeek Chat"},
  ]
  DEFAULT_MODEL = "deepseek-v4-pro"
  ```

### 2. Domain Models — `app/models/domain.py` [NEW]

```python
class ChatTurn:
    request: str
    response: str
    timestamp: datetime
    tokens_used: int        # tokens consumed by this turn

class Session:
    id: str                 # UUID
    name: str               # LLM-assigned, mutable
    model: str              # model used for this session
    created_at: datetime
    history: list[ChatTurn]
    total_tokens: int       # running total across all turns
```

### 3. API Schemas — `app/models/schemas.py` [NEW]

```python
class ChatRequest(BaseModel):
    session_id: str | None = None
    text: str
    model: str | None = None      # override model per request

class ChatResponse(BaseModel):
    session_id: str
    session_name: str
    response: str
    token_usage: TokenUsage

class TokenUsage(BaseModel):
    used: int       # tokens used in current context
    max: int        # MAX_CONTEXT_TOKENS

class ModelInfo(BaseModel):
    id: str
    name: str
```

### 4. LLM Client — `app/services/llm_client.py` [NEW]

- Single shared `anthropic.Anthropic` client instance
- `chat(system_prompt, messages, model) -> str` — non-streaming call
- `chat_stream(system_prompt, messages, model) -> Generator` — yields text chunks via Anthropic streaming API, yields final `token_usage` metadata as last event
- `generate_session_name(first_message) -> str`
- `evaluate_topic_change(current_name, recent_messages) -> dict`

### 5. Session Manager — `app/services/session_manager.py` [NEW]

- `SessionManager` class with `sessions: dict[str, Session]`
  - `create_session(model) -> Session`
  - `get_session(session_id) -> Session | None`
  - `list_sessions() -> list[SessionSummary]`
  - `add_turn(session_id, request, response, tokens_used)`
  - `build_messages(session_id) -> tuple[list[dict], TokenUsage]` — returns messages + current token usage
- Token estimation: `len(text) // 4`
- Trimming: drop oldest turns until total ≤ `MAX_CONTEXT_TOKENS`

### 6. Routes

**`app/routes/chat.py` [NEW]**

- `POST /chat` — non-streaming (returns full `ChatResponse`)
- `POST /chat/stream` — SSE streaming endpoint:
  - Returns `text/event-stream` via `StreamingResponse`
  - SSE event types:
    ```
    event: token
    data: {"text": "partial text"}

    event: done
    data: {"session_id": "...", "session_name": "...", "token_usage": {"used": 12450, "max": 60000}}
    ```
  - Flow: get/create session → build messages → stream LLM → on complete: add turn, name session, send `done` event

**`app/routes/sessions.py` [NEW]**

- `GET /sessions` — list all sessions (id, name, created_at)
- `GET /sessions/{session_id}` — return full history + token_usage

**`app/routes/models.py` [NEW]**

- `GET /models` — returns list of `ModelInfo` from config

### 7. Entry Point — `main.py` [MODIFY]

- Create `FastAPI()` app with CORS middleware (for frontend dev server)
- Include routers from `app.routes`
- Health check `/`

---

## Session Naming Strategy

| Condition | Action |
|---|---|
| 1st message | Always generate name via LLM |
| Turn 2–5 | Evaluate topic change each turn |
| Turn 6+ | Evaluate only every 3rd turn |

**Topic evaluation prompt** (last 2–3 messages only):

```
You are a session naming assistant. Output ONLY valid JSON:
{"same_topic": true/false, "name": "3-6 word session name"}
Rules:
- If same_topic is true, return the current name unchanged.
- If same_topic is false, generate a new name for the shifted topic.
Current name: "{name}"
```

---

## Context Window Management

| Parameter | Value | Rationale |
|---|---|---|
| `MAX_CONTEXT_TOKENS` | 60,000 | Reserves ~4K for system prompt + response |
| Token estimator | `len(text) // 4` | Simple, no extra dependency |
| Trim strategy | Drop oldest turns | FIFO from front of history |
| Token tracking | Per-turn + running total | Enables real-time usage reporting to frontend |

---

## Notes

> [!IMPORTANT]
> **In-memory only** — sessions are lost on restart. Persistence can be added later.

> [!IMPORTANT]
> **CORS** — must be configured to allow `http://localhost:5173` (Vite dev server).

> [!WARNING]
> **DeepSeek API balance** — your key returned 402 last time. All LLM features require a funded key.

---

## Verification Plan

1. `uvicorn main:app --reload` — server starts without errors
2. `POST /chat {"text": "Hello"}` — returns `session_id`, `session_name`, `token_usage`
3. `POST /chat/stream` — SSE stream delivers tokens, ends with `done` event
4. `GET /models` — returns model list
5. `POST /chat {"text": "...", "model": "deepseek-chat"}` — uses specified model
6. `GET /sessions` — sessions listed
7. `GET /sessions/{id}` — full history + token usage returned
8. Context trim — many long messages, verify trimming + correct token_usage
