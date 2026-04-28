# =============================================================================
# app/services/llm_client.py — LLM Integration (DeepSeek via Anthropic SDK)
# =============================================================================
# Java analogy: This is a DAO / Repository / ServiceClient class that wraps an
# external REST API. Instead of using RestTemplate or WebClient, we use the
# Anthropic Python SDK configured to point at DeepSeek's Anthropic-compatible
# endpoint (like a custom baseUrl in Retrofit / FeignClient).
#
# DeepSeek supports the Anthropic Messages API format (role: user/assistant,
# system prompt as a separate parameter). We could have used DeepSeek's native
# OpenAI-compatible API, but the Anthropic SDK provides cleaner streaming
# and better error types.
#
# Key Python concepts for Java devs:
#   - Generator (yield)      ≈ lazy Java Iterator / Stream
#   - lambda                 ≈ anonymous function / method reference
#   - with statement         ≈ try-with-resources (auto-close)
#   - dict                   ≈ HashMap / Map
#   - list[dict]             ≈ List<Map<String, Object>>
# =============================================================================

import json
import logging
import time
from typing import Generator

import anthropic
# These are typed exception classes from the Anthropic SDK.
# Java analogy: HttpClientErrorException, RestClientException hierarchy.
from anthropic import APIStatusError, APITimeoutError, RateLimitError, APIConnectionError

from app.config import DEEPSEEK_API_KEY, DEEPSEEK_API_BASE_URL, LLM_TIMEOUT_SECONDS, SYSTEM_PROMPT

logger = logging.getLogger(__name__)

# =========================================================================
# Client Initialization
# =========================================================================
# Java analogy: Building an OkHttpClient / WebClient bean once and reusing it.
# The SDK manages connection pooling internally (like a connection pool in
# Apache HttpClient). We create ONE instance at module level (analogous to a
# Spring @Service singleton) and reuse it for all requests.
_client = anthropic.Anthropic(
    api_key=DEEPSEEK_API_KEY,           # like Bearer token auth header
    base_url=DEEPSEEK_API_BASE_URL,     # DeepSeek's Anthropic-compatible endpoint
    timeout=LLM_TIMEOUT_SECONDS,        # socket/read timeout in seconds
)

# Only retry these transient error types (not 4xx auth errors, not assertion errors).
# Java analogy: RetryTemplate.retryOn() with a specific exception filter.
RETRYABLE = (APITimeoutError, RateLimitError, APIConnectionError)


def _retry(func, max_retries: int = 3, base_delay: float = 1.0):
    """Retry a callable on transient failures with exponential backoff.

    Java analogy: Spring Retry's @Retryable annotation with exponential backoff.
    Retryable exceptions: timeout, rate-limit (429), connection dropped.
    Non-retryable: 4xx auth errors, 5xx server errors — those fail immediately.

    func: a zero-argument lambda/callable wrapping the actual API call.
    max_retries: total attempts before giving up.
    base_delay: seconds before first retry; doubles each attempt (1, 2, 4).
    """
    for attempt in range(max_retries):
        try:
            return func()
        except RETRYABLE as e:
            # Last attempt failed — propagate the exception to the caller
            if attempt == max_retries - 1:
                raise
            delay = base_delay * (2 ** attempt)
            logger.warning(
                "LLM call failed (attempt %d/%d): %s. Retrying in %.1fs...",
                attempt + 1, max_retries, e, delay,
            )
            time.sleep(delay)


# =========================================================================
# Core Chat Functions
# =========================================================================

def chat(
    messages: list[dict], model: str,
    system: str = SYSTEM_PROMPT, max_tokens: int = 1000,
) -> str:
    """Send a non-streaming chat request (blocking — wait for full response).

    Java analogy: RestTemplate.postForObject() — synchronous call, returns
    the complete result.

    Parameters:
        messages:   List of {"role": "user"|"assistant", "content": "..."} dicts.
                    Like List<Map<String,String>> in Java.
        model:      DeepSeek model ID string (e.g., "deepseek-v4-pro").
        system:     The system prompt — behavioral instructions for the LLM.
                    Sent separately from messages (Anthropic API convention).
        max_tokens: Maximum tokens the LLM may generate in its response.
                    Acts as a safety cap.

    Returns:
        The LLM's text response as a plain string.
    """
    logger.debug("chat: model=%s messages=%d max_tokens=%d", model, len(messages), max_tokens)

    # _retry() wraps the lambda, which captures all the parameters.
    # The lambda is lazily invoked inside _retry on each attempt.
    message = _retry(lambda: _client.messages.create(
        model=model,
        max_tokens=max_tokens,
        system=system,
        messages=messages,
    ))
    # Anthropic's response structure: content is a list of ContentBlock objects.
    # The first text block is the LLM's reply.
    # Java analogy: response.getContentBlocks().get(0).getText()
    return message.content[0].text


