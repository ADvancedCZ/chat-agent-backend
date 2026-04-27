from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class ChatTurn:
    """A single request-response exchange in a session."""
    request: str
    response: str
    timestamp: datetime = field(default_factory=datetime.now)
    tokens_used: int = 0


@dataclass
class Session:
    """A conversation session containing a history of chat turns."""
    id: str
    name: str = "New Chat"
    model: str = "deepseek-v4-pro"
    created_at: datetime = field(default_factory=datetime.now)
    history: list[ChatTurn] = field(default_factory=list)
    total_tokens: int = 0
    summary_prefix: str = ""
