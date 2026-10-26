from pathlib import Path
import json
import sqlite3
import tempfile
import unittest
from types import SimpleNamespace

from kayden.protocols.memory_types import ConsolidationResult
from kayden.modules.continuity import Module as ContinuityMemory
from memory_contract import MemoryContractTests


class ContinuityMemoryTests(MemoryContractTests, unittest.TestCase):
    def setUp(self):
        self._temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self._temporary_directory.cleanup)
        self.memory = ContinuityMemory(
            database_path=Path(self._temporary_directory.name) / "contract.sqlite3"
        )

    def _tool(self, name):
        actions = self.memory._actions
        schema = next(item for item in actions.schemas() if item["function"]["name"] == name)
        return SimpleNamespace(
            invoke=lambda arguments: actions.execute(name, arguments),
            operation=lambda arguments: actions.operation(name, arguments),
            descriptor=lambda: schema,
        )

    def test_retrieves_explicit_text_memory_without_waiting_for_compaction(self):
        self.assertTrue(self.memory.remember_text("The user prefers concise replies."))
        self.assertFalse(self.memory.remember_text("The user prefers concise replies."))

        self.assertEqual(
            self.memory.view().long_term_memory,
            "- The user prefers concise replies.",
        )
        self.assertEqual(
            self.memory.recall("anything"),
            "[no matching historical summaries]",
        )

    def test_transcript_survives_a_new_memory_instance(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "continuity.sqlite3"
            first = ContinuityMemory(database_path=path)
            first.append([
                {"role": "user", "content": "My project is called Moonbeam"},
                {"role": "assistant", "content": "Got it"},
            ])

            second = ContinuityMemory(database_path=path)

            self.assertEqual(second.view().messages, [
                {"role": "user", "content": "My project is called Moonbeam"},
                {"role": "assistant", "content": "Got it"},
            ])

    def test_compaction_replaces_summary_and_memory_then_archives_covered_raw(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "continuity.sqlite3"
            memory = ContinuityMemory(database_path=path)
            memory.append([
                {"role": "user", "content": "The old codename is Moonbeam"},
                {"role": "assistant", "content": "I will retain that context"},
                {"role": "user", "content": "Now use SQLite"},
                {"role": "assistant", "content": "That removes startup work"},
            ])

            plan = memory.plan_compaction(2)
            result = ConsolidationResult(
                summary="- Switched the project to SQLite.",
                memory="- The project was once called Moonbeam.",
                historical_summary="The Moonbeam project context was retained.",
            )
            self.assertTrue(memory.commit_compaction(plan, result))

            self.assertEqual(memory.view().summary, result.summary)
            self.assertEqual(memory.memory_document(), result.memory)
            self.assertEqual(
                memory.backend.historical_summaries()[0]["summary"],
                result.historical_summary,
            )
            self.assertEqual(memory.view().messages, [
                {"role": "user", "content": "Now use SQLite"},
                {"role": "assistant", "content": "That removes startup work"},
            ])
            stored = memory.backend.messages_after(0)
            self.assertIn("The old codename is Moonbeam", {
                message["content"] for message in stored
            })
            page = json.loads(memory.read_history_messages(1))
            self.assertEqual(
                [message["content"] for message in page["messages"]],
                ["The old codename is Moonbeam", "I will retain that context"],
            )
            self.assertEqual(page["availability"], "complete")

    def test_archive_write_failure_rolls_back_every_compaction_change(self):
        self.memory.remember_text("Existing durable memory.")
        self.memory.append([
            {"role": "user", "content": "old message"},
            {"role": "assistant", "content": "old response"},
            {"role": "user", "content": "recent message"},
        ])
        plan = self.memory.plan_compaction(1)
        with sqlite3.connect(self.memory.backend.path) as connection:
            connection.execute(
                "CREATE TRIGGER reject_history BEFORE INSERT ON "
                "historical_summaries BEGIN SELECT RAISE(ABORT, "
                "'simulated archive failure'); END"
            )

        with self.assertRaises(sqlite3.IntegrityError):
            self.memory.commit_compaction(
                plan,
                ConsolidationResult(
                    "replacement summary",
                    "replacement memory",
                    "historical record",
                ),
            )

        view = self.memory.view()
        self.assertEqual(view.summary, "")
        self.assertEqual(
            view.long_term_memory, "- Existing durable memory."
        )
        self.assertEqual(len(view.messages), 3)
        self.assertEqual(self.memory.backend.historical_summaries(), [])

    def test_source_association_failure_rolls_back_summary_and_checkpoint(self):
        self.memory.append([
            {"role": "user", "content": "source"},
            {"role": "assistant", "content": "response"},
            {"role": "user", "content": "recent"},
        ])
        plan = self.memory.plan_compaction(1)
        with sqlite3.connect(self.memory.backend.path) as connection:
            connection.execute(
                "CREATE TRIGGER reject_association BEFORE UPDATE OF "
                "historical_summary_id ON messages BEGIN "
                "SELECT RAISE(ABORT, 'simulated association failure'); END"
            )
        with self.assertRaisesRegex(sqlite3.IntegrityError,
                                    "simulated association failure"):
            self.memory.commit_compaction(
                plan, ConsolidationResult("new", "new", "new"),
            )
        self.assertEqual(self.memory.backend.historical_summaries(), [])
        self.assertEqual(self.memory.view().summary, "")
        self.assertEqual([row["content"] for row in self.memory.recent()],
                         ["source", "response", "recent"])

    def test_retired_history_setting_is_accepted_and_new_archive_is_permanent(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "continuity.sqlite3"
            memory = ContinuityMemory(
                database_path=path,
                compacted_history_messages=200,
            )
            memory.append([
                {"role": "user", "content": "old searchable detail"},
                {"role": "assistant", "content": "old acknowledgement"},
                {"role": "user", "content": "recent question"},
                {"role": "assistant", "content": "recent answer"},
            ])
            plan = memory.plan_compaction(2)
            self.assertTrue(memory.commit_compaction(
                plan,
                ConsolidationResult(
                    "older summary",
                    "important memory",
                    "The user mentioned an old searchable detail.",
                ),
            ))

            self.assertIn("old searchable detail", {
                message["content"] for message in memory.backend.messages_after(0)
            })
            self.assertEqual(
                memory.recent(),
                [
                    {"role": "user", "content": "recent question"},
                    {"role": "assistant", "content": "recent answer"},
                ],
            )
            self.assertIn(
                "old searchable detail",
                memory.recall("searchable detail"),
            )

    def test_compaction_plan_does_not_consume_messages_appended_later(self):
        with tempfile.TemporaryDirectory() as directory:
            memory = ContinuityMemory(
                database_path=Path(directory) / "continuity.sqlite3"
            )
            memory.append([
                {"role": "user", "content": "one"},
                {"role": "assistant", "content": "two"},
                {"role": "user", "content": "three"},
                {"role": "assistant", "content": "four"},
            ])
            plan = memory.plan_compaction(2)
            memory.append([{"role": "user", "content": "arrived later"}])
            result = ConsolidationResult(
                "one and two", "durable state", "The first exchange occurred."
            )

            self.assertTrue(memory.commit_compaction(plan, result))
            self.assertEqual(memory.view().messages, [
                {"role": "user", "content": "three"},
                {"role": "assistant", "content": "four"},
                {"role": "user", "content": "arrived later"},
            ])
            self.assertFalse(memory.commit_compaction(
                plan,
                ConsolidationResult(
                    "stale overwrite", "lost state", "A stale historical entry."
                ),
            ))
            self.assertEqual(memory.memory_document(), "durable state")
            self.assertEqual(len(memory.backend.historical_summaries()), 1)

    def test_each_archive_entry_covers_only_its_new_compaction_segment(self):
        self.memory.append([
            {"role": "user", "content": "We chose SQLite for storage."},
            {"role": "assistant", "content": "That decision is recorded."},
            {"role": "user", "content": "Keep this exchange recent."},
        ])
        first = self.memory.plan_compaction(1)
        self.assertTrue(self.memory.commit_compaction(
            first,
            ConsolidationResult(
                "The project uses SQLite.",
                "- The project uses SQLite.",
                "The user and assistant chose SQLite for storage.",
            ),
        ))
        self.memory.append([
            {"role": "assistant", "content": "Still recent."},
            {"role": "user", "content": "Later we discussed encryption."},
        ])
        second = self.memory.plan_compaction(1)
        self.assertTrue(self.memory.commit_compaction(
            second,
            ConsolidationResult(
                "The project uses SQLite and encryption was discussed.",
                "- The project uses SQLite.",
                "The retained exchange was followed by an acknowledgement.",
            ),
        ))

        archive = self.memory.backend.historical_summaries()
        self.assertEqual(len(archive), 2)
        self.assertLess(
            archive[0]["through_message_id"], archive[1]["from_message_id"]
        )
        self.assertIn("SQLite", self.memory.recall("storage SQLite"))
        self.assertNotIn("encryption", archive[0]["summary"])

    def test_prepare_and_parse_consolidation_uses_three_bounded_text_outputs(self):
        plan = self.memory.plan_compaction(2)
        self.assertIsNone(plan)
        self.memory.remember_text("The user likes tea.")
        self.memory.append([
            {"role": "user", "content": "one"},
            {"role": "assistant", "content": "two"},
            {"role": "user", "content": "three"},
        ])
        plan = self.memory.plan_compaction(1)

        request = self.memory.prepare_compaction(plan, 4000, 2000, 1000)
        joined = "\n".join(message["content"] for message in request)
        self.assertIn("original text remains archived", joined)
        self.assertIn("Existing long-term memory", joined)
        self.assertIn("The user likes tea.", joined)
        self.assertIn("hard limit is 4000", joined)
        self.assertIn("hard limit is 2000", joined)
        self.assertIn("hard limit is 1000", joined)

        parsed = self.memory.parse_compaction(
            "<conversation_summary>Current work</conversation_summary>\n"
            "<long_term_memory>- The user likes tea.</long_term_memory>\n"
            "<historical_summary>The user discussed one and two."
            "</historical_summary>"
        )
        self.assertEqual(parsed.summary, "Current work")
        self.assertEqual(parsed.memory, "- The user likes tea.")
        self.assertEqual(
            parsed.historical_summary, "The user discussed one and two."
        )
        with self.assertRaisesRegex(ValueError, "missing consolidation"):
            self.memory.parse_compaction("just a summary")

    def test_migrates_existing_key_value_rows_into_text_once(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "continuity.sqlite3"
            with sqlite3.connect(path) as connection:
                connection.execute(
                    "CREATE TABLE memories ("
                    "key TEXT PRIMARY KEY, value TEXT NOT NULL, "
                    "created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, "
                    "updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)"
                )
                connection.execute(
                    "INSERT INTO memories (key, value) VALUES (?, ?)",
                    ("profile.university", "UCL"),
                )

            memory = ContinuityMemory(database_path=path)
            self.assertEqual(
                memory.memory_document(),
                "- profile.university: UCL",
            )
            reopened = ContinuityMemory(database_path=path)
            self.assertEqual(
                reopened.memory_document(),
                "- profile.university: UCL",
            )

    def test_text_memory_actions_add_list_and_forget_exact_lines(self):
        self.assertEqual(
            self._tool("remember").invoke({
                "content": "The user studies Computer Science."
            }),
            "Remembered.",
        )
        self.assertEqual(
            self._tool("list_memories").invoke({}),
            "- The user studies Computer Science.",
        )
        self.assertEqual(
            self._tool("forget_memory").invoke({
                "content": "The user studies Computer Science."
            }),
            "Removed from long-term memory; archived history remains.",
        )
        self.assertEqual(
            self._tool("list_memories").invoke({}),
            "[no durable memories]",
        )

    def test_search_history_action_queries_archived_summaries(self):
        self.memory.append([
            {"role": "user", "content": "We discussed cyberspace streams."},
            {"role": "assistant", "content": "It was an unusual idea."},
            {"role": "user", "content": "Keep this recent."},
        ])
        plan = self.memory.plan_compaction(1)
        self.assertTrue(self.memory.commit_compaction(
            plan,
            ConsolidationResult(
                "The user had an idea about cyberspace.",
                "",
                "The user described cyberspace as information streams.",
            ),
        ))

        result = self._tool("search_history").invoke({
            "query": "cyberspace streams",
            "limit": 3,
        })

        self.assertIn("information streams", result)
        self.assertIn("messages 1–2", result)

    def test_historical_recall_has_an_independent_total_size_limit(self):
        with tempfile.TemporaryDirectory() as directory:
            memory = ContinuityMemory(
                database_path=Path(directory) / "continuity.sqlite3",
                max_recall_characters=256,
            )
            memory.append([
                {"role": "user", "content": "archive topic"},
                {"role": "assistant", "content": "archive response"},
                {"role": "user", "content": "recent"},
            ])
            plan = memory.plan_compaction(1)
            self.assertTrue(memory.commit_compaction(
                plan,
                ConsolidationResult(
                    "archive topic was discussed",
                    "",
                    "archive " + ("detailed history " * 100),
                ),
            ))

            recalled = memory.recall("archive")

            self.assertLessEqual(len(recalled), 256)
            self.assertTrue(recalled.startswith("Historical summary 1"))

    def test_original_messages_page_in_order_without_exceeding_output_limit(self):
        original = ("Line one\n\"quoted\" \\ snowman ☃ " * 22
                    + "embedded\x00zero" +
                    "Line one\n\"quoted\" \\ snowman ☃ " * 23)
        self.memory.append([
            {"role": "user", "content": original},
            {"role": "assistant", "content": "acknowledged"},
            {"role": "user", "content": "still active"},
        ])
        plan = self.memory.plan_compaction(1)
        self.assertTrue(self.memory.commit_compaction(
            plan, ConsolidationResult("summary", "", "A quoted idea was discussed."),
        ))
        self.assertIn("originals: complete", self.memory.search_history("quoted"))
        cursor = None
        chunks = {1: "", 2: ""}
        seen = []
        for _ in range(100):
            page_text = self._tool("read_history_messages").invoke({
                "summary_id": 1, "cursor": cursor, "limit": 1,
                "max_characters": 256,
            } if cursor else {"summary_id": 1, "limit": 1,
                              "max_characters": 256})
            self.assertLessEqual(len(page_text), 256)
            page = json.loads(page_text)
            for message in page["messages"]:
                seen.append(message["id"])
                chunks[message["id"]] += message["content"]
            cursor = page["next_cursor"]
            if cursor is None:
                break
        else:
            self.fail("pagination did not finish")
        self.assertEqual(seen, sorted(seen))
        self.assertEqual(chunks, {1: original, 2: "acknowledged"})
        self.assertEqual([item["content"] for item in self.memory.recent()],
                         ["still active"])

    def test_migration_keeps_only_surviving_legacy_originals(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "legacy.sqlite3"
            with sqlite3.connect(path) as connection:
                connection.executescript("""
                    CREATE TABLE messages (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        role TEXT NOT NULL, content TEXT NOT NULL,
                        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
                    CREATE TABLE context_state (
                        id INTEGER PRIMARY KEY, summary TEXT NOT NULL,
                        through_message_id INTEGER NOT NULL);
                    CREATE TABLE historical_summaries (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        from_message_id INTEGER NOT NULL,
                        through_message_id INTEGER NOT NULL UNIQUE,
                        summary TEXT NOT NULL,
                        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
                    CREATE VIRTUAL TABLE historical_summaries_fts
                    USING fts5(summary, archive_id UNINDEXED,
                               tokenize = 'porter unicode61');
                    INSERT INTO context_state VALUES (1, 'legacy rolling', 4);
                    INSERT INTO historical_summaries
                    (from_message_id, through_message_id, summary)
                    VALUES (1, 2, 'Legacy rocket discussion');
                    INSERT INTO historical_summaries
                    (from_message_id, through_message_id, summary)
                    VALUES (3, 4, 'Vanished telescope discussion');
                    INSERT INTO historical_summaries_fts
                    (summary, archive_id) VALUES ('Legacy rocket discussion', 1);
                    INSERT INTO historical_summaries_fts
                    (summary, archive_id) VALUES ('Vanished telescope discussion', 2);
                    INSERT INTO messages (id, role, content)
                    VALUES (2, 'assistant', 'surviving exact text');
                    INSERT INTO messages (id, role, content)
                    VALUES (5, 'user', 'active exact text');
                """)
            memory = ContinuityMemory(database_path=path)
            self.assertEqual(memory.view().summary, "legacy rolling")
            self.assertEqual(memory.view().messages,
                             [{"role": "user", "content": "active exact text"}])
            page = json.loads(memory.read_history_messages(1))
            self.assertEqual(page["availability"], "partial")
            self.assertEqual([item["content"] for item in page["messages"]],
                             ["surviving exact text"])
            self.assertIn("originals: partial", memory.search_history("rocket"))
            self.assertIn("originals: unavailable", memory.search_history("telescope"))
            self.assertEqual(json.loads(memory.read_history_messages(2)), {
                "summary_id": 2, "availability": "unavailable",
                "messages": [], "next_cursor": None,
            })
            self.assertEqual(len(ContinuityMemory(database_path=path)
                                 .backend.messages_after(0)), 2)

    def test_many_short_messages_page_under_serialized_limit(self):
        originals = [f"message {number}: " + "x" * 25 for number in range(18)]
        self.memory.append([
            {"role": "user" if number % 2 == 0 else "assistant",
             "content": content}
            for number, content in enumerate(originals)
        ] + [{"role": "user", "content": "recent"}])
        plan = self.memory.plan_compaction(1)
        self.assertTrue(self.memory.commit_compaction(
            plan, ConsolidationResult("summary", "", "Many short messages."),
        ))
        cursor = None
        recovered = {number: "" for number in range(1, 19)}
        for _ in range(100):
            page_text = self.memory.read_history_messages(
                1, cursor=cursor, limit=50, max_characters=256,
            )
            self.assertLessEqual(len(page_text), 256)
            page = json.loads(page_text)
            for item in page["messages"]:
                recovered[item["id"]] += item["content"]
            cursor = page["next_cursor"]
            if cursor is None:
                break
        else:
            self.fail("pagination did not finish")
        self.assertEqual(list(recovered.values()), originals)

    def test_failed_schema_migration_rolls_back_without_losing_originals(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "migration-failure.sqlite3"
            with sqlite3.connect(path) as connection:
                connection.executescript("""
                    CREATE TABLE messages (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        role TEXT NOT NULL, content TEXT NOT NULL,
                        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
                    CREATE TABLE context_state (
                        id INTEGER PRIMARY KEY, summary TEXT NOT NULL,
                        through_message_id INTEGER NOT NULL);
                    CREATE TABLE historical_summaries (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        from_message_id INTEGER NOT NULL,
                        through_message_id INTEGER NOT NULL UNIQUE,
                        summary TEXT NOT NULL,
                        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
                    INSERT INTO context_state VALUES (1, 'old summary', 1);
                    INSERT INTO historical_summaries
                    (from_message_id, through_message_id, summary)
                    VALUES (1, 1, 'old history');
                    INSERT INTO messages (id, role, content)
                    VALUES (1, 'user', 'original text');
                    CREATE TRIGGER reject_backfill BEFORE UPDATE ON messages
                    BEGIN SELECT RAISE(ABORT, 'simulated migration failure'); END;
                """)
            with self.assertRaisesRegex(sqlite3.IntegrityError,
                                        "simulated migration failure"):
                ContinuityMemory(database_path=path)
            with sqlite3.connect(path) as connection:
                columns = [row[1] for row in connection.execute(
                    "PRAGMA table_info(messages)"
                )]
                self.assertNotIn("historical_summary_id", columns)
                self.assertEqual(connection.execute("PRAGMA user_version").fetchone()[0], 0)
                self.assertEqual(connection.execute(
                    "SELECT content FROM messages WHERE id = 1"
                ).fetchone()[0], "original text")

    def test_archive_deletion_removes_originals_and_search_index(self):
        self.memory.append([
            {"role": "user", "content": "Erase the orchard discussion"},
            {"role": "assistant", "content": "Understood"},
            {"role": "user", "content": "Keep this turn"},
        ])
        plan = self.memory.plan_compaction(1)
        self.assertTrue(self.memory.commit_compaction(
            plan, ConsolidationResult("older summary", "", "Orchard discussion"),
        ))
        self.assertEqual(self._tool("delete_history_segment").invoke(
            {"summary_id": 1}),
            "Deleted the historical summary and its original messages.",
        )
        self.assertEqual(self.memory.search_history("orchard"),
                         "[no matching historical summaries]")
        self.assertEqual([row["content"] for row in
                          self.memory.backend.messages_after(0)],
                         ["Keep this turn"])
        with self.assertRaisesRegex(ValueError, "not found"):
            self.memory.read_history_messages(1)

    def test_deleted_source_invalidates_in_flight_compaction(self):
        self.memory.append([
            {"role": "user", "content": "first"},
            {"role": "assistant", "content": "second"},
            {"role": "user", "content": "recent"},
        ])
        plan = self.memory.plan_compaction(1)
        with sqlite3.connect(self.memory.backend.path) as connection:
            connection.execute("DELETE FROM messages WHERE id = 1")
        self.assertFalse(self.memory.commit_compaction(
            plan, ConsolidationResult("wrong", "wrong", "wrong"),
        ))
        self.assertEqual(self.memory.backend.historical_summaries(), [])
        self.assertEqual(self.memory.view().summary, "")

    def test_forgetting_one_memory_is_allowed_by_default(self):
        operation = self._tool("forget_memory").operation({
            "content": "The user likes tea."
        })

        self.assertEqual(operation.id, "tool.forget_memory")
        self.assertEqual(operation.default_decision, "allow")
        self.assertEqual(operation.effects, frozenset({"memory.delete"}))

    def test_archive_deletion_uses_separate_permission(self):
        operation = self._tool("delete_history_segment").operation(
            {"summary_id": 7}
        )
        self.assertEqual(operation.id, "tool.delete_history_segment")
        self.assertEqual(operation.default_decision, "ask")

    def test_remember_requires_one_concise_text_argument(self):
        with self.assertRaisesRegex(ValueError, "only content"):
            self._tool("remember").invoke({
                "key": "profile.name",
                "value": "Kai",
            })
        with self.assertRaisesRegex(ValueError, "non-empty"):
            self._tool("remember").invoke({"content": "  "})
        with self.assertRaisesRegex(ValueError, "too long"):
            self._tool("remember").invoke({"content": "x" * 1001})

    def test_remember_schema_uses_natural_text_not_keys(self):
        remember = self._tool("remember").descriptor()["function"]
        properties = remember["parameters"]["properties"]
        self.assertEqual(set(properties), {"content"})
        self.assertIn("natural language", properties["content"]["description"])


if __name__ == "__main__":
    unittest.main()
