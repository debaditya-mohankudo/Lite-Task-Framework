---
name: task-framework
description: Start or resume a task using taskfw. Creates a task, activates it for the workspace, and explains the lifecycle. Use when the user runs /task-framework or asks to work on a task with tracking.
user-invocable: true
doc: docs/methodology/01-framework.md
repo: ~/workspace/task-framework/.claude/skills/task-framework/SKILL.md
deployed: ~/.claude/skills/task-framework/SKILL.md
---

The entry point for work that will take more than one step. **The reasoning lives in [01-framework.md](../../../docs/methodology/01-framework.md);** this file is what to call, in what order.

**Nothing is injected.** Activating a task does not make its context appear: call `tasks__context` explicitly. `tasks__set_active` names the task once; after that, ask `tasks__active()`.

```
create ──▶ groom ──▶ implement ──▶ finish ──▶ introspect
```

Hierarchy and fields are in [/task-create](../task-create/SKILL.md). Statuses: `open`, `blocked`, `done`, `abandoned`; the last two are terminal.

## Starting work

### 1. Decompose, if it genuinely splits

```python
tasks__log_skill_invocation(skill="task-framework/step-1-decompose")
```

If the work has two or three distinct sequential phases, propose the split and get the user's confirmation before creating anything. Where the repo has a concept store, `concept__list(repo=...)` first and let module boundaries guide the split; a split against a documented boundary is a signal to reconsider. One coherent piece of work is one task.

### 2. Create

```python
tasks__log_skill_invocation(skill="task-framework/step-2-create")
tasks__create(title="...", epic=True, motivation="...")            # if grouping
tasks__create(title="...", parent="<parent id>", motivation="...",
              resolution=["step one", "step two"], files=["a.py"], tags=["area"])
```

### 3. Groom before writing code

```python
tasks__log_skill_invocation(skill="task-framework/step-3-groom", task_id=task_id)
```

Run [/task-grooming](../task-grooming/SKILL.md) with `task:<id>` or `epic:<id>`. Skip only for trivial single-task work.

### 4. Pull context

```python
tasks__log_skill_invocation(skill="task-framework/step-4-activate", task_id=task_id)
tasks__context(task_id)      # ← you must call this
```

`tasks__create` already set the task active; there is no separate `tasks__set_active` step. If you are resuming an older task not created this session, call `tasks__set_active(task_id)` first. Confirm to the user: `Task <id> active — <title>`.

### 5. Work

```python
tasks__log_skill_invocation(skill="task-framework/step-5-work", task_id=task_id)
```

Follow [/task-implementation](../task-implementation/SKILL.md). Tick items and record decisions as they happen:

```python
tasks__check_item(task_id, index=0, done=True)
tasks__add_decision(task_id, "Chose X over Y because Z.")
```

Find code with Read, Grep and Glob; the framework ships no code search.

### 6. Commit

```python
tasks__log_skill_invocation(skill="task-framework/step-6-commit", task_id=task_id)
```

Commit with `/commit`, which puts `task:<id>` in the message. Check that `tasks__context` shows the sha under `commits`; if it is missing (a commit made by hand outside a Claude session), call `tasks__add_commit(task_id, sha, repo)`. `python -m taskfw.backfill` re-derives any missed link from git history.

### 7. Finish, then introspect

```python
tasks__log_skill_invocation(skill="task-framework/step-7-finish-then-introspect", task_id=task_id)
tasks__finish(task_id, reason="what actually shipped")
```

Then run [/task-introspection](../task-introspection/SKILL.md) — the step that makes the next task cheaper, and the easiest to skip.

## Resuming

```python
tasks__log_skill_invocation(skill="task-framework/resuming")
tasks__active()        # what was I on?
tasks__phase(task_id)  # grooming, implementation, or introspection
tasks__context()       # the whole bundle for it
```

For an older task not created this session, `tasks__set_active(task_id)` first.

### Cold start only: read what actually ran

Do this **only when the context window is clean** (a new session, or right after `/clear`) and the task had work in an earlier session. If this conversation already holds the task's history, skip it.

```python
tasks__log_skill_invocation(skill="task-framework/cold-start-event-log", task_id=task_id)
```

```bash
mac hooks server_memory --n-events 300
```

`tasks__context` holds decisions and commits, not what ran; the event log has the user's prompts and tool calls with results (no assistant turns). Filter it for the task id and the commands in question to see where the last session stopped, what was tried, and evidence for grading. It applies to any phase you resume into. The output is large: save it and filter with Python, not one long grep regex.

## Invoked with no task description

```python
tasks__log_skill_invocation(skill="task-framework/invoked-with-no-task-description")
tasks__list()
```

Display open tasks and ask which to activate, or whether to create a new one.

## Rules

- **Call `tasks__context` after activating.** Activation alone tells you nothing.
- **No session id anywhere:** the active task is scoped to the workspace.
- Create a task when the work will outlive the conversation, someone will want to know why the code looks like this, or it will be handed off; not for three trivial steps.
- Mark tasks done promptly.
