# =============================================================================
# app/models/schemas.py — API Request/Response Schemas
# =============================================================================
# Java analogy: These are like Spring's @RequestBody and @ResponseBody DTOs
# with Jakarta Bean Validation annotations (@NotNull, @Size, etc.).
#
# Pydantic BaseModel:
#   - Like a Java record + validation annotations combined
#   - Fields have type hints (Python's equivalent of Java generics)
#   - Field() adds validation constraints (like @Size, @NotNull)
#   - str | None is Python's Optional<String> (null-safe union type)
#   - FastAPI auto-generates JSON Schema / OpenAPI docs from these models
# =============================================================================

from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    """Incoming chat request body (POST /chat, POST /chat/stream).

    Fields are deserialized and validated from JSON automatically by FastAPI.
    If validation fails (e.g., text exceeds 50000 chars), FastAPI returns
    HTTP 422 with a detailed error — no manual validation code needed.
    """
    session_id: str | None = None              # Optional — null means "create new session"
    text: str = Field(..., max_length=50000)   # Required (the ... means "no default")
    model: str | None = None                   # Optional model override (defaults to deepseek-v4-pro)
    system: str | None = None                  # Optional system prompt override per-request


class TokenUsage(BaseModel):
    """Token usage statistics returned with every response.
    Java analogy: A simple metrics DTO."""
    used: int   # estimated tokens consumed so far in this session
    max: int    # token budget (70% of model's context window)


class ChatResponse(BaseModel):
    """Response body for non-streaming chat requests (POST /chat)."""
    session_id: str
    session_name: str
    response: str          # the LLM's complete reply
    token_usage: TokenUsage


class SessionSummary(BaseModel):
    """Lightweight session listing entry (used in GET /sessions).
    Only returns id, name, and creation time — not the full history."""
    id: str
    name: str
    created_at: str        # ISO 8601 datetime string (serialized from datetime)


class ChatTurnSchema(BaseModel):
    """Serialized form of a single chat turn for API responses."""
    request: str
    response: str
    timestamp: str         # ISO 8601 string
    tokens_used: int


class SessionDetail(BaseModel):
    """Full session detail (used in GET /sessions/{id}). Includes history."""
    id: str
    name: str
    model: str
    created_at: str
    history: list[ChatTurnSchema]   # ordered list of all turns
    token_usage: TokenUsage


class ModelInfo(BaseModel):
    """Simple model descriptor for the GET /models list."""
    id: str
    name: str
