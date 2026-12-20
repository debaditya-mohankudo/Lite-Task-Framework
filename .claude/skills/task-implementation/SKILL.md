---
name: task-implementation
description: Engineering execution philosophy for active tasks. Stay in scope, log decisions as they happen, remove failure modes rather than policing them, and finish decisively. Use while working, after /task-grooming and before /task-introspection.
user-invocable: true
model: sonnet
doc: docs/methodology/04-implementation.md
repo: ~/workspace/task-framework/.claude/skills/task-implementation/SKILL.md
deployed: ~/.claude/skills/task-implementation/SKILL.md
---

Grooming removed the uncertainty. This is about not reintroducing it. The reasoning lives in [04-implementation.md](../../../docs/methodology/04-implementation.md).

```
/task-grooming  →  implement (this skill)  →  /task-introspection
```

In effect for any active task. Also reach for it when the user says "just implement it", or when work is drifting — repeated searches, expanding scope, debugging without a hypothesis.

## Start

Use the supplied `task_id`; if none was given, read `tasks__active()` rather than guessing. `tasks__set_active` is a single in-memory pointer, not a stack: a task you displace is not restored, so note where you left it if you are stepping away from one.

```python
tasks__set_active(task_id)
tasks__log_skill_invocation(skill="task-implementation/start", task_id=task_id)
tasks__context(task_id)     # read the grooming findings before writing code
```

## Working rules

- **Specify first when the output shape is the hard part.** If the difficulty is what a thing returns, write the contract in prose (sections, ordering, limits, failure behaviour) before implementing, and test against it.
- **Be behavioural.** Lead with what a caller can observe — outcome, boundaries, failure behaviour, invariants. Add implementation detail only where it changes an observable promise or is needed for safety, clarity or an established convention.
- **Remove a failure mode rather than police it.** Before writing a check, ask whether the bad state needs to be representable at all (derive on read, delete the destructive path, type the field).
- **Stay in scope.** Record adjacent improvements as new tasks.
- **Surprises:** stop and write it down before continuing — in a decision, in `notes`, or for introspection.

## Log decisions as they happen

```python
tasks__log_skill_invocation(skill="task-implementation/decision", task_id=task_id)
tasks__add_decision(task_id, "Chose X over Y because Z.")
```

At the moment, not at the end. Log one when you chose between real alternatives, rejected the obvious approach, were forced by a constraint, or did something that will look wrong to someone who was not there.

## Check off deliverables as they land

```python
tasks__log_skill_invocation(skill="task-implementation/check-item", task_id=task_id)
tasks__check_item(task_id, index=..., done=True)
```

The moment an item is done, not batched before `tasks__finish`. If one cannot be checked off (a decision is open, or what it asked for changed), leave it unchecked and log why with `tasks__add_decision` or in `notes`.

## The loop

```python
tasks__log_skill_invocation(skill="task-implementation/the-loop", task_id=task_id)
```

Understand (search while uncertain, stop once you know enough) → think (smallest next change, expected outcome, how to validate) → implement (existing abstractions; no unrelated cleanup) → validate immediately, never building on an unverified assumption → reflect, and replan if reality differed. Warning signs: repeated searches or edits without progress, expanding scope, unrelated refactoring, changes without validation, debugging without a hypothesis, polishing after the objective is met.

## Tests

Test the contract, not the implementation. Test what fails silently — logging, fail-open paths, idempotence. Verify against reality where cheap (a real temporary git repo, a live end-to-end run). When a test fails, decide which side expresses the intended behaviour and fix the other; if the design was right, add a test pinning the interaction.

## Read the logs before you close

```python
tasks__log_skill_invocation(skill="task-implementation/check-logs", task_id=task_id)
tasks__logs(limit=100)   # scan the messages
```

Look for `tool=<name> ERROR <Type>: <msg>` (a call raised and you may have carried on from a result that never existed), `DENY` / `REFUSE` (a rule refused something you may have read as a no-op), and `check_item … waited=<n>s`.

**Do not use `tasks__logs(level="ERROR")` to find failed tool calls.** It comes back nearly empty and reads as clean: failures are logged at level **INFO** (`tool_called.__exit__` in `taskfw/dispatcher/chassis.py`), with ERROR only inside the message; `REFUSE` lines likewise. Pull recent rows and scan them, filtering by `logger` for one subsystem.

## Finish

Commit first with `/commit`, which cites `task:<id>`; a host hook may link the commit. Check that `tasks__context` shows the sha under `commits`; if not, call `tasks__add_commit(task_id, sha, repo)` (`python -m taskfw.backfill` rebuilds missed links). Never cite a task the work does not belong to.

```python
tasks__log_skill_invocation(skill="task-implementation/finish", task_id=task_id)
tasks__finish(task_id, reason="what actually shipped")
```

The checklist should already be checked off; this closes the task, it does not reconcile it. Finished means implemented, validated, and remaining risks recorded. State outcomes plainly: if tests fail or a step was skipped, say so. A `reason` that overstates what landed is worse than none.
