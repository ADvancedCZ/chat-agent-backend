# =============================================================================
# app/services/persistence.py — SQLite Session Persistence
# =============================================================================
# Java analogy: A JDBC-based DAO / Repository with raw SQL (no ORM like
# Hibernate). Uses Python's built-in sqlite3 module — zero dependencies.
#
# Schema design:
#   sessions table    — one row per conversation session (like a JPA @Entity)
#   chat_turns table  — child rows with FK to sessions (like @OneToMany)
#
# Key Python concepts:
#   - sqlite3.connect()       ≈ DriverManager.getConnection()
#   - conn.execute(sql, args) ≈ PreparedStatement with positional params (?)
#   - conn.executescript()    ≈ executing a multi-statement SQL string
#   - conn.row_factory        ≈ RowMapper / ResultSetExtractor (maps rows to dicts)
#   - with conn:              ≈ try-with-resources (auto-commit on success,
#                              auto-rollback on exception)
#   - Path(db_path).parent.mkdir(parents=True, exist_ok=True)
#                              ≈ Files.createDirectories(path.getParent())
# =============================================================================

import logging
import sqlite3
from pathlib import Path

from app.models.domain import ChatTurn, Session

logger = logging.getLogger(__name__)

# DDL for table creation — executed once on startup.
# IF NOT EXISTS = idempotent, safe to run every time.
# FOREIGN KEY ... ON DELETE CASCADE ≈ JPA @OnDelete(action = CASCADE)
# PRAGMA journal_mode=WAL ≈ Write-Ahead Logging for better concurrent reads
# PRAGMA foreign_keys=ON ≈ enable FK enforcement (SQLite disables by default!)
SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    model TEXT NOT NULL,
    created_at TEXT NOT NULL,
    total_tokens INTEGER NOT NULL DEFAULT 0,
    summary_prefix TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS chat_turns (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    request TEXT NOT NULL,
    response TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    tokens_used INTEGER NOT NULL DEFAULT 0
);
"""


class PersistenceStore:
    """SQLite-backed persistence layer for sessions.

    Java analogy: A @Repository class using JdbcTemplate. Each method opens
    a connection, executes SQL, and closes the connection (via 'with' context
    manager — like try-with-resources ensuring auto-close).
    """

    def __init__(self, db_path: str):
        """Open (or create) the SQLite database file at db_path.

        Creates parent directories if needed (e.g., ./data/ may not exist).
        Then runs the DDL schema to ensure tables exist.
        """
        self.db_path = db_path
        # Ensure the parent directory exists (like Files.createDirectories)
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._init_db()
        logger.info("persistence initialized: db=%s", db_path)

    def _init_db(self):
        """Execute DDL statements to create tables if they don't exist.
        Also enables WAL mode for better read concurrency."""
        with sqlite3.connect(self.db_path) as conn:
            conn.executescript(SCHEMA)        # run multiple SQL statements
            conn.execute("PRAGMA journal_mode=WAL")      # Write-Ahead Logging
            conn.execute("PRAGMA foreign_keys=ON")       # enforce FK constraints

    def save_session(self, session: Session) -> None:
        """Persist a session and all its chat turns in a single transaction.

        Uses INSERT OR REPLACE (≈ UPSERT / MERGE). Deletes old turns first,
        then re-inserts the current turns — a simple "sync" pattern rather
        than tracking individual turn changes.

        Java analogy: @Transactional method — all writes succeed or fail as a unit.
        The 'with' statement provides the transaction boundary.
        """
        with sqlite3.connect(self.db_path) as conn:
            # Upsert the session row (INSERT OR REPLACE = ON CONFLICT REPLACE)
            conn.execute(
                "INSERT OR REPLACE INTO sessions "
                "(id, name, model, created_at, total_tokens, summary_prefix) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (session.id, session.name, session.model,
                 session.created_at.isoformat(), session.total_tokens, session.summary_prefix),
            )
            # Delete all existing turns for this session, then re-insert.
            # Simpler than diff-based incremental updates for a small dataset.
            conn.execute("DELETE FROM chat_turns WHERE session_id=?", (session.id,))
            for turn in session.history:
                conn.execute(
                    "INSERT INTO chat_turns "
                    "(session_id, request, response, timestamp, tokens_used) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (session.id, turn.request, turn.response,
                     turn.timestamp.isoformat(), turn.tokens_used),
                )
        logger.debug("saved session: id=%s turns=%d", session.id, len(session.history))

    def load_session(self, session_id: str) -> Session | None:
        """Load a single session with all its turns from SQLite.

        Returns None if the session ID doesn't exist in the database.
        Uses sqlite3.Row as a row factory for dict-like column access by name.
        """
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row  # rows become dict-like objects
            row = conn.execute(
                "SELECT * FROM sessions WHERE id=?", (session_id,)
            ).fetchone()

            if not row:
                return None

            # Reconstruct the Session object from the row.
            # The dataclass constructor maps column names to field names.
            session = Session(
                id=row["id"],
                name=row["name"],
                model=row["model"],
                created_at=row["created_at"],  # ISO string, dataclass stores as-is
                total_tokens=row["total_tokens"],
                summary_prefix=row["summary_prefix"],
            )

            # Load child turns, ordered by insertion order (id ASC)
            turns = conn.execute(
                "SELECT * FROM chat_turns WHERE session_id=? ORDER BY id",
                (session_id,)
            ).fetchall()

            for t in turns:
                session.history.append(ChatTurn(
                    request=t["request"],
                    response=t["response"],
                    timestamp=t["timestamp"],
                    tokens_used=t["tokens_used"],
                ))

        return session

    def load_all_sessions(self) -> list[Session]:
        """Load ALL sessions from the database at startup.

        Returns an empty list if the database is new or empty.
        Silently skips any corrupted sessions (the load_session call could
        return None, but shouldn't in practice since we just read the IDs).
        """
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute("SELECT id FROM sessions ORDER BY created_at").fetchall()
            sessions = []
            for row in rows:
                s = self.load_session(row["id"])
                if s:
                    sessions.append(s)
            return sessions

    def delete_session(self, session_id: str) -> bool:
        """Delete a session from the database.
        ON DELETE CASCADE automatically removes child chat_turns rows.

        Returns True if a row was deleted, False if the ID didn't exist.
        """
        with sqlite3.connect(self.db_path) as conn:
            cur = conn.execute("DELETE FROM sessions WHERE id=?", (session_id,))
            return cur.rowcount > 0  # number of affected rows (like JDBC executeUpdate return)
