import uuid
from datetime import datetime

from app.config import MAX_CONTEXT_TOKENS
from app.models.domain import ChatTurn, Session


class SessionManager:
    """In-memory session store with context window management."""

    def __init__(self):
        self.sessions: dict[str, Session] = {}

    def create_session(self, model: str) -> Session:
        """Create a new empty session."""
        session_id = str(uuid.uuid4())
        session = Session(id=session_id, model=model)
        self.sessions[session_id] = session
        return session

    def get_session(self, session_id: str) -> Session | None:
        """Retrieve a session by ID."""
        return self.sessions.get(session_id)

    def list_sessions(self) -> list[Session]:
        """Return all sessions sorted by creation time (newest first)."""
        return sorted(
            self.sessions.values(),
            key=lambda s: s.created_at,
            reverse=True,
        )

    def add_turn(
        self, session_id: str, request: str, response: str, tokens_used: int
    ) -> None:
        """Append a chat turn to the session history."""
        session = self.sessions[session_id]
        turn = ChatTurn(
            request=request,
            response=response,
            timestamp=datetime.now(),
            tokens_used=tokens_used,
        )
        session.history.append(turn)
        session.total_tokens += tokens_used

    def build_messages(
        self, session_id: str
    ) -> tuple[list[dict], int]:
        """Build the Anthropic messages array from session history.

        Trims oldest turns if total exceeds MAX_CONTEXT_TOKENS.

        Returns:
            (messages, current_token_count)
        """
        session = self.sessions[session_id]
        history = session.history

        # Estimate tokens for all turns
        turns_with_tokens = []
        for turn in history:
            tokens = self._estimate_tokens(turn.request) + self._estimate_tokens(
                turn.response
            )
            turns_with_tokens.append((turn, tokens))

        total = sum(t for _, t in turns_with_tokens)

        # Trim oldest turns until under budget
        start_idx = 0
        while total > MAX_CONTEXT_TOKENS and start_idx < len(turns_with_tokens):
            total -= turns_with_tokens[start_idx][1]
            start_idx += 1

        # Build messages array
        messages = []
        for turn, _ in turns_with_tokens[start_idx:]:
            messages.append({"role": "user", "content": turn.request})
            messages.append({"role": "assistant", "content": turn.response})

        return messages, total

    @staticmethod
    def _estimate_tokens(text: str) -> int:
        """Simple token estimation: ~4 chars per token."""
        return max(1, len(text) // 4)


# Global singleton
session_manager = SessionManager()