def chat_stream(
    messages: list[dict], model: str,
    system: str = SYSTEM_PROMPT, max_tokens: int = 1000,
) -> Generator[str, None, None]:
    """Stream chat response, yielding text chunks as they arrive.

    Java analogy: A lazy Iterator<String> or a Java Flow.Publisher<String>
    that emits tokens incrementally. The client receives each chunk via SSE
    (Server-Sent Events) and renders them character-by-character like typing.

    Generator[str, None, None] reads as:
        "yields strings, receives None via .send(), returns None on close"
    This is Python's equivalent of an Iterator that produces values.

    The 'with' statement on the stream context manager:
        Java analogy: try (var stream = client.messages.stream(...)) { ... }
        The stream is automatically closed when the block exits, even on error.
    """
    logger.debug("chat_stream: model=%s messages=%d max_tokens=%d", model, len(messages), max_tokens)

    # _retry wraps the stream creation. The 'with' block auto-closes it.
    with _retry(lambda: _client.messages.stream(
        model=model,
        max_tokens=max_tokens,
        system=system,
        messages=messages,
    )) as stream:
        # text_stream is an Iterable<String> — each item is a small text chunk
        for text in stream.text_stream:
            yield text  # like Java iterator's next() but suspends the function


# =========================================================================
# Auxiliary LLM Functions (use cheaper model to save costs)
# =========================================================================

def summarize_history(turns: list) -> str:
    """Summarize a list of ChatTurn objects to compress older context.

    When the conversation history exceeds the token budget, the oldest turns
    are removed from the active history and compressed into a short summary.
    This function calls deepseek-chat (cheaper model) to generate that summary.

    Java analogy: A compression step in a circular buffer / ring buffer that
    converts detailed log entries into a concise digest before eviction.

    If summarization fails (network error, API error), returns a fallback
    string rather than crashing — the user's conversation continues even if
    the summary is degraded.
    """
    if not turns:
        return ""

    # Build a text transcript from the dropped turns.
    # lines.append() is like List.add() in Java.
    lines = []
    for turn in turns:
        lines.append(f"User: {turn.request}")        # f-string = String.format()
        lines.append(f"Assistant: {turn.response}")

    history_text = "\n".join(lines)  # like String.join("\n", list) in Java
    prompt = (
        "You are an AI tasked with summarizing older parts of a conversation to save token space. "
        "Create a concise, detailed summary of the exchange below. Retain key facts, names, or preferences "
        "mentioned by the user.\n\n"
        f"Conversation:\n{history_text}"
    )

    try:
        response = _retry(lambda: _client.messages.create(
            model="deepseek-chat",  # cheaper model — summarization doesn't need the big one
            max_tokens=300,         # summary should be compact
            messages=[{"role": "user", "content": prompt}],
        ))
        return response.content[0].text.strip()  # .strip() trims whitespace like String.trim()
    except Exception:
        # Catch-all fallback — don't let summarization failures crash the chat.
        # Java analogy: catch (Exception e) { return fallback; }
        logger.warning("summarize_history failed", exc_info=True)
        return "(Summary generation failed, some context was dropped)"


def generate_session_name(first_message: str) -> str:
    """Generate a short 3-6 word title for a new chat session.

    Called once when a conversation starts (first user message).
    Uses deepseek-chat for cost efficiency.
    Falls back to "New Chat" on any error.
    """
    prompt = (
        "Generate a short name (3-6 words) for a chat session that starts with "
        "the following message. Output ONLY the name, nothing else.\n\n"
        f'Message: "{first_message}"'
    )
    try:
        response = _retry(lambda: _client.messages.create(
            model="deepseek-chat",
            max_tokens=30,
            messages=[{"role": "user", "content": prompt}],
        ))
        # Strip surrounding quotes the LLM might add, then whitespace
        return response.content[0].text.strip().strip('"')
    except Exception:
        logger.warning("generate_session_name failed", exc_info=True)
        return "New Chat"


def evaluate_topic_change(
    current_name: str, recent_messages: list[dict]
) -> dict:
    """Check if the conversation topic has shifted; return a new name if so.

    Called periodically during a conversation (every 3rd turn).
    Uses structured JSON output from the LLM for reliable parsing.
    Falls back to keeping the current name on any error.

    Java analogy: dict return ≈ returning a simple Map<String, Object> with
    keys "same_topic" (boolean) and "name" (String).
    """
    system = (
        "You are a session naming assistant. Output ONLY valid JSON:\n"
        '{"same_topic": true/false, "name": "3-6 word session name"}\n'
        "Rules:\n"
        "- If same_topic is true, return the current name unchanged.\n"
        "- If same_topic is false, generate a new name for the shifted topic.\n"
        f'Current name: "{current_name}"'
    )

    # Only send the last 3 messages to keep the API call cheap.
    # list[-3:] = "last 3 elements" (like subList(list.size()-3, list.size()) in Java)
    trimmed = recent_messages[-3:]

    try:
        response = _retry(lambda: _client.messages.create(
            model="deepseek-chat",
            max_tokens=50,
            system=system,
            messages=trimmed,
        ))
        # json.loads() ≈ Jackson ObjectMapper.readValue() — parses JSON string → dict
        return json.loads(response.content[0].text)
    except Exception:
        logger.warning("evaluate_topic_change failed", exc_info=True)
        # Default: topic hasn't changed, keep current name
        return {"same_topic": True, "name": current_name}


def check_api_health() -> bool:
    """Verify DeepSeek API connectivity and authentication.

    Java analogy: A health indicator bean that pings an external service.
    Uses the SDK's models.list() as a lightweight probe — it just needs a
    valid API key and a reachable endpoint.

    Returns True if the API is healthy, False otherwise.
    """
    try:
        _client.models.list()
        return True
    except Exception:
        logger.warning("DeepSeek API health check failed", exc_info=True)
        return False
