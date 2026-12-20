---
name: task-grooming
description: Pre-implementation grooming pass. Removes uncertainty before implementation by pulling context, verifying premises, and recording falsifiable risks. Invoke with /task-grooming, /task-grooming task:<id>, or /task-grooming epic:<id>.
user-invocable: true
doc: docs/methodology/03-grooming.md
repo: ~/workspace/task-framework/.claude/skills/task-grooming/SKILL.md
deployed: ~/.claude/skills/task-grooming/SKILL.md
---

Grooming exists to **remove uncertainty before implementation**, so coding can begin without another planning pause. The reasoning lives in [03-grooming.md](../../../docs/methodology/03-grooming.md); this file is the operational pass.

> **Do we understand this task, the existing behaviour, consequences, unknowns, risks, and complexity well enough to make an informed implementation decision?**

Grooming is done when the answer is yes, or when what blocks a yes is named. Size the digging to the task: a one-line config change and a cross-service change differ.

## Input resolution

| Invocation | Action |
|---|---|
| `/task-grooming` | `tasks__list()`, ask which to groom |
| `/task-grooming task:<id>` | Groom one task |
| `/task-grooming epic:<id>` | Groom the open children — `tasks__list(parent="<epic id>")` |
| `/task-grooming task:<a> task:<b>` | Groom the explicit list |

## Step 0 — Log the invocation and activate

```python
tasks__log_skill_invocation(skill="task-grooming/step-0-log-invocation", task_id=task_id)
tasks__set_active(task_id)
```

Once per task_id in a batch, before Step 1; the next activation replaces the previous one.

## Step 1 — Pull the context

```python
tasks__log_skill_invocation(skill="task-grooming/step-1-pull-context", task_id=task_id)
tasks__context(task_id)
```

Not optional: nothing is injected. The bundle holds the task, decisions, prior grooming, graph, commits, and approximate `related` and `lessons`. If `truncated` is present, pull those sections individually rather than assuming they were empty. Batches are just a loop of these calls.

Once per pass, also pull how grooming has been predicting here:

```python
tasks__grooming_accuracy(scope="<scope from the bundle>")
```

If `wrong` risks cluster in one kind, write fewer of that kind and settle them in `clarifications`.

## Step 2 — Treat prior grooming as a draft

```python
tasks__log_skill_invocation(skill="task-grooming/step-2-treat-prior-grooming", task_id=task_id)
```

Revise the bundle's `grooming`, do not start blank: carry forward what holds, revise what changed, drop what is resolved, add what is new. A graded risk is carried forward automatically if omitted, keyed by `id`; reword a risk by keeping its `id`.

## Step 3 — Investigate

```python
tasks__log_skill_invocation(skill="task-grooming/step-3-investigate", task_id=task_id)
```

No fixed checklist. Useful tools:

```python
concept__list(repo="<abs repo path>")
concept__search(repo="<abs repo path>", query="<module or idea>")
concept__get(repo="<abs repo path>", name="<slug>")
concept__uncovered(repo="<abs repo path>", modules=["<file>", "..."])
```

`concept__get` every row whose module the task touches: contracts and invariants are only in the full record. Anything a concept surfaces goes in `prior_art` with its slug. `repo` is required; skip silently if the repo has no store.

If `lessons` is truncated, empty or thin for familiar ground, search directly with `task_memory__recall(query="<module, symptom, or idea>")`. Treat a `disputed` or `contradicted` lesson as a claim to check. When this task confirms or contradicts one, grade it:

```python
task_memory__link(slug="<lesson slug>", task_id=task_id, relation="confirmed_by")  # or "contradicted_by"
```

**Verify premises.** For every claim the plan rests on ("X is the authoritative file", "Y calls Z", "this duplication is accidental"), spend one concrete step — read the file, grep callers, check `git log`, inspect the running system — including premises you wrote yourself. Where a claim is contested enough that a later reader must trust it without re-checking, label it with one of fact, inference, assumption, unknown — `fact` is read and confirmed, `inference` implied but not stated, `assumption` believed but unverified, `unknown` flagged but unchecked.

**Name the blast radius.** For every symbol or file the plan changes, ask what depends on it — callers, subclasses, serialised formats, tests asserting current behaviour — and whether it could observe a change. Where the answer is "possibly", each lean has its own home, and none is `hidden_assumptions`, which is never graded:

