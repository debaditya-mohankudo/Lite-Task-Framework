# 2. Create

A task is a typed object. There is no body template, no required sections, and
no validator rejecting a malformed body — the object's shape *is* the schema,
so a task that saves is well-formed by construction.

```python
tasks__create(
    title="Short, specific, and readable in a list",
    epic=False,                       # True groups other tasks; default False
    parent="<parent id>",             # optional; an epic or a task this breaks down
    motivation="Why this is worth doing, and what breaks without it.",
    resolution=["first step", "second step"],
    files=["path/one.py", "path/two.py"],
    tags=["area", "kind"],
    notes="Anything the schema did not anticipate.",
)
```

`tasks__create` also returns `related_candidates` — tasks whose titles
overlap with the one just created. It is advisory only; nothing links
automatically. Look it over and either `tasks__link` (as `duplicates` or
`relates_to`), fold the new task into the existing one, or consciously
continue past it — but don't ignore it unseen.

The new task is set active for the workspace on creation, so there is no
separate `tasks__set_active` step — grooming and implementation pick it up
directly. Scaffolding an epic with several children in one session leaves the
last-created child active.

## Frame the task around behaviour, not implementation detail

Describe the observable change: who or what experiences it, the outcome that
must hold, relevant boundaries, failure behaviour, and invariants. A task
should leave room to choose or improve the implementation during grooming and
execution; a preferred internal design is not its definition of done unless it
is itself a required constraint.

Use `motivation` for the user or system consequence, and write `resolution`
items as verifiable behavioural outcomes where possible. Internal steps belong
there only when they are necessary for safety, clarity, or an established
convention. Completion means the promised behaviour holds, not that an initial
implementation sketch was followed exactly.

## What each field is for

**title** — how the task appears in every list, and what full-text search
scores against. Specific beats short: "fix logging" tells a future reader
nothing, "logging never named the task id" tells them the whole story. Name the
module, the thing changing and the reason; an activity such as "run tests" is
not a task, and a vague title will not surface as a neighbour for related work.

**motivation** — why, not what. The single most valuable field six months
later, and the one most often left thin. Say what breaks if this is not done.
If the task exists because something surprised you, record the surprise.

**resolution** — a checklist of concrete steps, phrased as verifiable
behavioural outcomes by default (see "Frame the task around behaviour,
not implementation detail" above). Progress is derived from it, so it
doubles as the completion signal. Vague items produce a task that is never
quite done. Name a file or module only when doing so genuinely constrains
scope or clarifies the outcome — routine "what files does this touch"
guidance belongs in `files` below, not duplicated here.

**files** — the files this task is expected to touch. Read directly by
`tasks__context` and by grooming, so it is not documentation; it is how the
system finds relevant work. Being wrong here is cheap to fix and expensive to
leave.

**tags** — free-form. This is where "bug", "refactor", "urgent" live, since the
type system deliberately does not carry them.

**notes** — the escape hatch, and it exists on purpose. Over-structuring is how
a task template becomes something people work around. If a thought does not fit
a field, it goes here rather than being lost.

## Scope

A task records which one project it belongs to, and cross-task reads such as
`tasks__grooming_accuracy` filter on it. The scope is captured once, at
creation, from the best evidence available: the repository the caller names
(`repo`), else the one repository the task's absolute `files` all sit in,
else the directory the server process was launched in. That last source is
where the session began, not where the work is, so one server serving work in
several repositories would stamp the wrong project on some tasks. That is why
it comes last, and why the response says which source was used
(`scope_source`). A wrong scope is silent: the task still works, but every
scoped tally afterwards miscounts it. When the source is the server's
directory and that is not the task's repository, correct it with
`tasks__update(task_id, scope=...)`.

## Concept lookup

Where the repository keeps a concept store, check which concepts already cover
the files the task will touch, and note their names on the task. Grooming and
introspection then start from the module's documented contracts instead of
re-deriving them — the reason the store exists at all.

## Checklist items

```python
tasks__check_item(task_id, index=0, done=True)
```

Zero-based. Progress (`done`/`total`) is computed from the list every time it
is read, so it can never disagree with the checklist it counts.

## Rules that apply

Only one, and it is structural rather than stylistic:

- An epic cannot have a parent.

A task cannot be its own parent either, but that is not a rule: no tool can
produce it (`tasks__create` always mints a fresh id, and `tasks__update` takes
no `parent`), so there is nothing to check.

Any other task may be a parent. Nesting a task under the one it is a breakdown
of is expected, not merely tolerated — there is no rule about which task may
parent which.

A refusal returns `{"error": ..., "rule": ...}`. The `rule` field names which
rule fired, so a caller can react to the kind of refusal without matching on
the message text.

## Linking

```python
tasks__link(from_id, to_id, rel="depends_on")   # idempotent
tasks__unlink(from_id, to_id, rel="depends_on") # rel optional — omit to remove all
```

Enforced vocabulary (`taskfw.task.TASK_EDGE_RELATIONS`, checked by
`lifecycle.check_link_rel` on `tasks__link` — not on `tasks__unlink`, which
must always be able to remove any existing edge): `depends_on`, `blocks`,
`relates_to`, `duplicates`, `removes`, `implements`, `supersedes`, `reverts`,
`writes_to`, `extends`. An unrecognised relation is rejected, not silently
accepted.

Record sequencing as edges rather than only in prose. Prose is for humans
reading one task; edges are what lets anything else reason about order.
