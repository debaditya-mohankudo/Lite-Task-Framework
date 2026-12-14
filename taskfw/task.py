"""The task object — one typed structure, serialised as JSON.

A task is a single typed object rather than a markdown body plus a structured
sidecar. That choice removes two things outright rather than relocating them:
required-section validation becomes schema validation, and "resolution must be
a checklist" becomes unrepresentable, because resolution IS a list of items.

`notes` is deliberate and should survive later tidying. Over-structuring is how
a task template earns a reputation as a gauntlet; there has to be somewhere to
put a thought the schema did not anticipate.
"""
from __future__ import annotations

import json
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Literal

from taskfw.grooming import Grooming
from taskfw.grooming import normalise as normalise_grooming

TASK_STATUSES = ("open", "blocked", "done", "abandoned")

#: Closed vocabulary for task_edges.rel, enforced by lifecycle.check_link_rel.
#: depends_on/blocks/relates_to/duplicates trace to Jira's issue-link-type
#: vocabulary; removes/implements/supersedes/reverts/writes_to/extends are
#: this framework's own emergent vocabulary, confirmed against real usage in
#: task_edges before being formalised here (task:1c9d37d7). parent_of is
#: deliberately excluded — redundant with Task.parent.
TASK_EDGE_RELATIONS = (
    "depends_on", "blocks", "relates_to", "duplicates",
    "removes", "implements", "supersedes", "reverts", "writes_to", "extends",
)

#: Closed vocabulary for task_events.kind. A type, not a checked value: no tool
#: accepts a kind from its caller (tasks__add_decision writes "decision",
#: _finish_task writes "status"), so an off-vocabulary kind has no way in, and
#: the lifecycle.check_event_kind that used to guard it could never fail. It
#: was deleted rather than kept as policing (review 2026-09-14 A5,
#: task:a8394f74). note/decision/status are what store.add_event's callers
#: pass; hooks_event is a legacy value: the one-time claude-hooks importer wrote it by raw INSERT
#: during the 2026-08-01 migration and was removed afterwards, so no current code
#: writes it — but the migrated rows remain and nothing reads the column except
#: context.py's `kind == "decision"` filter, so the value stays valid rather than
#: rejecting a re-derivation. The set is closed against what has been written.
EventKind = Literal["note", "decision", "status", "hooks_event"]


def new_id() -> str:
    return uuid.uuid4().hex[:8]


def utcnow() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S")


@dataclass
class ResolutionItem:
    text: str
    done: bool = False


@dataclass
class Task:
    id: str = field(default_factory=new_id)
    #: True for a grouping epic, False for a task that does work. Replaced a
    #: two-value 'type' string: only 'epic' ever carried a rule, so a boolean
    #: says the same thing and cannot be malformed — see taskfw.lifecycle.
    epic: bool = False
    status: str = "open"
    parent: str | None = None
    title: str = ""
    motivation: str = ""
    resolution: list[ResolutionItem] = field(default_factory=list)
    files: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    notes: str = ""
    #: Findings from a grooming pass. Each key a write carries replaces that
    #: key; omitted keys are left unchanged (task:adc1353b).
    #: __post_init__ folds any off-schema key a pre-type row carried into
    #: `other`, so the annotation holds for rows older than the type too.
    grooming: Grooming = field(default_factory=dict)  # type: ignore[assignment]
    #: Introspection reports, appended — history is kept here, unlike grooming.
    introspection: list[dict] = field(default_factory=list)
    #: Which project this task belongs to — see taskfw.scope for the one
    #: derivation and why it is a git origin rather than a path. Empty means
    #: unscoped, which is what every task written before this field existed
    #: reads as. No code path INFERS it retroactively: a scope inferred later
    #: from prose is reconstructed, not recorded, and the framework treats
    #: those as different kinds of fact. The one path that sets it after
    #: creation is a caller stating it outright, tasks__update(scope=...)
    #: (task:2110cf4c) — a correction, not an inference, and it records a note
    #: event "scope corrected: old -> new" so it is distinguishable from a
    #: derived scope. Before that path existed, 059fd2f6 and 750242a5 were
    #: corrected by raw SQL with no such trace.
    #:
    #: One exception exists in the DATA, not in the code. task:e62cefe8
    #: hydrated 105 pre-scope rows by hand from this repo's own commit
    #: trailers — recorded evidence (the author wrote task:<id> at the time,
    #: the same source taskfw/backfill.py trusts for task_commits), not prose
    #: inference. Nothing on a row distinguishes a hydrated scope from a
    #: derived one, so that task record is the only provenance for it.
    scope: str = ""
    created_at: str = field(default_factory=utcnow)
    updated_at: str = field(default_factory=utcnow)

    def __post_init__(self) -> None:
        self.grooming = normalise_grooming(self.grooming)

    # -- serialisation ------------------------------------------------------

    def to_dict(self) -> dict:
        return asdict(self)

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), sort_keys=True)

    @classmethod
    def from_dict(cls, data: dict) -> Task:
        """Build a Task from a plain dict, tolerating unknown and missing keys.

        Unknown keys are dropped rather than raising: a store written by a newer
        version must stay readable by an older one, which matters because the
        migration path is additive-only and never rewrites rows.
        """
        data = data or {}
        known = set(cls.__dataclass_fields__)
        clean = {k: v for k, v in data.items() if k in known}
        # Legacy rows carried a 'type' string ("epic"/"task") instead of the
        # `epic` boolean. Honour it only when `epic` itself was not written.
        if "epic" not in clean and "type" in data:
            clean["epic"] = data["type"] == "epic"
        clean["resolution"] = [
            r if isinstance(r, ResolutionItem) else ResolutionItem(**r)
            for r in clean.get("resolution") or []
        ]
        return cls(**clean)

    @classmethod
    def from_json(cls, raw: str | None) -> Task:
        return cls.from_dict(json.loads(raw) if raw else {})

    # -- derived ------------------------------------------------------------

    @property
    def progress(self) -> tuple[int, int]:
        """(done, total) resolution items — derived, never stored.

        Storing it would create a counter that can drift from the list it
        counts; computing it cannot.
        """
        return sum(1 for r in self.resolution if r.done), len(self.resolution)

    def search_text(self) -> str:
        """Flattened text for the full-text index.

        `scope` is deliberately absent. It is a filter, not vocabulary — and
        the specific harm is already observable: 34 task bodies name a
        workspace path in prose, so one task's path already matches another's
        through this index. Indexing the scalar too would formalise that
        accident, letting two unrelated projects rank as neighbours *because*
        they were correctly identified as different. Scope narrows results in
        the WHERE clause; it must never widen them in the MATCH.
        """
        return "\n".join(p for p in (self.search_body(), " ".join(self.tags)) if p)

    def search_body(self) -> str:
        """search_text() minus the tags — the full-text index's `text` column.

        Tags get their own, higher-weighted column (task:7097f9d4), so they are
        kept out of this one rather than indexed twice. search_text() is built
        from this, so the list of indexed fields lives here only.
        """
        parts = [self.title, self.motivation, self.notes, " ".join(self.files)]
        parts += [r.text for r in self.resolution]
        return "\n".join(p for p in parts if p)
