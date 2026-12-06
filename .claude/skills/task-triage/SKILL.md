---
name: task-triage
description: Pick the next task to work on and sweep the open list for blocked, stale, duplicate or orphaned tasks. Use at the start of a work block, between tasks, after a batch of creates, or when the user runs /task-triage. Ends by handing one task to /task-grooming.
user-invocable: true
doc: docs/methodology/06-triage.md
repo: ~/workspace/task-framework/.claude/skills/task-triage/SKILL.md
deployed: ~/.claude/skills/task-triage/SKILL.md
---

Grooming removes uncertainty about one task. Triage decides which one.

The reasoning lives in [06-triage.md](../../../docs/methodology/06-triage.md).

```
/task-triage  →  /task-grooming  →  implement  →  /task-introspection
```

Not for mid-task work (use `tasks__context`) or when the user already named the task (go straight to `/task-grooming task:<id>`).

## Step 1 — Read the board

```python
tasks__log_skill_invocation(skill="task-triage/step-1-read")
tasks__active()                       # a task already in flight? say so and stop unless told to switch
tasks__list(status="open,blocked", scope=<scope>, limit=200)
```

Pick the scope first: `""` is this project only, `"all"` is every project. Ask if the user did not say. Then read the answer before trusting it:

- `truncated` present means rows were cut, and rows come newest first, so the stale tasks are the ones lost. Raise `limit` or narrow the scope until it is absent.
- `unscoped_not_listed` present means tasks with no recorded scope also matched and are not in the list. Name them to the user.

Pull `tasks__context` only for the few candidates you are seriously weighing. Reading every task's bundle is the cost this skill exists to avoid.

## Step 2 — Classify, don't rank yet

Put each task in exactly one bucket, with the evidence:

| Bucket | Test |
|---|---|
| **blocked** | `tasks__edges` shows `depends_on` an unfinished task, or a grooming open question has `blocking: true` |
| **duplicate** | `tasks__search(query=<title words>, scope="all")` finds another task doing the same work |
| **stale** | untouched for a long time and its motivation no longer holds (check the files and the code, not just the age) |
| **orphan** | no parent, no links, no recent activity, and no motivation |
| **ready** | none of the above |

A task whose status says `open` but is really blocked is the common find. Fix the status; do not leave it for the next reader to rediscover.

## Step 3 — Rank the ready tasks

In order of weight:

1. **Consequence of waiting.** `motivation` names what breaks without it. A live failure outranks a nicety.
2. **Unblocks others.** `tasks__edges` shows how many tasks `depends_on` it.
3. **Already groomed.** Grooming present with no blocking open question is cheaper to start than ungroomed.
4. **Same epic as the last finished task.** Context is still warm.

Do not rank on effort alone. Name the top candidate and the runner-up, and say in one line why the first won.

## Step 4 — Persist, then hand off

Everything here uses existing fields. `tags` and `notes` are replace-not-append, so read the current value first and send the full new list.

```python
tasks__log_skill_invocation(skill="task-triage/step-4-persist", task_id=<chosen>)
# one task carries `triage-next`: find the holder, remove it there, add it to the chosen one
tasks__search(query="triage-next", scope="all")   # rows carry no tags: candidates only
tasks__get(task_id=<each match>)                  # the holder is the one whose tags contain "triage-next"
tasks__update(task_id=<previous>, tags=[...without "triage-next"])
tasks__update(task_id=<chosen>,   tags=[...existing, "triage-next"])
tasks__add_decision(task_id=<chosen>, decision="Triage <date>: chosen over <runner-up> because <reason>.")
# blocked tasks
tasks__update(task_id=<t>, status="blocked", notes="<existing notes>\nBlocked on task:<id>: <why>")
# duplicates
tasks__link(from_id=<t>, to_id=<owner>, rel="duplicates")
```

**Abandoning is the user's call.** List each stale, orphan or duplicate task with its evidence and a one-line proposal, and wait. Set `status="abandoned"` only on an explicit yes, with a `resolution` line saying why. Never abandon in the same pass that proposes it.

Finish by telling the user the one task to groom and offering `/task-grooming task:<id>`. Do not start grooming unasked.

## Rules

- **Read-only until Step 4.** Classification and ranking change nothing.
- **At most one task carries `triage-next`.** Search also matches titles and notes, so confirm with `tasks__get` before treating a match as a holder. Two holders means the last triage did not clean up.
- **The `triage-next` tag is the only durable pointer.** `tasks__active` is in-memory and is cleared by introspection, so do not rely on it across a restart.
- **State outcomes plainly**, including "nothing to triage, the board is clean."
- If nothing is ready, say so and name what unblocks the nearest task.
