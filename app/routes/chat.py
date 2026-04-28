# =============================================================================
# app/routes/chat.py — Chat Endpoints
# =============================================================================
# Java analogy: A Spring @RestController with @PostMapping methods. FastAPI
# route functions are like controller handler methods, with parameters
# automatically extracted from the request body, path, query, or DI container.
#
# FastAPI magic:
#   - @router.post("/chat")        ≈ @PostMapping("/chat")
#   - Request body (ChatRequest)   ≈ @RequestBody ChatRequest body
#   - BackgroundTasks              ≈ @Async or CompletableFuture.runAsync()
#   - Depends(rate_limiter)        ≈ a HandlerInterceptor or WebFilter
#   - StreamingResponse            ≈ ResponseEntity<StreamingResponseBody>
#   - HTTPException(status, msg)   ≈ throw new ResponseStatusException(...)
#
# SSE (Server-Sent Events) protocol:
#   Each event is: "event: <name>\ndata: <json>\n\n" (double newline as delimiter).
#   Java analogy: Spring's SseEmitter / Flux<ServerSentEvent>.
#   The client listens with an EventSource in JavaScript:
#     eventSource.addEventListener('token', e => append(e.data.text))
#     eventSource.addEventListener('done',  e => finish(e.data))
#     eventSource.addEventListener('error', e => showError(e.data.error))
# =============================================================================

import json
import logging

from anthropic import APIStatusError
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from fastapi.responses import StreamingResponse

from app.config import DEFAULT_MODEL, MAX_RESPONSE_TOKENS, SYSTEM_PROMPT
from app.models.schemas import ChatRequest, ChatResponse, TokenUsage
from app.services import llm_client
from app.services.rate_limiter import rate_limiter
from app.services.session_manager import session_manager

logger = logging.getLogger(__name__)
# APIRouter ≈ a Spring @Controller — groups related endpoints under a common path
router = APIRouter()


# =========================================================================
# Session Naming Strategy
# =========================================================================
# This helper runs AFTER the response is sent (via BackgroundTasks).
# It does NOT block the user's chat experience.
#
# Naming frequency:
#   Turn 1:     Always generate a name from the first message.
#   Turns 3, 6, 9, ...: Check if the topic has shifted; rename if so.
#   Turns 2, 4, 5, 7, 8, ...: Skip — no LLM call (saves API cost).
#
# This frequency was chosen because:
#   - Turn 1 sets the initial topic — always name it.
#   - Turns 2-5 are often follow-ups on the same topic (skipping most saves
#     4 API calls for a short conversation that never changes topic).
#   - Every 3rd turn thereafter catches topic drift without being excessive.



# =========================================================================
# POST /chat — Non-Streaming (synchronous, returns full response at once)
# =========================================================================
# Java analogy: @PostMapping("/chat") returning ResponseEntity<ChatResponse>

