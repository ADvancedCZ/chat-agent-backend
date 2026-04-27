import uuid
from datetime import datetime

from app.config import get_model_limit
from app.models.domain import ChatTurn, Session
from app.services import llm_client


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
    ) -> tuple[list[dict], int, int]:
        """Build the Anthropic messages array from session history.

        Trims oldest turns into a summary prefix if total exceeds 
        the budget (70% of the selected model's max limit).

        Returns:
            (messages, current_token_count, max_budget)
        """
        session = self.sessions[session_id]
        
        limit = get_model_limit(session.model)
        budget = int(limit * 0.7)
        
        # Estimate prefix tokens
        prefix_tokens = self._estimate_tokens(session.summary_prefix)
        
        history = session.history
        turns_with_tokens = []
        for turn in history:
            tokens = self._estimate_tokens(turn.request) + self._estimate_tokens(
                turn.response
            )
            turns_with_tokens.append((turn, tokens))

        total = prefix_tokens + sum(t for _, t in turns_with_tokens)

        # Trim oldest turns if over budget
        dropped_turns = []
        start_idx = 0
        while total > budget and start_idx < len(turns_with_tokens):
            dropped_turns.append(turns_with_tokens[start_idx][0])
            total -= turns_with_tokens[start_idx][1]
            start_idx += 1

        if dropped_turns:
            # We must drop from session history immediately
            session.history = session.history[start_idx:]
            
            # Request llm to summarize dropped messages
            new_summary = llm_client.summarize_history(dropped_turns)
            
            if session.summary_prefix:
                session.summary_prefix += "\\n... Later ...\\n" + new_summary
            else:
                session.summary_prefix = new_summary
                
            # Recalculate total tokens exactly since prefix changed
            prefix_tokens = self._estimate_tokens(session.summary_prefix)
            total = prefix_tokens + sum(
                self._estimate_tokens(t.request) + self._estimate_tokens(t.response)
                for t in session.history
            )

        # Build messages array
        messages = []
        if session.summary_prefix:
            messages.append({
                "role": "user", 
                "content": f"Previous conversation summary:\\n{session.summary_prefix}"
            })
            # Add a mock assistant reply to maintain alternating roles (required by Anthropic API)
            messages.append({
                "role": "assistant", 
                "content": "I understand. I will keep this previous context in mind."
            })
            
        for turn in session.history:
            messages.append({"role": "user", "content": turn.request})
            messages.append({"role": "assistant", "content": turn.response})

        return messages, total, budget

    @staticmethod
    def _estimate_tokens(text: str) -> int:
        """Simple token estimation: ~4 chars per token."""
        return max(1, len(text) // 4) if text else 0


# Global singleton
session_manager = SessionManager()
