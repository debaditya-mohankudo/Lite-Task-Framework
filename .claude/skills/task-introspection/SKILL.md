---
name: task-introspection
description: Post-task retrospective that improves the engineering system. Grades grooming's predictions, captures unlogged decisions, and evolves concepts and skills so the next execution is cheaper. Use when the user says /task-introspection or "retrospect on task:<id>".
user-invocable: true
doc: docs/methodology/05-introspection.md
repo: ~/workspace/task-framework/.claude/skills/task-introspection/SKILL.md
deployed: ~/.claude/skills/task-introspection/SKILL.md
---

The purpose is not to remember the past. It is to make the **next** execution better. The reasoning lives in [05-introspection.md](../../../docs/methodology/05-introspection.md).

This step closes the loop and is the easiest to skip; skipping it makes grooming decorative, because ungraded predictions teach nothing.

## Step 1 — Identify the task

Use the supplied id, or the most recently finished task.

```python
tasks__log_skill_invocation(skill="task-introspection/step-1-identify-task", task_id=task_id)
tasks__context(task_id)
```

The bundle holds the task, decisions, the grooming being graded, the graph and the commits.

## Step 2 — Gather what the bundle does not hold

```python
tasks__log_skill_invocation(skill="task-introspection/step-2-gather-more", task_id=task_id)
```

To see the diffs: `git log --grep "task:<id>" --oneline -p --max-count=5`. If that is empty because commits were never tagged, fall back to `git log --since=<task created_at> -- <files from the task>`. Never let this step come up silently empty.

**Link any commit the bundle is missing.** A host hook may link commits made inside a session, but not ones typed in a terminal or that it missed. For every sha `git log --grep` surfaces that is not in `commits`, call `tasks__add_commit(task_id, sha, repo)` (idempotent). Where such a hook is installed, a missing link on a Claude-made commit means it did not fire: record it as a surprise.

The operational trace comes from `tasks__logs`:

```python
tasks__logs(logger="taskfw.skill", limit=200)   # every skill invocation; "skill=<name>/<step-slug> invoked task=<id>"
tasks__logs(limit=200)                          # everything, filter client-side
```

`logger` is exact-match, and all skill invocations share `taskfw.skill`, so filter its messages for `skill=<name>/<step-slug>`. Failed tool calls are logged at INFO, so scan messages rather than filtering `level="ERROR"`. Use Read and Grep for code; the framework ships no code search.

## Step 3 — Grade the grooming

```python
tasks__log_skill_invocation(skill="task-introspection/step-3-grade-grooming", task_id=task_id)
```

**If the task has no `grooming`, skip this step silently.** For each item in `grooming.risks`, grade:

