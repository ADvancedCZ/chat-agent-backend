from fastapi import APIRouter, HTTPException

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
def list_sessions():
    """List all sessions (id, name, created_at)."""
    sessions = session_manager.list_sessions()
    return [
        SessionSummary(
            id=s.id,
            name=s.name,
            created_at=s.created_at.isoformat(),
        )
        for s in sessions
    ]


@router.get("/sessions/{session_id}", response_model=SessionDetail)
def get_session(session_id: str):
    """Get full session details including history."""
    session = session_manager.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    history = [
        ChatTurnSchema(
            request=turn.request,
            response=turn.response,
            timestamp=turn.timestamp.isoformat(),
            tokens_used=turn.tokens_used,
        )
        for turn in session.history
    ]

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
