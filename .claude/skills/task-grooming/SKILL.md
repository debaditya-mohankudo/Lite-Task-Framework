---
name: task-grooming
description: Pre-implementation grooming pass. Removes uncertainty before implementation by pulling context, verifying premises, and recording falsifiable risks. Invoke with /task-grooming, /task-grooming task:<id>, or /task-grooming epic:<id>.
user-invocable: true
doc: docs/methodology/03-grooming.md
repo: ~/workspace/task-framework/.claude/skills/task-grooming/SKILL.md
deployed: ~/.claude/skills/task-grooming/SKILL.md
---

Grooming is not for making a task prettier. It is for **removing uncertainty before implementation**, so coding can begin without another planning pause.

The reasoning lives in [03-grooming.md](../../../docs/methodology/03-grooming.md). This file is the operational pass.

Everything below is in service of one question:

> **Do we understand this task, the existing behaviour, consequences, unknowns, risks, and complexity well enough to make an informed implementation decision?**

Grooming is done when the answer is yes — not when every field has been filled in. A "no" is a legitimate outcome too, as long as what's blocking a "yes" is named. Use judgement about what "well enough" requires for this task; a one-line config change and a cross-service behaviour change do not need the same amount of digging.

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

One call each, before Step 1. Active status is ephemeral and in-memory (task:f5ace343) — it marks "this is the task currently being worked on," which is true for the duration of a grooming pass. If grooming a batch, log and activate once per task_id in the loop; the next task's activation simply replaces the previous one.

## Step 1 — Pull the context

```python
tasks__log_skill_invocation(skill="task-grooming/step-1-pull-context", task_id=task_id)
tasks__context(task_id)
```

Nothing is injected, so this call is not optional and there is no activation step that substitutes for it. Reading the task alone is not grooming — the graph and the neighbours are most of the signal.

The bundle returns the task, decisions, prior grooming, parent/children/edges, commits, and full-text neighbours. If `truncated` is present, sections were dropped for space — pull them individually rather than assuming they were empty.

Once per pass — not once per task — also pull how grooming has been predicting in this repo:

```python
tasks__grooming_accuracy(scope="<scope from the bundle>")
```

It is the same aggregate for every task in a batch, so call it once before the loop. Read it for the pattern, not the score: if `wrong` risks cluster (e.g. "a test will break"), write fewer of that kind this pass and settle them in `clarifications` instead.

**Batching is not a problem here.** There is no per-task activation cost and nothing to wait a turn for, so grooming twenty tasks is twenty `tasks__context` calls in a loop. No batch-size escape hatch is needed, and none exists — if grooming a large epic ever feels like it needs one, something else has gone wrong.

## Step 2 — Treat prior grooming as a draft

```python
tasks__log_skill_invocation(skill="task-grooming/step-2-treat-prior-grooming", task_id=task_id)
```

The bundle's `grooming` section holds the last pass. **Revise it; do not start from a blank page.** Carry forward what still holds, revise what changed, drop what is resolved, add what is new.

A risk already graded `avoided` or `materialized` is evidence about what actually held up — the most expensive information in the task. `tasks__update` carries a graded risk forward automatically if a re-groom omits it, keyed by the risk's `id` rather than its text (task:f24be6e4) — reword a risk by keeping its `id` and its history follows.

## Step 3 — Investigate

```python
tasks__log_skill_invocation(skill="task-grooming/step-3-investigate", task_id=task_id)
```

Do whatever it takes to answer the guiding question — no fixed checklist, because the right investigation depends on the task. Tools commonly worth reaching for:

```python
concept__list(repo="<abs repo path>")
concept__search(repo="<abs repo path>", query="<module or idea>")
concept__get(repo="<abs repo path>", name="<slug>")
concept__uncovered(repo="<abs repo path>", modules=["<file>", "..."])
```

`concept__list` and `concept__search` return slim rows (name, module, short description). `concept__get` every row whose module the task touches, even if its description looks irrelevant: contracts and invariants are only in the full record, and a search can match on text the row does not show.

`repo` is always required for concept tools; skip silently if the repo has no store. Anything a concept surfaces (an invariant, a contract, a gap no concept covers) goes in `prior_art` with the slug.

The bundle's `lessons` section is approximate and the first thing trimmed. If `lessons` is listed in `truncated`, or came back empty or thin for a task that plainly touches familiar ground, search loop memory directly:

```python
task_memory__recall(query="<module, symptom, or idea>")
```

Every lesson carries a `standing`; treat `disputed` or `contradicted` as a claim to check, not a fact. When this task's investigation confirms or contradicts a lesson, record it — that is the lesson's grade:

```python
task_memory__link(slug="<lesson slug>", task_id=task_id, relation="confirmed_by")  # or "contradicted_by"
```

For every claim the task's plan rests on — "X is the authoritative file", "Y calls Z", "this is the production path", "this duplication is accidental" — **spend one concrete verification step before accepting it.** Read the file. Grep for callers. Check `git log`. Inspect the running system. This applies as much to a premise you wrote yourself an hour ago as to one you inherited — self-authored premises are exactly as unexamined and feel more trustworthy, which makes them worse.

**Name the blast radius.** For every symbol or file the plan changes, ask what already depends on it — callers, subclasses, serialised formats, tests that assert the current behaviour — and whether the change could alter what that dependent observes. Where the answer is "possibly", decide which way you lean, because each lean has a different home — and none of them is `hidden_assumptions`, which is never graded, so a regression parked there is invisible:

- **You expect it to break** → a `risk` naming the bad outcome and its mechanism ("dropping the 'Work' default makes `mac calendar add_event` fail on machines without that calendar").
- **You believe it is safe, and a read or run can show it now** → settle it and write the answer in `clarifications`.
- **You believe it is safe, but only the finished change can show it** → a verification item in `resolution` ("vault_rag query output is unchanged after the lazy import"). Implementation ticks it or fails it in plain sight.

Never file a safety belief ("X will not affect Y", "the suite stays green") as a risk. When it holds, introspection grades the bad event that did not occur — `wrong` — so a correct belief is scored as a miss: 12 of 34 `wrong` risks in the 2026-10-26 baseline were exactly this (task:25ab1953). Size the pass to the task — a one-line config change has almost no radius; a change to a shared type or a public tool signature has a lot.

**Anything about the code or data as it stands now is a read, not a prediction.** Whether a test asserts the behaviour being changed, whether a reader of a key exists, whether a file or on-disk DB exists, whether a regeneration is byte-identical, whether a field is redacted — read it, grep it, or run it, and record the answer in `clarifications`, naming what you read. If you find yourself writing the settling fact inside a risk's text, it was never a risk. A risk is for what only the change itself can reveal — what a caller will observe at runtime, how something performs, how an existing database migrates. (task:c0c5ff5f: 4 of 5 `wrong` risks were "an existing test will break". In the task:25ab1953 baseline the rule was in force and 13 `wrong` risks were still one read from settled — only 2 of them about tests.)

**Settle runtime guesses with a cheap experiment — a gate, not advice (task:bd523953).** "The import will fail on this machine", "this needs Full Disk Access", "the eval starts below 90%", "pandas warns on stderr" — a guess about how something behaves when run is usually one short run from a fact. If it fits the boundary below and takes under about a minute, run it now, record the result in `clarifications`, and drop the risk. A runtime risk that stays must say in its own text why it was not run (too slow, outside the boundary, or only the finished change can run it); without that clause it is not a risk. 9 of 34 `wrong` risks in the baseline were such guesses, and a 5-second `ps` check in task:e0ce873e's grooming found a zombie case that reading the code did not. Run the project's test suite once, too, and record any failures that exist before the change: four missed surprises in the baseline were "the suite was already failing and nobody had a baseline". Experiments stay inside a boundary: read-only commands, files under scratch, the existing test suite, dry-run or `--check` modes. Never a verb that sends, writes user data, deletes, or changes system state — an experiment that needs one becomes an `open_question` for the user.

**A deletion has a second radius, pointing the other way.** For every symbol the plan *deletes*, list what it reads — its imports, the constants it compares against, helpers only it calls — and grep each for a reader that survives, leaving out the deleted code and its own tests. A mention in `ontology/`, `concept_store/`, or `models/` describes code rather than using it, so it does not count as a reader. Anything left with no reader goes into the plan now; anything kept on purpose gets a written reason. (task:a8394f74 deleted `check_event_kind` but planned to keep `TASK_EVENT_KINDS`, its only input, which then had no reader; the dead constant surfaced only at commit time.)

When a claim is contested enough that a future reader would need to trust it without re-checking, say plainly how well-supported it is: `fact` (read and confirmed), `inference` (implied but not stated), `assumption` (believed, unverified), or `unknown` (flagged, not yet checked). Most claims don't need the label spelled out — only the ones where the distinction changes what happens next.