- **You expect it to break** → a `risk` naming the bad outcome and mechanism.
- **Safe, and a read or run can show it now** → settle it; write the answer in `clarifications`.
- **Safe, but only the finished change can show it** → a verification item in `resolution`.

Never file a safety belief ("X will not affect Y") as a risk: when it holds, it is graded `wrong`.

**Anything about the code or data as it stands is a read, not a prediction** — whether a test asserts the behaviour, a reader of a key exists, a file or DB exists, a regeneration is byte-identical. Read, grep or run it and record the answer in `clarifications`, naming what you read. A risk whose text contains the fact that settles it was never a risk; keep risks for what only the change can reveal (runtime behaviour a caller sees, performance, how existing data migrates).

**Settle runtime guesses with a cheap experiment — a gate, not advice (task:bd523953).** A guess about how something behaves when run ("the import fails on this machine", "this needs Full Disk Access", "the eval starts below 90%") that fits the boundary and takes under about a minute: run it now, record the result in `clarifications`, drop the risk. A runtime risk that stays must say in its own text why it was not run (too slow, outside the boundary, or only the finished change can run it); without that clause it is not a risk. Run the project's test suite once too, and record failures that exist before the change. Boundary: read-only commands, scratch files, the existing test suite, dry-run or `--check` modes — never anything that sends, writes user data, deletes, or changes system state; an experiment needing one becomes an `open_question` for the user.

**A deletion has a second radius.** For every symbol the plan *deletes*, list what it reads (imports, constants it compares against, helpers only it calls) and grep each for a surviving reader, excluding the deleted code and its own tests. A mention in `ontology/`, `concept_store/` or `models/` describes code and does not count as a reader. Anything left with no reader goes into the plan now; anything kept on purpose gets a written reason.

Judge duplicates, orphans and blockers from the task graph, not search hits alone; if `related` looks thin, `tasks__search(query="<module or symptom>")`. Consolidate duplicate ownership with `tasks__link(..., rel="duplicates")`, but never abandon a task unilaterally — surface it to the user.

## Step 4 — Write findings

```python
tasks__log_skill_invocation(skill="task-grooming/step-4-write-findings", task_id=task_id)
tasks__update(task_id, grooming={
    "clarifications":         ["..."],
    "hidden_assumptions":     ["..."],
    "open_questions":         [{"question": "...", "blocking": False}],
    "risks":                  [{"text": "...", "graded": None}],  # "id" is assigned for you
    "prior_art":              ["..."],
    "suggested_improvements": ["..."],
    "other":                  ["..."],   # anything the fields above don't anticipate
})
```

The shape is typed: an unknown key is refused. `hidden_assumptions` is something believed and left unverified; `open_questions` is something known to be unknown (`blocking: true` when work cannot start without the answer). Add an entry only where the distinction changes what happens next.

`grooming` merges per key: a key you pass replaces that key, a key you omit is unchanged. **Clear a fully-resolved key with `[]`**, or its stale findings stay live; a finding worth keeping only as history moves to `prior_art`. Fixing the checklist, `files` or `motivation` is repair and encouraged; findings go in `grooming`. A task is groomed when its `grooming` is non-empty — there is no flag. If nothing needs changing, still write the findings and say "ready as-is".

## Risks must be falsifiable

Introspection grades every risk (`materialized`, `avoided`, `wrong`), so an ungradeable one is noise. ✅ "Choosing the storage format will stall this — JSON column versus normalised tables is unresolved and the query patterns are unknown." ❌ "There may be unknowns." Before writing one, check that it:

- **names a bad outcome you expect**, not a belief that things will be fine;
- **cannot be settled by a read or run now** — if it can, do that and write a clarification;
- **will be visible to this task's introspection** — a prediction about a later task or about how someone will behave afterwards goes in `other` or a follow-up task's motivation.

If a risk names its own check ("falsifiable by listing X after the change"), add that check as a `resolution` verification item too: implementation reads the checklist, not the risk text (task:685aab32).

## Step 5 — Report

```python
tasks__log_skill_invocation(skill="task-grooming/step-5-report", task_id=task_id)
```

```
✓ task:abc — ready  (title)
⚠ task:def — 2 gaps: file paths missing, decision needed: storage format
⚠ task:ghi — duplicates task:xyz on tools/db.py

N tasks groomed — M ready, K need updates.
```

Do not deactivate: the task stays active through implementation until `tasks__add_introspection` clears the pointer. Grooming is not starting — do not leave a task half-implemented because grooming went well.
