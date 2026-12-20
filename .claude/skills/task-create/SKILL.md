---
name: task-create
description: Reference for creating tasks and epics in taskfw — the epic flag, what each field is for, and how linking works. Use before calling tasks__create or when the user says /task-create.
user-invocable: true
doc: docs/methodology/02-create.md
repo: ~/workspace/task-framework/.claude/skills/task-create/SKILL.md
deployed: ~/.claude/skills/task-create/SKILL.md
---

Reference for `tasks__create`. The reasoning lives in [02-create.md](../../../docs/methodology/02-create.md).

A task is a typed object: no body template, no required sections, no `Type:` line. Hierarchy is one boolean: **epic** (`epic=True`) groups work and cannot have a parent; a **task** (the default) does the work, and its parent may be an epic, another task it breaks down, or none. Kind of work (bug, refactor, urgent, research) goes in `tags`, never a new field.

## Signature

```python
tasks__log_skill_invocation(skill="task-create/create")
tasks__create(
    title="Short, specific, and readable in a list",
    epic=False,                       # True groups other tasks; default False
    parent="<parent id>",             # optional; an epic or a task this breaks down; omit for an epic
    motivation="Why this is worth doing, and what breaks without it.",
    resolution=["first step", "second step"],
    files=["path/one.py", "path/two.py"],
    tags=["area", "kind"],
    notes="Anything the schema did not anticipate.",
    repo="<abs repo path>",           # optional; the project this task belongs to — see Scope
)
```

Only `title` is needed. The log call has no `task_id` because none exists until `tasks__create` returns; later calls carry it.

**Read `related_candidates` in the response.** It lists existing tasks with overlapping titles; nothing links automatically. For each, `tasks__link` it (`duplicates` or `relates_to`), fold the new task into it, or consciously carry on. Candidates from other repos sharing the store are usually unrelated.

`tasks__create` sets the new task active, so call `tasks__context` next, not `tasks__set_active`. After scaffolding an epic with children, the last-created child is active; set the one you mean to work on.

## Fields

Frame the task around observable behaviour, not implementation: who or what experiences the change, the outcome that must hold, boundaries, failure behaviour, invariants. Leave the design to grooming and execution unless it is a real constraint. Completion means the promised behaviour holds, not that a sketch was followed.

- **title** — specific, naming the module, the change and the reason. ✓ `"Fix commit-capture regex to handle git -C <path> commit"`. ✗ `"fix gate"`, `"run tests"`.
- **motivation** — why, not what: the consequence of not doing it, and the surprise if there was one.
- **resolution** — verifiable behavioural outcomes. Name a file or module only when it constrains scope; otherwise it belongs in `files`. Progress is derived from this list.
- **files** — the files expected to be touched; `tasks__context` and grooming read it.
- **tags** — free-form kind and area.
- **notes** — anything that fits no field, including concept slugs found below.

## Scope

The scope is set once at `tasks__create`, from the first source that applies (see [docs/scope-graph.json](../../../docs/scope-graph.json)):

1. `repo=` — a repo path or scope value. **Pass it whenever the task's repo is not the one the session started in.**
2. `files`, when every absolute path in it sits in one git repo. Relative paths don't count.
3. The directory the taskfw server was **launched** in — the fallback, wherever the session began, not where you have since `cd`'d.

The response carries `scope` and `scope_source` (`explicit` / `files` / `server_cwd`). If it says `server_cwd` and that is not the task's repo, fix it with `tasks__update(task_id, scope="git:<host>/<path>")` using that repo's real git remote.

## Checklist, updating, linking

```python
tasks__log_skill_invocation(skill="task-create/check-item", task_id=task_id)
tasks__check_item(task_id, index=0, done=True)    # zero-based
tasks__log_skill_invocation(skill="task-create/update", task_id=task_id)
tasks__update(task_id, motivation="...", resolution=["..."], tags=["..."])
tasks__log_skill_invocation(skill="task-create/link", task_id=from_id)
tasks__link(from_id, to_id, rel="depends_on")     # idempotent
tasks__unlink(from_id, to_id, rel="depends_on")   # omit rel to remove all
tasks__edges(task_id)                             # both directions
```

Every `tasks__update` field is replace, not append: pass only what changes, and to add one checklist item pass the whole list. Progress is computed on read; there is no progress field.

Link vocabulary (checked on `tasks__link`, not `tasks__unlink`, which always removes an existing edge; an unrecognised relation is rejected): `depends_on`, `blocks`, `relates_to`, `duplicates`, `removes`, `implements`, `supersedes`, `reverts`, `writes_to`, `extends`. Record sequencing as edges, not only prose.

## Concept lookup

Where the repo has a concept store, check which concepts cover the files the task touches and note the slugs in `notes` or `tags`:

```python
tasks__log_skill_invocation(skill="task-create/concept-lookup", task_id=task_id)
concept__list(repo="<abs repo path>")
concept__search(repo="<abs repo path>", query="<module or idea>")
```

Rows are slim (name, module, description); match on `module`, and `concept__get` a slug only for its contracts or invariants. `repo` is always required. Skip silently if there is no store.

## Rules

- **An epic cannot have a parent** — the only structural rule. A denial returns `{"error": ..., "rule": ...}`; `rule` names which one fired.
