# Chat Agent Backend — Implementation Plan

## Goal

Add session-based chat history so the LLM receives full conversation context, with automatic session naming, dynamic max context window management, history summarization, streaming responses, model selection, and token usage reporting.

---

## Project Structure

```
chat-agent-backend/
├── main.py                     # Entry point — app creation + router includes
├── app/
│   ├── __init__.py
│   ├── config.py               # Env vars, constants, model registry (UPDATED)
│   ├── models/
│   │   ├── __init__.py
│   │   ├── domain.py           # Core domain classes (Session summary prefix added)
│   │   └── schemas.py          # Pydantic request/response schemas
│   ├── services/
│   │   ├── __init__.py
│   │   ├── llm_client.py       # LLM interaction + summarization logic (UPDATED)
│   │   └── session_manager.py  # Session CRUD + context trimming/summarization (UPDATED)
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

### 1. Configuration — `app/config.py` [UPDATE]

- Add `max_tokens` limits to model registry.
- Remove static `MAX_CONTEXT_TOKENS`.
- Expose: `DEEPSEEK_API_KEY`, `DEEPSEEK_API_BASE_URL`
- Model registry:
  ```python
  AVAILABLE_MODELS = [
      {"id": "deepseek-v4-pro", "name": "DeepSeek V4 Pro", "max_tokens": 1000000},
      {"id": "deepseek-chat",   "name": "DeepSeek Chat",   "max_tokens": 64000},
  ]
  DEFAULT_MODEL = "deepseek-v4-pro"
  ```

### 2. Domain Models — `app/models/domain.py` [UPDATE]

```python
class ChatTurn:
    request: str
    response: str
    timestamp: datetime
    tokens_used: int

class Session:
    id: str                 
    name: str               
    model: str              
    created_at: datetime
    history: list[ChatTurn]
    total_tokens: int       
    summary_prefix: str = "" # Stores summarized context of dropped older turns
```

### 3. API Schemas — `app/models/schemas.py` 

```python
class ChatRequest(BaseModel):
    session_id: str | None = None
    text: str
    model: str | None = None

class TokenUsage(BaseModel):
    used: int       # tokens used in current context
    max: int        # dynamic model limit * 0.7

# ... [Other Schemas Remain Unchanged] ...
```

### 4. LLM Client — `app/services/llm_client.py` [UPDATE]

- `chat(system_prompt, messages, model) -> str`
- `chat_stream(system_prompt, messages, model) -> Generator`
- `generate_session_name(first_message) -> str`
- `evaluate_topic_change(current_name, recent_messages) -> dict`
- **[NEW]** `summarize_history(turns: list[ChatTurn]) -> str` — takes dropped turns and outputs a concise context summary.

### 5. Session Manager — `app/services/session_manager.py` [UPDATE]

- `SessionManager` class with `sessions: dict[str, Session]`
  - `build_messages(session_id) -> tuple[list[dict], TokenUsage]` — returns messages + current token usage
- Token estimation: `len(text) // 4`
- Trimming & Summarization logic (New):
  1. Dynamically target `budget = int(model.max_tokens * 0.7)`.
  2. If the estimated history tokens > `budget`:
    - Identify oldest `ChatTurn`s that must be dropped to fit within budget constraint.
    - Summarize the dropped turns: `new_summary = llm_client.summarize_history(dropped_turns)`
    - Append to `session.summary_prefix`: `session.summary_prefix += "\n" + new_summary`
    - Remove the dropped turns from `session.history`.
  3. When outputting `messages`:
    - System prompt remains standard.
    - If `summary_prefix` exists, prepend `{"role": "user", "content": f"Previous context:\n{session.summary_prefix}"}`.
    - Append remaining history `ChatTurn`s.

### 6. Routes [UPDATE]

Ensure `app/routes/chat.py` and `app/routes/sessions.py` utilize the dynamic model limits effectively when passing `TokenUsage` parameters to `ChatResponse` and tracking the context size.

---

## Context Window Management

| Parameter | Value | Rationale |
|---|---|---|
| Limit Budget | `model.max_tokens * 0.7` | Reserve 30% overhead for expected LLM response to avoid truncation. |
| Token estimator | `len(text) // 4` | Simple, no extra dependency |
| Trim strategy | Summarization | Instead of pure FIFO deletion, compress dropped turns into a context summary. |
| Token tracking | Per-turn + running total | Real-time usage reporting to frontend |

---

## Verification Plan

1. Verify limit detection bounds correctly match `model.max_tokens * 0.7` dynamic limits.
2. Verify frontend ContextIndicator auto-adjusts based on the returned dynamic `TokenUsage.max` metric (The existing SSE stream already does this!).
3. Verify that once `total_tokens` > `budget`, the `summary_prefix` correctly accrues and `session.history` drops items.
