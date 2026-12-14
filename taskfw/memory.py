"""Loop memory — the lessons introspection produces that nothing else can hold.

SCOPED TO THE LOOP, and the scoping is the whole design. This is not a general
knowledge store and must not become one; a memory earns a place here only if
introspection produces it and no other part of the framework can hold it.

Doc 05 says a useful introspection pass produces one of four things. Three
already have homes: a graded risk lives in the task's grooming, a decision
lives in the task's events, and architectural knowledge lives in the concept
store. The remaining two — a constraint discovered the hard way, and a
technique worth reaching for again — belong to no single task and no single
module, and before this they had nowhere to go but prose that evaporated.

EVERY MEMORY CITES A TASK. Recording one requires the task it was learned from,
because a lesson with no evidence is an opinion, and the framework already
treats unevidenced claims as the thing to avoid. That citation is also what
makes the memory checkable later.

STANDING IS DERIVED, NEVER STORED. A memory is a prediction that a lesson
generalises, so later tasks grade it exactly as introspection grades a groomed
risk: `confirmed_by` when it held again, `contradicted_by` when it did not.
Confidence is computed from those links on every read. A stored confidence
number would be a self-assessment that drifts from its own evidence — the same
failure taskfw.accuracy exists to prevent.

SUPERSEDED, NOT DELETED. Doc 05 is explicit that obsolete knowledge is flagged
rather than removed unilaterally, so a replaced memory keeps its row and gains
a pointer to what replaced it. It leaves recall by default and stays reachable
on request; `forget` exists for entries that were simply wrong, which is a
different thing from outdated.

PULLED, NEVER PUSHED. Nothing here is injected. A memory reaches an agent only
because it asked — either by calling `task_memory__recall`, or by pulling a
full `tasks__context` bundle, whose `lessons` section is built from this store
(taskfw/context.py:_lessons_for). Both are pulls, which is the same bargain the
rest of the framework makes.

That second path exists because the first one alone made this a diary. Doc 05
says to read lessons back when grooming, but if the only way to do it is a tool
the agent has to independently remember, then a lesson is optional reading and
the confirmed_by/contradicted_by edge rarely fires — a memory nobody recalls is
a memory nobody ever tests. Note the asymmetry it introduces: recall counts a
hit, the context bundle does not. See recall's `count_hit`.
"""
from __future__ import annotations

import json
import re
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from taskfw import config
from taskfw.config import DEFAULT_RECALL_LIMIT
from taskfw.db.connect import connect, transaction
from taskfw.log import get_logger
from taskfw.task import utcnow

log = get_logger(__name__)


def _warn_quietly(msg: str, *args) -> None:
    """Report a failed observation without being able to fail the caller —
    the logger itself may be what is broken (task:3cba4be6)."""
    try:
        log.warning(msg, *args)
    except Exception:
        pass

#: What introspection actually produces. Deliberately short — a taxonomy longer
#: than this is a decision to make on every capture, and doc 05 names only two
#: of these outright. `pitfall` earns its place from the accuracy signals:
#: a recurring `wrong` or `missed` grade is a lesson about the loop itself.
MEMORY_KINDS = ("constraint", "technique", "pitfall")

#: The closed vocabulary for a row in memory_links: `learned_from` is the
#: mandatory citation every memory carries, `confirmed_by` / `contradicted_by`
#: are the grades a later task adds, and standing is derived from their counts.
MEMORY_RELATIONSHIPS = ("learned_from", "confirmed_by", "contradicted_by")

#: A memory whose text is shorter than this is a label, not a lesson.
MIN_TEXT = 20

_FTS_DDL = "CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(slug UNINDEXED, text)"

_SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


# eq=False keeps it hashable; not frozen, so it can pass through a `with` block.
@dataclass(eq=False)
class Rejected(Exception):
    """A write the store structurally cannot accept.

    Distinct from a lifecycle refusal: these are shape errors, not policy. The
    store still enforces no policy — it rejects only what it cannot represent.
    """
    reason: str

    def __str__(self) -> str:
        return self.reason


