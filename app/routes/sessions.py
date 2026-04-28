# =============================================================================
# app/routes/sessions.py — Session CRUD Endpoints
# =============================================================================
# Java analogy: A Spring @RestController with @GetMapping, @DeleteMapping.
# These endpoints let the frontend list, view, and delete conversation sessions.
#
# FastAPI patterns:
#   - Query params (offset, limit) are auto-parsed and validated
#   - Path params ({session_id}) are extracted from the URL
#   - response_model declares the JSON Schema for OpenAPI docs + validation
#   - HTTPException(404) ≈ throw new ResponseStatusException(NOT_FOUND)
# =============================================================================

from fastapi import APIRouter, HTTPException, Query

from app.config import get_model_limit
from app.models.schemas import (
    ChatTurnSchema,
    SessionDetail,
    SessionSummary,
    TokenUsage,
)
from app.services.session_manager import session_manager

router = APIRouter()


@router.get("/sessions", response_model=list[SessionSummary])
def list_sessions(
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
):
    """List sessions with pagination, newest first.

    Java analogy: @GetMapping("/sessions")
        public List<SessionSummary> list(
            @RequestParam(defaultValue = "0") int offset,
            @RequestParam(defaultValue = "50") int limit)

    Query parameters:
        offset: Number of items to skip (0 = start from beginning).
                ge=0 means "greater than or equal to 0" (like @Min(0)).
        limit:  Max items to return (1–200).
                ge=1, le=200: between 1 and 200 inclusive (like @Min(1) @Max(200)).

    The response is a list of SessionSummary objects — lightweight, no history.
    Each datetime is serialized to ISO 8601 format (like Instant.toString()).
    """
    sessions = session_manager.list_sessions(offset=offset, limit=limit)
    return [
        SessionSummary(
            id=s.id,
            name=s.name,
            created_at=s.created_at.isoformat(),  # datetime → ISO 8601 string
        )
        for s in sessions
    ]
    # The list comprehension [expr for s in sessions] ≈
    #   sessions.stream().map(s -> new SessionSummary(...)).toList()


@router.get("/sessions/{session_id}", response_model=SessionDetail)
def get_session(session_id: str):
    """Get full session detail including complete chat history.

    Java analogy: @GetMapping("/sessions/{sessionId}")
        public SessionDetail get(@PathVariable String sessionId)

    Returns 404 if the session doesn't exist.
    Includes the full ordered history list and current token usage stats.
    """
    session = session_manager.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    # Map domain objects to API response schemas.
    # Domain objects (ChatTurn) are internal; schemas (ChatTurnSchema) are
    # the public API contract — like mapping Entity → DTO in Java.
    history = [
        ChatTurnSchema(
            request=turn.request,
            response=turn.response,
            timestamp=turn.timestamp.isoformat(),
            tokens_used=turn.tokens_used,
        )
        for turn in session.history
    ]

    # Compute the token budget for the response (70% of model's context window)
    budget = int(get_model_limit(session.model) * 0.7)

    return SessionDetail(
        id=session.id,
        name=session.name,
        model=session.model,
        created_at=session.created_at.isoformat(),
        history=history,
        token_usage=TokenUsage(
            used=session.total_tokens,
            max=budget,
        ),
    )


@router.delete("/sessions/{session_id}")
def delete_session(session_id: str):
    """Delete a session by ID.

    Java analogy: @DeleteMapping("/sessions/{sessionId}")
        public ResponseEntity<Map<String, String>> delete(@PathVariable String sessionId)

    Returns 404 if the session doesn't exist, or {"detail": "Session deleted"} on success.
    The dict literal {"detail": "..."} ≈ Map.of("detail", "...") in Java.
    """
    if not session_manager.delete_session(session_id):
        raise HTTPException(status_code=404, detail="Session not found")
    return {"detail": "Session deleted"}
