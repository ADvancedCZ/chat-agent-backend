# =============================================================================
# app/services/session_manager.py — Session & Context Window Management
# =============================================================================
# Java analogy: A @Service class with a ConcurrentHashMap as an in-memory
# data store. This is the central state manager for all active conversations.
#
# Responsibilities:
#   1. Session CRUD — create, get, list, delete sessions (like a DAO)
#   2. Context window management — when the conversation grows too large
#      for the model's token limit, trim the oldest turns and compress
#      them into a summary (like a ring buffer with compression)
#   3. Message building — convert the session's ChatTurn list into the
#      Anthropic API's alternating user/assistant message format
#
# Data structure:
#   self.sessions: dict[str, Session]
#   A plain Python dict (≈ HashMap<String, Session>) keyed by UUID4 string.
#   NOT thread-safe — sufficient for development; for production, swap to
#   a database (already supported via the optional PersistenceStore).
#
# Python concepts:
#   - dict: new HashMap<>() { put(k, v); get(k); }
#   - sorted(iterable, key=...) ≈ stream.sorted(Comparator.comparing(...))
#   - s[offset:offset+limit] ≈ list.subList(offset, offset+limit)
#   - dataclass field access (session.name) ≈ getter, no set/get prefix needed
# =============================================================================

import logging
import uuid
from datetime import datetime

from app.config import get_model_limit, PERSISTENCE_ENABLED, SQLITE_DB_PATH
from app.models.domain import ChatTurn, Session
from app.services import llm_client

logger = logging.getLogger(__name__)