- **materialized** — predicted, and it happened. Did the mitigation hold?
- **avoided** — predicted, and the prediction caused the change that dodged it.
- **wrong** — predicted, but irrelevant. Also set `wrong_because`: `settleable-by-grep` (one read would have settled it; it belonged in `clarifications`), `did-not-occur` (the condition was exercised and the bad event didn't follow), `not-observed` (this task never exercised the condition: fakes only, or the risk predicts deferred work), `unfalsifiable` (could never have been graded), or `other`. Any other value is refused.
- **missed** — a surprise no prediction anticipated; it has no risk to grade and goes in `missed_surprises` at Step 6.

Grade the bad outcome a risk names, not whether its sentence came true. A safety belief filed as a risk ("X will not break Y") that held is `wrong` / `did-not-occur`, never `avoided`, which needs a change the prediction caused (task:25ab1953). `hidden_assumptions` is not graded.

Write grades back by passing just `risks`, keeping each risk's `id`:

```python
tasks__update(task_id, grooming={
    "risks": [
        {"id": "<id from the bundle>", "text": "<unchanged or reworded>", "graded": "avoided"},
        {"id": "<id from the bundle>", "text": "<unchanged or reworded>", "graded": "wrong",
         "wrong_because": "settleable-by-grep"},
    ],
})
```

`grooming` merges per key and `risks` merges by `id`, so a risks-only write erases nothing and a reworded `text` keeps its history. Cross-task recurrence in `tasks__grooming_accuracy` still groups by normalised `text`.

A risk that said "decide X now" and was simply not decided has not materialized; it is still open. If grading surfaces a skipped decision, **make it now**.

## Step 4 — Grade the grader

```python
tasks__log_skill_invocation(skill="task-introspection/step-4-grade-the-grader", task_id=task_id)
tasks__grooming_accuracy(limit=25, scope="<scope from the bundle>")
```

Pass the task's own `scope`, never `"."` (it resolves against the directory the server was launched in) and never omitted (the tally becomes global). Run it every few tasks, not every time; a pattern needs a series. Act on it:

- **Low `predictive_value`** — ask fewer, sharper questions.
- **A recurring risk** — fix the cause or add it to grooming's structural checks.
- **`skipped_introspection`** — the loop is not running; fix that first.
- **`self_report_disagreements`** — a report's tallies disagree with its own grades; the grades are authoritative.

The first two are signals to change grooming itself, not just to note the miss.

## Step 5 — Ask

```python
tasks__log_skill_invocation(skill="task-introspection/step-5-ask", task_id=task_id)
```

Judge by what a caller can observe — outcomes, boundaries, failure behaviour, invariants, including paths that fail quietly. Record an internal choice only when it affected behaviour, safety, clarity or a convention.

1. **Did the intended behaviour hold?**
2. **Did anything outside this task's promise change?** Walk the callers, subclasses and tests of what the change touched. A regression no grooming risk predicted is `missed`, including one a grooming-written `resolution` verification item caught. Repeats mean grooming's blast-radius pass is too shallow.
3. **Where did the uncertainty come from?** Could grooming have removed it?
4. **What decisions were never recorded?** Compare plan to build and log every gap with `tasks__add_decision` — **the highest-value part of the pass.**
5. **What surprised us?** Should it become durable knowledge?
6. **What should already exist next time?** Prefer improving the system over documenting history; recommend a new capability as a follow-up task, not a script hand-rolled mid-retrospective.
7. **What became obsolete?** Flag it; do not delete it unilaterally.

## Step 6 — Record

```python
tasks__log_skill_invocation(skill="task-introspection/step-6-record", task_id=task_id)
tasks__add_introspection(task_id, report={
    "date": "YYYY-MM-DD",
    "grooming_accuracy": {"predicted": N, "materialized": M, "avoided": K, "wrong": J},
    "missed_surprises": ["..."],
    "new_knowledge": ["..."],
    "stale_knowledge_flagged": ["..."],
    "highest_leverage": "The single most valuable improvement.",
    "overall_assessment": "One honest paragraph.",
})
```

Reports **append**. The `grooming_accuracy` tallies are a human-readable summary, not what `tasks__grooming_accuracy` counts (it recomputes from the grades and reports disagreements).

## Step 7 — Loop memory

```python
tasks__log_skill_invocation(skill="task-introspection/step-7-loop-memory", task_id=task_id)
```

Graded risks, decisions and architectural facts have homes already. Only a constraint learned the hard way or a technique worth reusing belongs here:

```python
task_memory__record(slug="degrade-fts-to-like", task_id="<id>", kind="constraint",
                    text="FTS5 is a compile-time option, so search must degrade rather than fail.")
```

`kind` is `constraint`, `technique`, or `pitfall` (a repeated `wrong` or `missed` from Step 4 is usually one); the task id is required. This is memory about the loop: a module lesson is a concept, a task lesson is a decision.

Grade what is already there:

```python
task_memory__recall(query="<the area this task touched>")
task_memory__link(slug="...", task_id="<id>", relation="confirmed_by")     # it held again
task_memory__link(slug="...", task_id="<id>", relation="contradicted_by")  # it did not
```

Standing is derived from those links; resolve a `disputed` memory by judgment, not by re-recording over it. When a lesson is superseded rather than wrong, `task_memory__supersede(slug="<old>", by="<new>")`; reserve `task_memory__forget` for one that should never have been recorded.

## Step 8 — Concept store

```python
tasks__log_skill_invocation(skill="task-introspection/step-8-concept-store", task_id=task_id)
```

A task leaves either a **change** (a concept was wrong or incomplete) or **growth** (a module had no concept and this task is first to understand it). Skip silently where the change was test-only or doc-only, or the repo has no store.

```python
concept__uncovered(repo="<abs repo path>", modules=["<files this task touched>"])
concept__list(repo="<abs repo path>", module="<file>")     # once per touched file
concept__get(repo="<abs repo path>", name="<slug>")        # each row; rows are slim
concept__upsert(repo="<abs repo path>", concept={
    "name": "<kebab-slug>", "module": "<file>", "description": "...",
    "contracts": ["..."], "invariants": ["..."],
    "evidence": ["<file>:<function>", "tests/<file>:<class>"],
})
```

`upsert` merges and list fields union by exact string, so a corrected sentence sits beside the old one. Retract the old one in the same call with `remove`, copying its exact text from `concept__get`:

```python
concept__upsert(repo="<abs repo path>",
    concept={"name": "<slug>", "module": "<file>", "description": "...",
             "invariants": ["<new wording>"]},
    remove={"invariants": ["<old wording, exact>"]})
```

`remove` works on `contracts`, `invariants`, `evidence` and `related`, and runs before the payload merges in. If the response has `not_found`, the stale entry is still there under different wording; fix and retry. An explicit empty list clears a field. Do not hand-edit `concepts.json`.

**Evidence sanctity — only in a repo with a `symbol_resolver.py`** (task-framework has none; skip to Step 9). For every file this task deleted, moved, or renamed a top-level symbol in, grep `concepts.json` for citations into it and re-resolve them (`parse_citation()`, then `resolve_symbol(repo_root, file, symbol)`; a bare file citation only needs `Path(file).exists()`). A stale citation is fixed or dropped via `remove={"evidence": [...]}`; a concept describing code that is gone is flagged to the user, **never deleted unilaterally**. Stay scoped to the touched files.

## Step 9 — Output

```python
tasks__log_skill_invocation(skill="task-introspection/step-9-output", task_id=task_id)
```

The report is already filed. `tasks__add_introspection` clears the active pointer when the reported task is the active one (`active_cleared` in the result says which happened); there is no separate clear call.

```text
## Introspection: <id> — <title>

Execution         ✓ smooth / ⚠ minor surprises / ✗ significant deviations
Grooming accuracy  N predicted — M materialized, K avoided, J wrong; S missed
                   (omit if never groomed)
Uncertainty        - ...
Decisions captured - ...
New knowledge      - ...
Possibly stale     - ...
Improvements       - ...
Highest leverage   - <the single most valuable one>
Overall            <one honest paragraph>
```

**Keep it short** — a two-minute activity, one line per finding. If nothing surprised you, say so in one line. A useful pass produces a graded risk that changes how the next task is groomed, an unrecorded decision now written down, a constraint learned the hard way, or a technique worth reusing; if it produced none, say so rather than inventing findings.

## Rules

- **Never skip decision-logging.**
- **Keep each risk's `id` when grading, and pass only the keys you are changing.**
- **Record behaviour, not incidental detail.**
- **Never unilaterally delete stale memories, skills, or concepts.** Flag them; let the user decide.
- **New capabilities are code tasks, not inline scripts.**
- Do not ask the user what you can derive from the task.