@router.post("/chat", response_model=ChatResponse)
def chat(request: ChatRequest, background_tasks: BackgroundTasks,
         _: None = Depends(rate_limiter)):
    """Non-streaming chat endpoint — send a message, get the full response.

    Parameters (injected by FastAPI — like Spring MVC parameter binding):
        request:          ChatRequest body (validated by Pydantic, like @Valid @RequestBody)
        background_tasks: FastAPI DI — tasks run after the response is sent
                          (like @Async with deferred execution)
        _:                The rate limiter dependency — runs before the handler body.
                          Named '_' by convention to indicate "unused in code".

    Response model: ChatResponse (auto-serialized to JSON by FastAPI).
    """
    model = request.model or DEFAULT_MODEL  # None coalescing — like Optional.orElse()
    logger.info("chat: session_id=%s model=%s text_len=%d",
                request.session_id, model, len(request.text))

    # Step 1: Resolve or create the session
    if request.session_id:
        session = session_manager.get_session(request.session_id)
        if not session:
            raise HTTPException(status_code=404, detail="Session not found")
    else:
        session = session_manager.create_session(model)

    # Step 2: Trim history if over budget, then build context-aware messages
    session_manager.trim_history_if_needed(session.id)
    messages, current_tokens, max_budget = session_manager.build_messages(session.id)
    messages.append({"role": "user", "content": request.text})

    # Step 3: Compute dynamic max_tokens — use remaining budget, capped by env config
    # max(a, b) = Math.max(a, b); min(a, b) = Math.min(a, b)
    remaining_budget = max(max_budget - current_tokens, 100)  # never 0
    response_max_tokens = min(remaining_budget, MAX_RESPONSE_TOKENS)

    # Step 4: Resolve system prompt — per-request override or global default
    system_prompt = request.system or SYSTEM_PROMPT  # or ≈ Optional.orElse()

    # Step 5: Call the LLM with error handling
    try:
        response_text = llm_client.chat(messages, model,
                                        system=system_prompt,
                                        max_tokens=response_max_tokens)
    except APIStatusError as e:
        # Anthropic SDK typed errors — translate to HTTP 502 (Bad Gateway)
        # like catching RestClientException and returning ResponseEntity.status(502)
        logger.error("LLM API error: status=%d message=%s", e.status_code, e.message)
        raise HTTPException(status_code=502, detail=f"LLM API error: {e.message}")
    except Exception as e:
        logger.error("LLM call failed", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error")

    # Step 6: Estimate tokens and persist the turn
    # _estimate_tokens is static but accessed via instance for simplicity
    turn_tokens = (session_manager._estimate_tokens(request.text) +
                   session_manager._estimate_tokens(response_text))
    session_manager.add_turn(session.id, request.text, response_text, turn_tokens)

    # Step 7: Schedule session naming as a background task (non-blocking)
    # Java analogy: CompletableFuture.runAsync(() -> sessionManager.updateNaming(...))
    background_tasks.add_task(session_manager.update_naming, session.id)

    # Step 8: Return the response with token usage stats
    # FastAPI auto-serializes the ChatResponse Pydantic model to JSON.
    return ChatResponse(
        session_id=session.id,
        session_name=session.name,
        response=response_text,
        token_usage=TokenUsage(
            used=current_tokens + turn_tokens,
            max=max_budget,
        ),
    )


# =========================================================================
# POST /chat/stream — SSE Streaming (tokens arrive in real time)
# =========================================================================
# Java analogy: @PostMapping returning SseEmitter or Flux<ServerSentEvent>.
# The inner generator function (event_stream) is like a lazy publisher that
# yields each SSE event as it becomes available.

@router.post("/chat/stream")
def chat_stream(request: ChatRequest, background_tasks: BackgroundTasks,
                _: None = Depends(rate_limiter)):
    """SSE streaming chat endpoint — tokens are sent as they're generated.

    The response uses Server-Sent Events (text/event-stream) so the frontend
    can render the LLM's output character-by-character, like ChatGPT's typing
    effect. This is critical for perceived responsiveness — the user sees
    the first token in ~200ms instead of waiting 5+ seconds for the full
    response.
    """
    model = request.model or DEFAULT_MODEL
    logger.info("chat_stream: session_id=%s model=%s text_len=%d",
                request.session_id, model, len(request.text))

    # Resolve or create session
    if request.session_id:
        session = session_manager.get_session(request.session_id)
        if not session:
            raise HTTPException(status_code=404, detail="Session not found")
    else:
        session = session_manager.create_session(model)

    session_id = session.id

    # Trim + build context
    session_manager.trim_history_if_needed(session_id)
    messages, current_tokens, max_budget = session_manager.build_messages(session_id)
    messages.append({"role": "user", "content": request.text})

    # Dynamic max_tokens
    remaining_budget = max(max_budget - current_tokens, 100)
    response_max_tokens = min(remaining_budget, MAX_RESPONSE_TOKENS)

    system_prompt = request.system or SYSTEM_PROMPT

    # =====================================================================
    # Generator function — produces the SSE stream lazily
    # =====================================================================
    # Java analogy: This is equivalent to an Iterator<String> or a
    # Publisher<String> that the framework subscribes to.
    #
    # 'yield' suspends the function and emits a value to the caller.
    # The function resumes where it left off when the next value is requested.
    # Think of it as a coroutine — like a thread that pauses at each token.
    def event_stream():
        full_response = []

        try:
            # Phase 1: Stream tokens one at a time.
            # Each chunk is a small text fragment (could be a word, a
            # punctuation mark, or even a single character).
            for chunk in llm_client.chat_stream(messages, model,
                                                system=system_prompt,
                                                max_tokens=response_max_tokens):
                full_response.append(chunk)  # accumulate for later token estimation
                data = json.dumps({"text": chunk})  # serialize to JSON string
                # SSE format: "event: token\ndata: <json>\n\n"
                # The \n\n double-newline is the SSE event delimiter.
                yield f"event: token\ndata: {data}\n\n"

        except APIStatusError as e:
            # If the API fails mid-stream, send an SSE error event so the
            # frontend can show a message rather than leaving the user hanging.
            logger.error("LLM API error in stream: status=%d message=%s",
                         e.status_code, e.message)
            yield f'event: error\ndata: {{"error": "LLM API error: {e.message}"}}\n\n'
            return  # stop the generator (≈ return from a void method)

        except Exception as e:
            logger.error("LLM stream failed", exc_info=True)
            yield f'event: error\ndata: {{"error": "Internal server error"}}\n\n'
            return

        # Phase 2: Streaming complete — finalize the turn.
        # Join all chunks into the full response text.
        # "".join(list) ≈ String.join("", list) in Java (concatenate with no delimiter).
        response_text = "".join(full_response)

        # Estimate and persist tokens for this turn
        turn_tokens = (session_manager._estimate_tokens(request.text) +
                       session_manager._estimate_tokens(response_text))
        session_manager.add_turn(session_id, request.text, response_text, turn_tokens)

        # Phase 3: Send the 'done' event with session metadata.
        # The frontend uses this to update session name, token bar, etc.
        session = session_manager.get_session(session_id)
        done_data = json.dumps({
            "session_id": session_id,
            "session_name": session.name,
            "token_usage": {
                "used": current_tokens + turn_tokens,
                "max": max_budget,
            },
        })
        yield f"event: done\ndata: {done_data}\n\n"

    # Schedule naming AFTER the stream completes.
    # BackgroundTasks in streaming endpoints run after the stream generator
    # is exhausted — exactly when we want to name/rename.
    background_tasks.add_task(session_manager.update_naming, session_id)

    # Return the SSE stream.
    # Java analogy: ResponseEntity.ok()
    #                     .contentType(MediaType.TEXT_EVENT_STREAM)
    #                     .cacheControl(CacheControl.noCache())
    #                     .body(new SseEmitter(...))
    return StreamingResponse(
        event_stream(),                          # the generator that produces events
        media_type="text/event-stream",          # MIME type for SSE
        headers={
            "Cache-Control": "no-cache",         # prevent proxy caching
            "Connection": "keep-alive",          # keep TCP connection open
        },
    )