Consult the task graph rather than search hits alone when judging whether this is a duplicate, an orphan, or blocked on something else. If the bundle's `related` section was truncated or looks thin, search directly before calling a task unique: `tasks__search(query="<module or symptom>")`. This is the same fallback `task_memory__recall` provides for `lessons`. If another task owns the same work, consolidate to one owner and link the rest with `tasks__link(..., rel="duplicates")` — but don't abandon a task unilaterally; surface it to the user first.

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

The shape is typed (`taskfw/grooming.py`): an unknown key, on grooming or on a risk or open question, is refused. A thought that fits none of the fields goes in `other` as free text rather than under a new key.

`hidden_assumptions` is something believed and left unverified. `open_questions` is something known to be unknown, with `blocking: true` when work cannot start without an answer. Only add an entry where the distinction changes what happens next — a task that never had a genuine open question doesn't need an empty list, but one whose earlier questions are now all answered does: send `[]`, or they stay live.

`grooming` merges per key — a key you pass replaces that key, a key you omit is left unchanged (task:adc1353b), so **clear a fully-resolved key with `[]`**; omitting it keeps stale findings live. Only the latest pass is kept. That is about **storage, not authorship**: the object you pass should be the edited revision from Step 2. If a prior finding is worth keeping as history rather than as a live finding, put it in `prior_art`.

Fixing the checklist, `files`, or `motivation` itself is fine and encouraged — that is repair, not annotation. Findings go in `grooming`; repairs go in the fields they repair.

There is no `mark_groomed` flag and no `groomed_at` column. A task is groomed when its `grooming` is non-empty — the presence of the findings *is* the signal, so there is nothing to keep in sync.

## Risks must be falsifiable

Introspection grades every risk, so a risk that cannot be graded is noise.

> ✅ "Choosing the storage format will stall this — JSON column versus normalised tables is unresolved and the query patterns are unknown."
>
> ❌ "There may be unknowns."

The first can be graded `materialized`, `avoided`, or `wrong`. The second cannot be graded at all, and so teaches nothing. `tasks__grooming_accuracy` counts the ungradeable ones against you.

Falsifiable is necessary, not enough. Before writing a risk, check three things:

- **It names a bad outcome you expect**, not a belief that things will be fine — see the blast-radius split above.
- **Nothing you can run or read now would settle it.** If something would, do it and write a clarification instead.
- **This task's introspection will see it.** A prediction about a later task, or about how a person or agent will behave afterwards, is not a risk here. Put it in `other`, or in a follow-up task's motivation. If one is filed anyway, introspection can only grade it `wrong` / `not-observed`.

If the risk names its own check ("falsifiable by listing X after the change"), add that check as a `resolution` verification item too. Implementation reads the checklist, not the risk text, so a check that exists only inside the risk gets run at grading time, after the bug has shipped (task:685aab32: the declared-vs-inferred cadence listing was never run, and five daily price series shipped as never-overdue `event`).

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

Do not deactivate here. A task stays active from `tasks__create` through its introspection pass (task:1105f979, task:2d24165a) — grooming is a middle leg, not the end, and `tasks__add_introspection` is the only thing that clears the pointer. If you groomed a batch, just leave the last one active; implementation's `tasks__set_active` replaces it when work starts.

## Rules

- **`tasks__context` is mandatory.** There is no activation that fetches it for you.
- **Grooming is not starting.** A groomed task is not necessarily one under active *implementation*. Activating it here just marks "this is the task in hand"; the pointer stays on it past the end of grooming, into implementation, and is only released when introspection is recorded (task:2d24165a) — do not leave the task half-implemented because grooming went well. There is no task *status* to reset — grooming never changed it.
- **Revise the prior grooming; do not overwrite it blind.**
- **Every risk must be falsifiable.**
- **What the change could break is never a `hidden_assumption`** — that is never graded, so a regression left there never reaches introspection. It is a risk if you expect the break, a clarification if a read or run settles it now, and a `resolution` verification item if only the finished change can show it.
- **Settle what can be settled now.** A read, grep, or boundary-respecting experiment beats a prediction.
- **Do not abandon a task unilaterally.** If it looks like a duplicate or orphan worth abandoning, surface it to the user first.
- If nothing needs changing, still write the findings and say "ready as-is".
