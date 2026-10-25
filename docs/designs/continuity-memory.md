# Continuity memory

**Status:** Implemented. This document describes the current verbatim archive.

## Purpose and state

Continuity supports one ongoing conversation without placing its lifetime
transcript in every model request. Its SQLite database owns four forms of state:

| State | Lifetime | Normal-turn use |
| --- | --- | --- |
| Original user and completed assistant messages | Retained until explicit deletion | Only rows after the compaction checkpoint are active context |
| Rolling summary | Replaced at each compaction | Automatically injected |
| Long-term memory document | Replaced by consolidation or explicitly edited | Automatically injected |
| Non-overlapping historical summaries | Retained until explicit deletion | Searched on demand |

Message IDs and historical-summary IDs are stable SQLite autoincrement IDs.
Compaction associates each covered original row with exactly one historical
summary. Each new summary records the first and last actual message IDs and
the number of rows selected. This row association, rather than an assumed
contiguous numeric range, defines exact membership after deletions. Older
summary range metadata is preserved as recorded; its source count is unknown
if it predates the archive upgrade.

Only the active rows after `context_state.through_message_id` appear in `view()`,
`recent()`, prompt construction, or the next compaction plan. Archived originals
remain in SQLite without consuming ordinary model context. The workflow stores
user text and completed assistant replies; it does not archive every streamed
fragment or tool trace.

## Consolidation and budgets

The context module chooses when to compact and which newest complete turns to
keep active. One inference call receives the prior rolling summary, prior
long-term document, and newly selected original messages. It returns a
replacement rolling summary, replacement long-term document, and a standalone
summary of **only** that new segment. The workflow validates all three token
budgets, retries once on invalid output, and never appends the cumulative
rolling summary to the historical archive.

The cloud policy defaults to a 60,000-token window: approximately 4,000 tokens
for the rolling summary, 4,000 for long-term memory, 33,000 of recent verbatim
context, and 19,000 targeted free. Compaction starts when estimated free space
falls below 10,000 tokens. Each historical summary has its own 4,000-token
limit. Local context uses smaller configured budgets. The archive has no
aggregate size limit.

The rolling summary repeatedly competes for bounded space. Older low-value
detail may fade; important durable facts are separately consolidated into the
long-term document. This is model-directed gradual decay, not deterministic
expiry. Original messages remain available for exact retrieval.

## Search and original-message retrieval

`search_history` uses SQLite FTS5 with Porter stemming over historical
summaries. It returns three matches by default, at most twenty, ranked by
BM25, and caps combined displayed text at 28,000 characters by default. Each
hit includes its summary ID, recorded message-ID range, and original-message
availability: `complete`, `partial`, or `unavailable`. Existing summaries
whose originals were deleted by older Kayden versions remain searchable but
cannot yield invented transcript text. Surviving legacy originals are labelled
partial because their original count is unknown.

`read_history_messages` is a separate Continuity tool contribution. Given a
summary ID, it returns exact associated originals in chronological ID order as
a JSON page with role, timestamp, content chunk, character offset, completion
flag, and next cursor. Defaults are configurable with
`history_page_messages=10` and `history_page_characters=8000`; callers may use
smaller or larger per-call limits up to hard ceilings of 50 messages and
16,000 output characters. The character ceiling includes JSON framing. A
cursor scoped to the summary tracks `(message_id, character_offset)`, so even
one long message can be reconstructed without silently truncating it or
flooding model context. Retrieval never runs automatically on ordinary turns.

This is lexical summary search followed by exact source retrieval. There are
no embeddings, semantic search, or additional consolidation calls.

## Transactions, migration, and failure

Compaction commits in one SQLite WAL transaction. It checks the expected
checkpoint and that the ordered selected source text is still present, then
inserts the historical summary, associates source rows, updates the FTS index,
replaces the rolling and long-term documents, and advances the checkpoint.
Later messages remain active. A stale plan or any error leaves the prior state
and originals untouched. Failed, interrupted, malformed, or oversized model
output is not committed.

The schema migration adds nullable association and source-count columns,
preserving the existing database path, message IDs, checkpoints, summaries,
FTS entries, legacy key/value conversion, and long-term memory. It runs in a
transaction and is idempotent. Existing surviving rows inside old summary
ranges are associated; no deleted originals are fabricated. Startup no longer
prunes compacted rows. The migration uses explicit transaction control because
SQLite `executescript()` can commit implicitly. An old Kayden binary may prune
retained rows if run after this upgrade, so a SQLite-consistent backup is
recommended before downgrading. Such backups must also be considered when
fulfilling later deletion requests.

## Intentional deletion

`remember` adds a long-term-memory line; `forget_memory` removes one exact
normalized line from that document. Forgetting a line does **not** erase old
conversations. `delete_history_segment` is a separate, explicitly scoped tool:
it atomically deletes one historical summary, its associated original rows,
and its FTS entry. It is routed through the existing contribution and
permission machinery and asks by default; ordinary `forget_memory` remains
allowed by default. Historical deletion does not automatically remove
related wording from the rolling summary or long-term document; a full
forgetting request must address those derived copies too. The unused
`reset_context` contract was removed rather than adding an exceptional
unindexed retrieval path.

## Invariants and limits

- The runtime contains no memory-specific routing or storage code. Continuity
  owns its SQLite schema and tool contributions. The memory protocol is version
  2 because the unused `reset_context` operation was removed. The retrieval
  tool does not require another protocol operation or shared Python type.
- A new historical summary describes only its newly compacted source rows.
  Its source associations are disjoint from other summaries.
- The active view remains bounded by the context policy, independent of archive
  size. Paginated retrieval enforces its own output ceiling.
- Original content deleted by previous versions is permanently unavailable.
  The database is durable but not encrypted. Archives and database backups can
  contain sensitive text and grow without a configured storage cap.
- Semantic changes to free-text summaries cannot be reliably redacted by exact
  line matching. Archive deletion is scoped; it does not claim comprehensive
  erasure of the same fact wherever else the model may have summarized it.
