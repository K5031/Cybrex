import json
import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from kayden.support.user_files import CONTINUITY_PATH


class ContinuityStore:
    """Active transcript, bounded memory, and historical-summary archive."""

    def __init__(self, path=None):
        self.path = Path(path or CONTINUITY_PATH).expanduser()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    @contextmanager
    def _connect(self):
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute("PRAGMA foreign_keys = ON")
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def _initialize(self):
        # executescript() implicitly commits, so keep the schema and legacy
        # migration inside one explicit transaction instead.
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            for statement in (
                "CREATE TABLE IF NOT EXISTS messages ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, "
                "role TEXT NOT NULL CHECK (role IN ('user', 'assistant')), "
                "content TEXT NOT NULL, "
                "created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, "
                "historical_summary_id INTEGER REFERENCES historical_summaries(id))",
                "CREATE TABLE IF NOT EXISTS memories ("
                "key TEXT PRIMARY KEY, value TEXT NOT NULL, "
                "created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, "
                "updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)",
                "CREATE TABLE IF NOT EXISTS context_state ("
                "id INTEGER PRIMARY KEY CHECK (id = 1), "
                "summary TEXT NOT NULL DEFAULT '', "
                "through_message_id INTEGER NOT NULL DEFAULT 0)",
                "CREATE TABLE IF NOT EXISTS memory_state ("
                "id INTEGER PRIMARY KEY CHECK (id = 1), "
                "document TEXT NOT NULL DEFAULT '', "
                "migrated_legacy INTEGER NOT NULL DEFAULT 0)",
                "CREATE TABLE IF NOT EXISTS historical_summaries ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, "
                "from_message_id INTEGER NOT NULL, "
                "through_message_id INTEGER NOT NULL UNIQUE, "
                "summary TEXT NOT NULL, "
                "created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, "
                "source_message_count INTEGER)",
                "CREATE VIRTUAL TABLE IF NOT EXISTS historical_summaries_fts "
                "USING fts5(summary, archive_id UNINDEXED, "
                "tokenize = 'porter unicode61')",
                "INSERT OR IGNORE INTO context_state (id) VALUES (1)",
                "INSERT OR IGNORE INTO memory_state (id) VALUES (1)",
            ):
                connection.execute(statement)
            message_columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(messages)")
            }
            if "historical_summary_id" not in message_columns:
                connection.execute(
                    "ALTER TABLE messages ADD COLUMN historical_summary_id "
                    "INTEGER REFERENCES historical_summaries(id)"
                )
            summary_columns = {
                row["name"] for row in connection.execute(
                    "PRAGMA table_info(historical_summaries)"
                )
            }
            if "source_message_count" not in summary_columns:
                connection.execute(
                    "ALTER TABLE historical_summaries ADD COLUMN "
                    "source_message_count INTEGER"
                )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS messages_historical_summary_id "
                "ON messages(historical_summary_id, id)"
            )
            if connection.execute("PRAGMA user_version").fetchone()[0] < 1:
                # Older versions normally deleted these rows, but associate
                # any surviving originals without pretending gaps are restored.
                connection.execute(
                    "UPDATE messages SET historical_summary_id = ("
                    "SELECT h.id FROM historical_summaries AS h "
                    "WHERE messages.id BETWEEN h.from_message_id "
                    "AND h.through_message_id) "
                    "WHERE id <= (SELECT through_message_id FROM context_state "
                    "WHERE id = 1) AND historical_summary_id IS NULL"
                )
                connection.execute("PRAGMA user_version = 1")
            connection.execute("DROP TABLE IF EXISTS messages_fts")
            state = connection.execute(
                "SELECT document, migrated_legacy FROM memory_state WHERE id = 1"
            ).fetchone()
            if not state["migrated_legacy"]:
                legacy = connection.execute(
                    "SELECT key, value FROM memories ORDER BY key"
                ).fetchall()
                additions = [f"- {row['key']}: {row['value']}" for row in legacy]
                document = state["document"].strip()
                if additions:
                    document = "\n".join(filter(None, [document, *additions]))
                connection.execute(
                    "UPDATE memory_state SET document = ?, migrated_legacy = 1 "
                    "WHERE id = 1",
                    (document,),
                )
                connection.execute("DELETE FROM memories")

    def add_message(self, role: str, content: str) -> int:
        if role not in {"user", "assistant"}:
            raise ValueError("role must be user or assistant")
        if not isinstance(content, str):
            raise TypeError("content must be a string")
        with self._connect() as connection:
            cursor = connection.execute(
                "INSERT INTO messages (role, content) VALUES (?, ?)",
                (role, content),
            )
        return cursor.lastrowid

    def messages_after(self, message_id: int = 0) -> list[dict]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT id, role, content, created_at FROM messages "
                "WHERE id > ? ORDER BY id",
                (message_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def recent_messages(self, limit: int = 50) -> list[dict]:
        limit = max(1, min(int(limit), 200))
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT id, role, content, created_at FROM ("
                "SELECT id, role, content, created_at FROM messages "
                "WHERE id > (SELECT through_message_id FROM context_state "
                "WHERE id = 1) ORDER BY id DESC LIMIT ?) ORDER BY id",
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    def context_state(self) -> tuple[str, int]:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT summary, through_message_id FROM context_state WHERE id = 1"
            ).fetchone()
        return row["summary"], row["through_message_id"]

    def commit_context_state(
        self,
        expected_through_message_id: int,
        summary: str,
        memory_document: str,
        historical_summary: str,
        through_message_id: int,
        selected_messages: list[dict],
    ) -> bool:
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            rows = connection.execute(
                "SELECT id, role, content FROM messages "
                "WHERE id > ? AND id <= ? AND historical_summary_id IS NULL "
                "ORDER BY id",
                (expected_through_message_id, through_message_id),
            ).fetchall()
            if (
                not rows
                or rows[-1]["id"] != through_message_id
                or [(row["role"], row["content"]) for row in rows]
                != [(item["role"], item["content"]) for item in selected_messages]
            ):
                return False
            cursor = connection.execute(
                "UPDATE context_state SET summary = ?, through_message_id = ? "
                "WHERE id = 1 AND through_message_id = ?",
                (summary, through_message_id, expected_through_message_id),
            )
            if cursor.rowcount == 1:
                archive = connection.execute(
                    "INSERT INTO historical_summaries "
                    "(from_message_id, through_message_id, summary, "
                    "source_message_count) VALUES (?, ?, ?, ?)",
                    (
                        rows[0]["id"],
                        through_message_id,
                        historical_summary,
                        len(rows),
                    ),
                )
                connection.execute(
                    "UPDATE messages SET historical_summary_id = ? "
                    "WHERE id > ? AND id <= ? AND historical_summary_id IS NULL",
                    (archive.lastrowid, expected_through_message_id,
                     through_message_id),
                )
                connection.execute(
                    "INSERT INTO historical_summaries_fts "
                    "(summary, archive_id) VALUES (?, ?)",
                    (historical_summary, archive.lastrowid),
                )
                connection.execute(
                    "UPDATE memory_state SET document = ? WHERE id = 1",
                    (memory_document,),
                )
        return cursor.rowcount == 1

    def historical_summaries(self) -> list[dict]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT id, from_message_id, through_message_id, summary, "
                "created_at, source_message_count FROM historical_summaries "
                "ORDER BY id"
            ).fetchall()
        return [dict(row) for row in rows]

    def search_history(self, query: str, limit: int = 3) -> list[dict]:
        if not isinstance(query, str) or not query.strip():
            raise ValueError("history query must be non-empty text")
        limit = max(1, min(int(limit), 20))
        tokens = []
        for token in re.findall(r"[^\W_]+", query.casefold(), re.UNICODE):
            if len(token) >= 2 and token not in tokens:
                tokens.append(token)
        if not tokens:
            return []
        match_query = " OR ".join(
            '"' + token.replace('"', '""') + '"' for token in tokens
        )
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT h.id, h.from_message_id, h.through_message_id, "
                "h.summary, h.created_at, h.source_message_count, "
                "(SELECT COUNT(*) FROM messages AS m WHERE "
                "m.historical_summary_id = h.id) AS available_count "
                "FROM historical_summaries_fts "
                "JOIN historical_summaries AS h "
                "ON h.id = CAST(historical_summaries_fts.archive_id AS INTEGER) "
                "WHERE historical_summaries_fts MATCH ? "
                "ORDER BY bm25(historical_summaries_fts), h.id DESC LIMIT ?",
                (match_query, limit),
            ).fetchall()
        return [dict(row) for row in rows]

    def delete_history_segment(self, summary_id: int) -> bool:
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "DELETE FROM messages WHERE historical_summary_id = ?",
                (summary_id,),
            )
            connection.execute(
                "DELETE FROM historical_summaries_fts WHERE archive_id = ?",
                (str(summary_id),),
            )
            deleted = connection.execute(
                "DELETE FROM historical_summaries WHERE id = ?", (summary_id,)
            )
        return deleted.rowcount == 1

    def read_history_messages(
        self, summary_id: int, cursor: str | None = None,
        limit: int = 10, max_characters: int = 8000,
    ) -> str:
        """Return one size-bounded JSON page of exact archived message text."""
        if type(summary_id) is not int or summary_id < 1:
            raise ValueError("summary_id must be a positive integer")
        if type(limit) is not int or not 1 <= limit <= 50:
            raise ValueError("limit must be between 1 and 50")
        if type(max_characters) is not int or not 256 <= max_characters <= 16000:
            raise ValueError("max_characters must be between 256 and 16000")
        if cursor is None:
            start_id, start_offset = 0, 0
        else:
            match = re.fullmatch(r"([1-9][0-9]*):([0-9]+)", cursor)
            if not match:
                raise ValueError("invalid history cursor")
            start_id, start_offset = map(int, match.groups())

        def encoded(value):
            return json.dumps(value, ensure_ascii=False, separators=(",", ":"))

        with self._connect() as connection:
            summary = connection.execute(
                "SELECT source_message_count FROM historical_summaries "
                "WHERE id = ?", (summary_id,),
            ).fetchone()
            if summary is None:
                raise ValueError("historical summary not found")
            require_exact_cursor = False
            if cursor is not None:
                cursor_row = connection.execute(
                    "SELECT content FROM messages "
                    "WHERE id = ? AND historical_summary_id = ?",
                    (start_id, summary_id),
                ).fetchone()
                if cursor_row is None or start_offset > len(cursor_row["content"]):
                    raise ValueError("history cursor does not belong to this summary")
                if start_offset == len(cursor_row["content"]):
                    start_id += 1
                    start_offset = 0
                else:
                    require_exact_cursor = True
            available = connection.execute(
                "SELECT COUNT(*) FROM messages WHERE historical_summary_id = ?",
                (summary_id,),
            ).fetchone()[0]
            expected = summary["source_message_count"]
            availability = (
                "unavailable" if available == 0 else
                "complete" if expected is not None and available == expected else
                "partial"
            )
            rows = connection.execute(
                "SELECT id, role, created_at "
                "FROM messages WHERE historical_summary_id = ? AND id >= ? "
                "ORDER BY id LIMIT ?",
                (summary_id, start_id, limit + 1),
            ).fetchall()
            if require_exact_cursor and (not rows or rows[0]["id"] != start_id):
                raise ValueError("history cursor does not belong to this summary")
            result = {
                "summary_id": summary_id, "availability": availability,
                "messages": [], "next_cursor": None,
            }
            for index, row in enumerate(rows[:limit]):
                offset = start_offset if row["id"] == start_id else 0
                content = connection.execute(
                    "SELECT content FROM messages WHERE id = ?", (row["id"],)
                ).fetchone()["content"]
                size = len(content)
                if offset > size:
                    raise ValueError("history cursor is past the message end")
                remaining = size - offset
                piece = content[offset:offset + max_characters]
                more_rows = index + 1 < len(rows)
                low, high = 0, len(piece)
                best = None
                while low <= high:
                    take = (low + high) // 2
                    item = {
                        "id": row["id"], "role": row["role"],
                        "created_at": row["created_at"],
                        "content": piece[:take], "offset": offset,
                        "complete": offset + take == size,
                    }
                    next_cursor = (
                        f"{row['id']}:{offset + take}"
                        if offset + take < size or more_rows else None
                    )
                    candidate = {**result, "messages": [*result["messages"], item],
                                 "next_cursor": next_cursor}
                    if len(encoded(candidate)) <= max_characters:
                        best = candidate
                        low = take + 1
                    else:
                        high = take - 1
                if best is None or (remaining and not best["messages"][-1]["content"]):
                    if not result["messages"]:
                        raise ValueError("max_characters cannot fit message metadata")
                    break
                result = best
                if not result["messages"][-1]["complete"]:
                    break
            return encoded(result)

    def memory_document(self) -> str:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT document FROM memory_state WHERE id = 1"
            ).fetchone()
        return row["document"]

    def set_memory_document(self, document: str) -> None:
        with self._connect() as connection:
            connection.execute(
                "UPDATE memory_state SET document = ? WHERE id = 1",
                (document.strip(),),
            )

    @staticmethod
    def _normalized_memory_line(line: str) -> str:
        line = line.strip()
        if line.startswith(("- ", "* ")):
            line = line[2:].strip()
        return " ".join(line.split()).casefold()

    def append_memory(self, content: str) -> bool:
        content = " ".join(content.split())
        if not content:
            raise ValueError("memory content must not be empty")
        normalized = self._normalized_memory_line(content)
        with self._connect() as connection:
            row = connection.execute(
                "SELECT document FROM memory_state WHERE id = 1"
            ).fetchone()
            document = row["document"].strip()
            if any(
                self._normalized_memory_line(line) == normalized
                for line in document.splitlines()
            ):
                return False
            updated = "\n".join(filter(None, [document, f"- {content}"]))
            connection.execute(
                "UPDATE memory_state SET document = ? WHERE id = 1",
                (updated,),
            )
        return True

    def forget_memory(self, content: str, prefix: bool = False) -> bool:
        target = self._normalized_memory_line(content)
        if not target:
            raise ValueError("memory content must not be empty")
        with self._connect() as connection:
            row = connection.execute(
                "SELECT document FROM memory_state WHERE id = 1"
            ).fetchone()
            lines = row["document"].splitlines()
            kept = []
            removed = False
            for line in lines:
                normalized = self._normalized_memory_line(line)
                matches = normalized == target or (
                    prefix and normalized.startswith(target + ":")
                )
                if matches:
                    removed = True
                else:
                    kept.append(line)
            if removed:
                connection.execute(
                    "UPDATE memory_state SET document = ? WHERE id = 1",
                    ("\n".join(kept).strip(),),
                )
        return removed
