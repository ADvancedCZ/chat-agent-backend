import json
from typing import Generator

import anthropic

from app.config import DEEPSEEK_API_KEY, DEEPSEEK_API_BASE_URL, SYSTEM_PROMPT

# Single shared client instance for connection pooling
_client = anthropic.Anthropic(
    api_key=DEEPSEEK_API_KEY,
    base_url=DEEPSEEK_API_BASE_URL,
)


def chat(messages: list[dict], model: str, system: str = SYSTEM_PROMPT) -> str:
    """Send a non-streaming chat request and return the response text."""
    message = _client.messages.create(
        model=model,
        max_tokens=1000,
        system=system,
        messages=messages,
    )
    return message.content[0].text


def chat_stream(
    messages: list[dict], model: str, system: str = SYSTEM_PROMPT
) -> Generator[str, None, None]:
    """Stream chat response, yielding text chunks as they arrive."""
    with _client.messages.stream(
        model=model,
        max_tokens=1000,
        system=system,
        messages=messages,
    ) as stream:
        for text in stream.text_stream:
            yield text


def generate_session_name(first_message: str) -> str:
    """Generate a short session name based on the first user message."""
    prompt = (
        "Generate a short name (3-6 words) for a chat session that starts with "
        "the following message. Output ONLY the name, nothing else.\n\n"
        f'Message: "{first_message}"'
    )
    response = _client.messages.create(
        model="deepseek-chat",
        max_tokens=30,
        messages=[{"role": "user", "content": prompt}],
    )
    return response.content[0].text.strip().strip('"')


def evaluate_topic_change(
    current_name: str, recent_messages: list[dict]
) -> dict:
    """Evaluate if the conversation topic has shifted. Returns dict with
    'same_topic' (bool) and 'name' (str)."""
    system = (
        "You are a session naming assistant. Output ONLY valid JSON:\n"
        '{"same_topic": true/false, "name": "3-6 word session name"}\n'
        "Rules:\n"
        "- If same_topic is true, return the current name unchanged.\n"
        "- If same_topic is false, generate a new name for the shifted topic.\n"
        f'Current name: "{current_name}"'
    )

    # Only send last 3 messages for cost efficiency
    trimmed = recent_messages[-3:]

    response = _client.messages.create(
        model="deepseek-chat",
        max_tokens=50,
        system=system,
        messages=trimmed,
    )

    try:
        return json.loads(response.content[0].text)
    except (json.JSONDecodeError, IndexError):
        return {"same_topic": True, "name": current_name}
