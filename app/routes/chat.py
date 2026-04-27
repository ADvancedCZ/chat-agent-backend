import json

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

from app.config import DEFAULT_MODEL, MAX_CONTEXT_TOKENS
from app.models.schemas import ChatRequest, ChatResponse, TokenUsage
from app.services import llm_client
from app.services.session_manager import session_manager

router = APIRouter()


def _update_session_name(session_id: str) -> None:
    """Update session name based on the naming strategy."""
    session = session_manager.get_session(session_id)
    if not session:
        return

    turn_count = len(session.history)

    if turn_count == 1:
        # First message — always generate name
        session.name = llm_client.generate_session_name(
            session.history[0].request
        )
    elif turn_count <= 5 or turn_count % 3 == 0:
        # Turns 2-5: every turn; Turn 6+: every 3rd turn
        recent = []
        for turn in session.history[-3:]:
            recent.append({"role": "user", "content": turn.request})
            recent.append({"role": "assistant", "content": turn.response})

        result = llm_client.evaluate_topic_change(session.name, recent)
        if not result.get("same_topic", True):
            session.name = result.get("name", session.name)


@router.post("/chat", response_model=ChatResponse)
def chat(request: ChatRequest):
    """Non-streaming chat endpoint."""
    model = request.model or DEFAULT_MODEL

    # Get or create session
    if request.session_id:
        session = session_manager.get_session(request.session_id)
        if not session:
            raise HTTPException(status_code=404, detail="Session not found")
    else:
        session = session_manager.create_session(model)

    # Build context-aware messages
    messages, current_tokens = session_manager.build_messages(session.id)
    messages.append({"role": "user", "content": request.text})

    # Call LLM
    response_text = llm_client.chat(messages, model)

    # Calculate tokens for this turn
    turn_tokens = session_manager._estimate_tokens(
        request.text
    ) + session_manager._estimate_tokens(response_text)

    # Persist the turn
    session_manager.add_turn(session.id, request.text, response_text, turn_tokens)

    # Update session name
    try:
        _update_session_name(session.id)
    except Exception:
        pass  # Don't fail the chat if naming fails

    return ChatResponse(
        session_id=session.id,
        session_name=session.name,
        response=response_text,
        token_usage=TokenUsage(
            used=current_tokens + turn_tokens,
            max=MAX_CONTEXT_TOKENS,
        ),
    )


@router.post("/chat/stream")
def chat_stream(request: ChatRequest):
    """SSE streaming chat endpoint."""
    model = request.model or DEFAULT_MODEL

    # Get or create session
    if request.session_id:
        session = session_manager.get_session(request.session_id)
        if not session:
            raise HTTPException(status_code=404, detail="Session not found")
    else:
        session = session_manager.create_session(model)

    session_id = session.id

    # Build context-aware messages
    messages, current_tokens = session_manager.build_messages(session_id)
    messages.append({"role": "user", "content": request.text})

    def event_stream():
        full_response = []

        # Stream tokens
        for chunk in llm_client.chat_stream(messages, model):
            full_response.append(chunk)
            data = json.dumps({"text": chunk})
            yield f"event: token\ndata: {data}\n\n"

        # Finalize
        response_text = "".join(full_response)
        turn_tokens = session_manager._estimate_tokens(
            request.text
        ) + session_manager._estimate_tokens(response_text)

        session_manager.add_turn(
            session_id, request.text, response_text, turn_tokens
        )

        # Update session name
        try:
            _update_session_name(session_id)
        except Exception:
            pass

        session = session_manager.get_session(session_id)
        done_data = json.dumps(
            {
                "session_id": session_id,
                "session_name": session.name,
                "token_usage": {
                    "used": current_tokens + turn_tokens,
                    "max": MAX_CONTEXT_TOKENS,
                },
            }
        )
        yield f"event: done\ndata: {done_data}\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
        },
    )