class SessionManager:
    """In-memory session store with dynamic context window management.

    Java analogy: Think of this as a @Service bean that stores Session
    objects in a HashMap. On startup, optionally loads persisted sessions
    from SQLite. The context trimming + summarization logic is like a
    Guava EvictingQueue with a compaction callback.
    """

    def __init__(self):
        """Constructor — like a Java no-arg constructor or @PostConstruct.

        self.sessions: dict[str, Session] = {}
            A Python dict literal (like new HashMap<>()). The type annotation
            helps the IDE and type checker but isn't enforced at runtime.
        """
        self.sessions: dict[str, Session] = {}
        self._store = None  # persistence store reference (lazy-loaded if enabled)

        # If persistence is enabled, load saved sessions from SQLite into memory.
        # This is idempotent — reload on restart from durable storage.
        if PERSISTENCE_ENABLED:
            # Lazy import to avoid loading sqlite3 module when not needed.
            # Java analogy: @ConditionalOnProperty with lazy bean instantiation.
            from app.services.persistence import PersistenceStore
            self._store = PersistenceStore(SQLITE_DB_PATH)
            for s in self._store.load_all_sessions():
                self.sessions[s.id] = s
            logger.info("loaded %d sessions from persistence", len(self.sessions))

    # =========================================================================
    # Session CRUD (like a DAO / Repository)
    # =========================================================================

    def create_session(self, model: str) -> Session:
        """Create a new empty session with a unique UUID4 id.

        Java analogy: repository.save(new Session(UUID.randomUUID(), model))
        Python's uuid.uuid4() ≈ UUID.randomUUID() in Java.
        """
        session_id = str(uuid.uuid4())
        session = Session(id=session_id, model=model)
        self.sessions[session_id] = session
        logger.info("session created: id=%s model=%s", session_id, model)

        # Write-through to SQLite if persistence is enabled
        if self._store:
            self._store.save_session(session)
        return session

    def get_session(self, session_id: str) -> Session | None:
        """Look up a session by ID. Returns None if not found.

        Java analogy: map.get(key) — returns null if absent.
        Python: dict.get(key) returns None if absent (or a custom default).
        Session | None ≈ Optional<Session> (nullable return type).
        """
        return self.sessions.get(session_id)

    def list_sessions(self, offset: int = 0, limit: int = 50) -> list[Session]:
        """Return a paginated slice of sessions, newest first.

        Java analogy:
            sessions.values().stream()
                .sorted(Comparator.comparing(Session::getCreatedAt).reversed())
                .skip(offset).limit(limit).toList()

        Python's sorted() is like Stream.sorted(); the 'key' parameter is
        like Comparator.comparing(); 'reverse=True' reverses order.
        list[offset:offset+limit] is Python's slice syntax —
        like List.subList(offset, offset+limit) but returns a new list.
        """
        sorted_sessions = sorted(
            self.sessions.values(),
            key=lambda s: s.created_at,  # lambda ≈ method reference / inline comparator
            reverse=True,
        )
        return sorted_sessions[offset:offset + limit]

    def delete_session(self, session_id: str) -> bool:
        """Remove a session from memory and persistent storage.

        Returns True if the session existed and was deleted.
        Returns False if the session was not found.
        """
        if session_id not in self.sessions:
            return False
        del self.sessions[session_id]  # del ≈ map.remove(key)
        if self._store:
            self._store.delete_session(session_id)
        logger.info("session deleted: id=%s", session_id)
        return True

    def add_turn(
        self, session_id: str, request: str, response: str, tokens_used: int
    ) -> None:
        """Append a chat turn (request + response pair) to session history.

        Called after each LLM response completes. Persists the updated
        session to SQLite if persistence is enabled.

        Java analogy: session.getHistory().add(new ChatTurn(request, response))
        with a running counter update on session.totalTokens.
        """
        session = self.sessions[session_id]
        turn = ChatTurn(
            request=request,
            response=response,
            timestamp=datetime.now(),  # ≈ Instant.now() / LocalDateTime.now()
            tokens_used=tokens_used,
        )
        session.history.append(turn)  # like List.add()
        session.total_tokens += tokens_used

        if self._store:
            self._store.save_session(session)

    def update_naming(self, session_id: str) -> None:
        """Run naming strategy for a session. Designed to be called via
        BackgroundTasks from the routes — handles LLM calls to generate or
        update the session name based on conversation turns.

        Java analogy: A @Service method called asynchronously to handle
        side-effects of a primary transaction.
        """
        session = self.get_session(session_id)
        if not session:
            return

        turn_count = len(session.history)
        original_name = session.name

        if turn_count == 1:
            # Always name on first message
            session.name = llm_client.generate_session_name(
                session.history[0].request
            )
        elif turn_count >= 3 and turn_count % 3 == 0:
            # Every 3rd turn: check if the topic has changed
            # Build recent messages list for topic evaluation
            recent = []
            for turn in session.history[-3:]:
                recent.append({"role": "user", "content": turn.request})
                recent.append({"role": "assistant", "content": turn.response})

            result = llm_client.evaluate_topic_change(session.name, recent)
            if not result.get("same_topic", True):
                session.name = result.get("name", session.name)

        # If the name was updated, persist the change
        if session.name != original_name and self._store:
            self._store.save_session(session)

    # =========================================================================
    # Context Window Management
    # =========================================================================
    # The model has a finite context window (e.g., 1M tokens for deepseek-v4-pro).
    # We reserve 30% of that window for the LLM's response (budget = max_tokens * 0.7).
    # When accumulated history exceeds the budget, we drop the OLDEST turns
    # and summarize them into session.summary_prefix — a rolling summary that
    # preserves key context while freeing token space.
    #
    # This is like a FIFO eviction policy with a compaction step:
    #   overflow → compress old entries → append to summary → drop originals

    def trim_history_if_needed(self, session_id: str) -> bool:
        """Check if the session's token estimate exceeds its budget.
        If so, remove the oldest turns, summarize them, and append to
        session.summary_prefix.

        This is a MUTATING operation — it modifies session.history and
        session.summary_prefix in place. Always call this BEFORE
        build_messages() so the messages array reflects the trimmed state.

        Returns True if trimming occurred (and thus session was saved to
        persistence if enabled).
        """
        session = self.sessions[session_id]

        # Compute the token budget for this session's model.
        # int() is a cast, not a boxed type — Python ints are arbitrary precision.
        limit = get_model_limit(session.model)
        budget = int(limit * 0.7)

        # Estimate current token usage: summary prefix + all history turns.
        # _estimate_tokens uses a rough heuristic (len(text) // 4).
        prefix_tokens = self._estimate_tokens(session.summary_prefix)

        turns_with_tokens = []
        for turn in session.history:
            tokens = self._estimate_tokens(turn.request) + self._estimate_tokens(turn.response)
            turns_with_tokens.append((turn, tokens))  # tuple ≈ Pair<Turn, Integer>

        total = prefix_tokens + sum(t for _, t in turns_with_tokens)
        # sum(t for _, t in ...) ≈ stream.mapToInt(Pair::getValue).sum()

        # Greedily drop oldest turns until we're under budget.
        # oldest = index 0, newest = index -1 (last element).
        dropped_turns = []
        start_idx = 0
        while total > budget and start_idx < len(turns_with_tokens):
            dropped_turns.append(turns_with_tokens[start_idx][0])  # the ChatTurn
            total -= turns_with_tokens[start_idx][1]               # its token count
            start_idx += 1

        if not dropped_turns:
            return False  # no trimming needed

        logger.info(
            "trimming history: session_id=%s dropped=%d remaining=%d budget=%d",
            session_id, len(dropped_turns),
            len(session.history) - len(dropped_turns), budget,
        )

        # Mutate session: keep only the non-dropped turns
        session.history = session.history[start_idx:]

        # Call the cheaper LLM to summarize what was dropped
        new_summary = llm_client.summarize_history(dropped_turns)

        # Append the new summary to any existing summary prefix
        if session.summary_prefix:
            session.summary_prefix += "\n... Later ...\n" + new_summary
        else:
            session.summary_prefix = new_summary

        # Persist the mutated session if persistence is enabled
        if self._store:
            self._store.save_session(session)

        return True

    def build_messages(
        self, session_id: str
    ) -> tuple[list[dict], int, int]:
        """Build the Anthropic-compatible messages array from session history.

        This is a READ-ONLY operation. It does NOT modify the session.
        Always call trim_history_if_needed() BEFORE calling this method.

        Returns a tuple (like a 3-element Pair/Triple):
            messages:       List of {"role": ..., "content": ...} dicts
            current_tokens: Estimated token count of the built messages
            max_budget:     The model's token budget (70% of context window)

        Message format for the Anthropic API:
            User and assistant messages must ALTERNATE. If we have a summary
            prefix, we send it as a user message followed by a dummy assistant
            acknowledgment to satisfy this constraint.
        """
        session = self.sessions[session_id]

        limit = get_model_limit(session.model)
        budget = int(limit * 0.7)

        # Compute current token estimate (read-only, no mutation)
        prefix_tokens = self._estimate_tokens(session.summary_prefix)
        total = prefix_tokens + sum(
            self._estimate_tokens(t.request) + self._estimate_tokens(t.response)
            for t in session.history
        )

        messages = []

        # If there's a summary prefix (compressed older context), prepend it.
        # The Anthropic API requires alternating user/assistant roles, so we
        # pair the summary with a dummy assistant acknowledgment.
        if session.summary_prefix:
            messages.append({
                "role": "user",
                "content": f"Previous conversation summary:\n{session.summary_prefix}"
            })
            messages.append({
                "role": "assistant",
                "content": "I understand. I will keep this previous context in mind."
            })

        # Append the active history turns as alternating user/assistant pairs
        for turn in session.history:
            messages.append({"role": "user", "content": turn.request})
            messages.append({"role": "assistant", "content": turn.response})

        return messages, total, budget

    @staticmethod
    def _estimate_tokens(text: str) -> int:
        """Estimate token count from character length.
        Uses a rough heuristic: ~4 characters per token.

        @staticmethod ≈ Java static method — no 'self' reference needed.
        This is a pure utility function with no access to instance state.
        Python convention: prefix with _ to indicate private/package-private.

        Returns 0 for empty/None-ish text, at least 1 otherwise.
        """
        return max(1, len(text) // 4) if text else 0
        # len(text) ≈ text.length() in Java
        # // is integer division (like / in Java for ints, discards remainder)
        # max(a, b) ≈ Math.max(a, b)


# =========================================================================
# Module-level singleton (like a Spring @Service singleton bean)
# =========================================================================
# Python modules are singletons by nature — they're imported once and cached.
# Creating the instance here means all importers share the same SessionManager.
# Java analogy: @Bean annotated method in a @Configuration class.
session_manager = SessionManager()