class MemoryStore:
    """Data access for loop memories. Contains no policy beyond shape.

    Storage here is the task database. taskfw/memory_shared.py overrides the
    storage methods for a shared memory DB; validation and recall stay here.
    """

    #: What reads select from; rows carry the column names of schema.MEMORIES.
    _source = "memories"

    def __init__(self, path: Path | str | None = None, conn: sqlite3.Connection | None = None):
        self.conn = conn if conn is not None else connect(path)
        self.fts = self._try_enable_fts()

    def _try_enable_fts(self) -> bool:
        try:
            self.conn.execute(_FTS_DDL)
            self.conn.commit()
            return True
        except sqlite3.OperationalError as exc:
            log.warning("FTS5 unavailable for memories, recall falls back to LIKE (%s)", exc)
            return False

    def close(self) -> None:
        self.conn.close()

    #: Where the `learned_from` citations live.
    _task_links = "memory_links"

    @staticmethod
    def _fts_text(slug: str, text: str) -> str:
        return f"{slug} {text}"

    @contextmanager
    def _fts_index(self):
        """The connection holding `memories_fts`."""
        yield self.conn

    # -- writes -------------------------------------------------------------

    def record(self, slug: str, text: str, task_id: str, kind: str = "constraint") -> dict:
        """Create or update a memory, citing the task it was learned from.

        `task_id` is required rather than optional. An optional citation is one
        nobody supplies, and an uncited lesson cannot be checked against the
        work that produced it.
        """
        if not _SLUG.match(slug or ""):
            raise Rejected(f"slug {slug!r} must be kebab-case: lowercase words joined by hyphens.")
        if kind not in MEMORY_KINDS:
            raise Rejected(f"Unknown kind {kind!r}. Valid: {', '.join(MEMORY_KINDS)}.")
        if len(text.strip()) < MIN_TEXT:
            raise Rejected(
                f"Text is {len(text.strip())} characters; a memory needs at least {MIN_TEXT}. "
                "State the lesson in a sentence, not a label."
            )

        existing = self.get(slug, include_superseded=True)
        self._write(slug, text, task_id, kind)
        log.info("memory %s: %s kind=%s from task=%s",
                 slug, "updated" if existing else "recorded", kind, task_id)
        return self._written(slug)

    def _write(self, slug: str, text: str, task_id: str, kind: str) -> None:
        with transaction(self.conn):
            self.conn.execute(
                """INSERT INTO memories (slug, kind, text, updated_at) VALUES (?,?,?,?)
                   ON CONFLICT(slug) DO UPDATE SET
                     kind=excluded.kind, text=excluded.text, updated_at=excluded.updated_at""",
                (slug, kind, text.strip(), utcnow()),
            )
            self.conn.execute(
                """INSERT OR IGNORE INTO memory_links (slug, task_id, relation)
                   VALUES (?,?,'learned_from')""",
                (slug, task_id),
            )
            if self.fts:
                self.conn.execute("DELETE FROM memories_fts WHERE slug=?", (slug,))
                self.conn.execute(
                    "INSERT INTO memories_fts (slug, text) VALUES (?,?)", (slug, self._fts_text(slug, text))
                )

    def link(self, slug: str, task_id: str, relation: str) -> bool:
        """Record that a task confirmed or contradicted a memory. Idempotent."""
        if relation not in MEMORY_RELATIONSHIPS:
            raise Rejected(f"Unknown relation {relation!r}. Valid: {', '.join(MEMORY_RELATIONSHIPS)}.")
        if self.get(slug, include_superseded=True) is None:
            raise Rejected(f"No memory {slug!r}.")
        created = self._add_link(slug, task_id, relation)
        log.info("memory %s: %s by task=%s %s", slug, relation, task_id,
                 "recorded" if created else "already recorded")
        return created

    def _add_link(self, slug: str, task_id: str, relation: str) -> bool:
        with transaction(self.conn):
            cur = self.conn.execute(
                "INSERT OR IGNORE INTO memory_links (slug, task_id, relation) VALUES (?,?,?)",
                (slug, task_id, relation),
            )
        return cur.rowcount > 0

    def supersede(self, slug: str, by: str) -> dict:
        """Mark a memory obsolete, pointing at what replaced it.

        The row survives. Doc 05 forbids removing obsolete knowledge
        unilaterally, and a lesson that stopped being true is itself evidence
        about how the system changed.
        """
        for s in (slug, by):
            if self.get(s, include_superseded=True) is None:
                raise Rejected(f"No memory {s!r}.")
        if slug == by:
            raise Rejected("A memory cannot supersede itself.")
        self._mark_superseded(slug, by)
        log.info("memory %s: superseded by %s", slug, by)
        return self._written(slug)

    def _mark_superseded(self, slug: str, by: str) -> None:
        with transaction(self.conn):
            self.conn.execute(
                "UPDATE memories SET superseded_by=?, updated_at=? WHERE slug=?",
                (by, utcnow(), slug),
            )

    def forget(self, slug: str) -> bool:
        """Delete a memory outright. For entries that were WRONG, not outdated.

        Outdated knowledge is superseded, which keeps the trail. This is the
        escape hatch for a lesson that should never have been recorded, and it
        cascades to the links so no orphaned standing survives.
        """
        deleted = self._delete(slug)
        log.info("memory %s: %s", slug, "forgotten" if deleted else "not found, nothing deleted")
        return deleted

    def _delete(self, slug: str) -> bool:
        with transaction(self.conn):
            cur = self.conn.execute("DELETE FROM memories WHERE slug=?", (slug,))
            if self.fts:
                self.conn.execute("DELETE FROM memories_fts WHERE slug=?", (slug,))
        return cur.rowcount > 0

    # -- reads --------------------------------------------------------------

    def cited(self, task_id: str) -> bool:
        """True when some memory was learned from this task."""
        return self.conn.execute(
            f"SELECT 1 FROM {self._task_links} WHERE task_id=? AND relation='learned_from' LIMIT 1",
            (task_id,),
        ).fetchone() is not None

    def _links(self, slug: str) -> list:
        return self.conn.execute(
            "SELECT task_id, relation FROM memory_links WHERE slug=? ORDER BY created_at",
            (slug,),
        ).fetchall()

    def get(self, slug: str, include_superseded: bool = True) -> dict | None:
        row = self.conn.execute(f"SELECT * FROM {self._source} WHERE slug=?", (slug,)).fetchone()
        if row is None:
            return None
        memory = self._hydrate(row)
        if memory["superseded_by"] and not include_superseded:
            return None
        return memory

    def _written(self, slug: str) -> dict:
        """A memory this store has just written, so it is there to read back."""
        memory = self.get(slug, include_superseded=True)
        assert memory is not None, f"memory {slug!r} vanished after it was written"
        return memory

    def recall(self, query: str = "", kind: str = "", limit: int = DEFAULT_RECALL_LIMIT,
               include_superseded: bool = False, count_hit: bool = True,
               caller: str = "recall", task_id: str = "",
               trace: list | None = None) -> list[dict]:
        """`recall_capped` without the omission flag, for callers that cap on purpose."""
        return self.recall_capped(query, kind, limit, include_superseded, count_hit,
                                  caller, task_id, trace)[0]

    def recall_capped(self, query: str = "", kind: str = "", limit: int = DEFAULT_RECALL_LIMIT,
                      include_superseded: bool = False,
                      count_hit: bool = True, caller: str = "recall",
                      task_id: str = "",
                      trace: list | None = None) -> tuple[list[dict], bool]:
        """(rows, truncated): `truncated` is True when more matched than `limit`.

        Fetches one probe row past the limit to know, and drops it before hit
        counting — the row the caller never saw must not count as recalled.

        Search memories. Superseded ones are excluded unless asked for.

        Excluding by default is the point of superseding: stale knowledge that
        keeps surfacing is worse than none, because it reads as current.

        `count_hit` exists because this method has a write side effect, and one
        caller must not have it. hit_count/last_hit are meant to answer "which
        lessons does anyone actually reach for" — a question about deliberate
        recall. tasks__context calls recall while assembling a bundle nobody
        asked lessons for specifically, so counting those would make the
        counters measure bundle assembly instead, and there would be no way
        afterwards to separate the two. Passing False deletes that failure
        mode rather than leaving a contaminated number to be reconciled later.

        OBSERVABILITY ONLY (task:3cba4be6): `caller` ("recall" = a deliberate
        task_memory__recall, "bundle" = tasks__context assembly) and `task_id`
        are appended to the log line and change nothing else. `trace`, when a
        list is passed, is filled with {slug, rank, score} per returned row so
        the caller can log candidates beside what it did with them; scores
        stay out of the returned rows. Neither affects ranking or counting.
        """
        limit = max(limit, 0)
        ranked = self._matching_ranked(query) if query.strip() else None
        if ranked is not None and not ranked:
            return [], False
        sql = f"SELECT * FROM {self._source}"
        where, params = [], []
        if kind:
            where.append("kind=?")
            params.append(kind)
        if not include_superseded:
            where.append("superseded_by=''")
        if where:
            sql += " WHERE " + " AND ".join(where)
        if ranked is None:
            sql += " ORDER BY updated_at DESC LIMIT ?"
            params.append(limit + 1)
        found = self.conn.execute(sql, params).fetchall()
        if ranked is not None:
            # Rank order and the filters come from two places (the shared
            # backend's index is a separate connection), so the cut to `limit`
            # happens only after both are applied.
            rank = {slug: i for i, (slug, _) in enumerate(ranked)}
            found = sorted((r for r in found if r["slug"] in rank),
                           key=lambda r: rank[r["slug"]])[:limit + 1]
        rows = [self._hydrate(r) for r in found]
        truncated = len(rows) > limit
        rows = rows[:limit]
        if rows and count_hit:
            hit_at = utcnow()
            self._count_hits([m["slug"] for m in rows], hit_at)
            for m in rows:
                m["hit_count"] += 1
                m["last_hit"] = hit_at
        # Logging must never alter or fail a recall: it runs after the result
        # is final and swallows its own errors.
        try:
            scores = dict(ranked) if ranked is not None else {}
            if trace is not None:
                trace.extend(
                    {"slug": m["slug"], "rank": i, "score": scores.get(m["slug"])}
                    for i, m in enumerate(rows, 1)
                )
            log.info(
                "memory recall query=%r kind=%r fetched=%d counted=%s slugs=%s caller=%s task=%s",
                query, kind, len(rows), count_hit, [r["slug"] for r in rows],
                caller, task_id or "-",
            )
        except Exception as exc:
            _warn_quietly("memory recall logging failed (%s)", exc)
        return rows, truncated

    def _count_hits(self, slugs: list[str], hit_at: str) -> None:
        with transaction(self.conn):
            self.conn.executemany(
                "UPDATE memories SET hit_count = hit_count + 1, last_hit = ? WHERE slug = ?",
                [(hit_at, s) for s in slugs],
            )

    def log_bundle_candidates(self, query: str, task_id: str, entries: list[dict]) -> None:
        """One structured line for the automatic path: every candidate, with
        rank, bm25 score, created_at, `floor` (passed the relevance floor) and
        `delivered` (made it into the bundle). Pure observation — fails open."""
        try:
            log.info("memory recall candidates caller=bundle task=%s query=%r json=%s",
                     task_id or "-", query, json.dumps(entries))
        except Exception as exc:
            _warn_quietly("memory recall candidates logging failed (%s)", exc)

    def _matching_ranked(self, query: str) -> list[tuple[str, float | None]]:
        """Every match as (slug, bm25), best first; score is None on the LIKE fallback.

        Uncapped on purpose: a window taken before the kind and superseded
        filters can drop the best match that satisfies them.
        """
        if self.fts:
            try:
                with self._fts_index() as index:
                    rows = index.execute(
                        "SELECT slug, bm25(memories_fts) AS score FROM memories_fts "
                        "WHERE memories_fts MATCH ? ORDER BY bm25(memories_fts)",
                        (self._fts_or_query(query),),
                    ).fetchall()
                return [(slug, round(score, 4)) for slug, score in rows]
            except sqlite3.OperationalError as exc:
                # A malformed FTS5 query is user input, not a reason to claim
                # there are no matching memories.
                log.warning("memory FTS query failed, falling back to LIKE (%s)", exc)
        like = f"%{query}%"
        rows = self.conn.execute(
            f"SELECT slug FROM {self._source} WHERE slug LIKE ? OR text LIKE ?",
            (like, like),
        ).fetchall()
        return [(r["slug"], None) for r in rows]

    @staticmethod
    def _fts_or_query(query: str) -> str:
        """OR the query's terms instead of FTS5's default implicit AND.

        A paraphrased multi-word query should surface the best partial match,
        not require every word to appear verbatim. Each term is quoted so a
        hyphen or stray quote in user input is treated as literal text, never
        as an FTS5 operator.
        """
        terms = query.split()
        quoted = ['"{}"'.format(t.replace('"', '""')) for t in terms]
        return " OR ".join(quoted)

    def _hydrate(self, row: sqlite3.Row) -> dict:
        """Attach the derived standing. Never reads a stored confidence."""
        links = self._links(row["slug"])
        by_relation: dict[str, list[str]] = {r: [] for r in MEMORY_RELATIONSHIPS}
        for link in links:
            by_relation.setdefault(link["relation"], []).append(link["task_id"])

        confirmed = len(by_relation["confirmed_by"])
        contradicted = len(by_relation["contradicted_by"])
        return {
            "slug": row["slug"],
            "kind": row["kind"],
            "text": row["text"],
            "superseded_by": row["superseded_by"],
            "learned_from": by_relation["learned_from"],
            "confirmed_by": by_relation["confirmed_by"],
            "contradicted_by": by_relation["contradicted_by"],
            "standing": _standing(confirmed, contradicted, bool(row["superseded_by"])),
            "hit_count": row["hit_count"],
            "last_hit": row["last_hit"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }


def open_memory(task_conn: sqlite3.Connection) -> MemoryStore:
    """The memory store the configuration asks for.

    TASKFW_MEMORY_DB unset: memories live in the task database, over
    `task_conn`. Set: they live in that shared DB and `task_conn` is unused.
    """
    if config.MEMORY_DB is None:
        return MemoryStore(conn=task_conn)
    from taskfw.memory_shared import SharedMemoryStore

    return SharedMemoryStore(config.MEMORY_DB)


SLIM_TEXT_CHARS = 160


def slim_row(row: dict) -> dict:
    """Projection of a recalled memory for output edges (task:0b0bb535).

    Applied only where a row leaves the system (task_memory__recall, the
    bundle's lessons) and never inside MemoryStore: the floor and
    cross-project marking need full text and link columns first. Cut text is
    flagged `text_truncated` and the row names task_memory__get as the way to
    the rest, because the actionable "how to apply" tail is what a cut drops.
    `cross_project` is carried only when true, matching _mark_cross_project.
    """
    text = " ".join(str(row.get("text", "")).split())
    cut = len(text) > SLIM_TEXT_CHARS
    if cut:
        text = text[:SLIM_TEXT_CHARS - 1].rstrip() + "…"
    slim = {
        "slug": row["slug"],
        "kind": row.get("kind"),
        "standing": row.get("standing"),
        "created_at": row.get("created_at"),
        "hit_count": row.get("hit_count"),
        "text": text,
        "text_truncated": cut,
    }
    if row.get("cross_project"):
        slim["cross_project"] = True
    if cut:
        slim["hint"] = f"full text: task_memory__get({row['slug']!r})"
    return slim


def _standing(confirmed: int, contradicted: int, superseded: bool) -> str:
    """One word for how much weight a memory currently carries.

    Derived on every read. `disputed` is deliberately reported rather than
    resolved: a contradicted memory returned as though it were reliable is an
    omission indistinguishable from an absence, and the caller is the one who
    can tell which side is right.
    """
    if superseded:
        return "superseded"
    if contradicted and confirmed:
        return "disputed"
    if contradicted:
        return "contradicted"
    if confirmed:
        return "confirmed"
    return "unverified"
