---
name: task-skills-audit
description: Audit the task-* skills for drift — against each other, against the methodology docs, and against the live MCP tool surface. Use when the user runs /task-skills-audit or asks whether the task skills are still consistent.
user-invocable: true
doc: docs/methodology/README.md
---

## Scope

The lifecycle is a chain of skills, each edited independently:

```
task-framework → task-triage → task-grooming → task-implementation → task-introspection
```

`task-create` is the field reference `task-framework` step 2 links to, not a stage. Audit `/commit` (global, `~/.claude/skills/commit/SKILL.md`) with them: it is where the commit→task link is made, and the lifecycle skills restate its rules. That is seven skills, plus this one.

They sit on [docs/methodology/](../../../docs/methodology/), which owns the reasoning, and `taskfw/mcp_server.py`, which owns the tool surface. Nothing keeps prose in sync with either.

**Read-only by default.** Flag drift; let the user decide.

## What is checked mechanically

```python
tasks__log_skill_invocation(skill="task-skills-audit/mechanical-check")
```

This skill audits skills, not a task, so `task_id` is empty on every call here. `tests/test_skills.py` enforces: every `tasks__*` and `concept__*` name exists on the server; no `mcp__<server>__` prefixes; no `session_id`; every relative markdown link resolves; frontmatter carries `name`, `description`, `user-invocable`, `doc`, and `doc` points at a real methodology file. Run it first:

```bash
uv run pytest tests/test_skills.py -q
```

Everything below is what a test cannot check.

## 1. Skill ↔ methodology drift

```python
tasks__log_skill_invocation(skill="task-skills-audit/1-skill-methodology-drift")
```

**The doc owns the reasoning, the skill owns the invocation.** Read each skill with the `doc` its frontmatter names and check:

- Does the skill contradict its doc? The doc wins.
- Has the skill grown a substantial rationale that belongs in the doc? Duplicated reasoning is a new drift surface.
- Has the doc gained a step the skill never mentions?

## 2. Cross-reference accuracy

```python
tasks__log_skill_invocation(skill="task-skills-audit/2-cross-reference-accuracy")
```

List every claim one skill makes about another's mechanism and verify each against that skill's current text:

- task-framework's step ordering against what task-grooming does
- task-grooming's "risks must be falsifiable" against how task-introspection grades them
- task-introspection on recurring risks against what `tasks__grooming_accuracy` groups by (risk `id` first, then normalised text: `_RecurrenceGrouper` in `taskfw/accuracy.py`)
- task-create's field descriptions against `tasks__create`'s real signature

Do not guess which side is stale; describe the mismatch.

## 3. Tool surface completeness

```python
tasks__log_skill_invocation(skill="task-skills-audit/3-tool-surface-completeness")
```

Does a tool exist that a skill should mention and does not? `tasks__list()` lists tasks, not tools, so enumerate from source:

```bash
grep -oE '^def (tasks__[a-z_]+|concept__[a-z_]+|task_memory__[a-z_]+)' taskfw/mcp_server.py \
  | sed 's/^def //' | sort \
  | while read t; do echo "$(grep -lw "$t" .claude/skills/*/SKILL.md | wc -l | tr -d ' ') $t"; done
```

A `0` is a tool no skill mentions; a tool nobody is told to call is a tool nobody calls. Absence is a finding, not something to fix silently. Check the reverse too: a concept in `concept_store/concepts.json` describing a workflow the skills never invoke.

## 4. Vestigial machinery

```python
tasks__log_skill_invocation(skill="task-skills-audit/4-vestigial-machinery")
```

The skills were ported from a system with more moving parts. Flag any that assumes what this framework removed on purpose:

- a session id, or any per-session state
- an activation step that fetches context (activation sets a pointer; `tasks__context` fetches)
- a body template, required sections, or a scaffolding tool
- issue types beyond `epic` and `task`
- a `mark_groomed` flag or `groomed_at`/`introspected_at` column
- an indexing or re-indexing step
- memory, code-search, or diff-search tools from another server

## Report

```python
tasks__log_skill_invocation(skill="task-skills-audit/report")
```

```
## task-skills-audit: N skills checked

Mechanical (tests/test_skills.py)   ✓ pass / N failures
Skill ↔ doc drift                   - <skill>: <claim> contradicts <doc>
Cross-reference mismatches          - <A> claims <X> about <B>; <B> says <Y>
Unreferenced tools                  - <tool> exists but no skill mentions it
Vestigial machinery                 - <skill>: assumes <thing that does not exist>

N found — fix now, or file as a task?
```

If nothing is found, say so in one line.

## When a fix trims a skill

Run this before committing the trim, with the commit the skill was trimmed from:

```bash
python3 .claude/skills/task-skills-audit/trim_check.py <base-commit> <skill> [<skill> ...]
```

It lists each old sentence with no close match in the new skill, as `skill score/doc score sentence`. Read every line: an instruction must be restored to the skill; only reasoning may live in the doc alone. It matches words, not meaning, so read the old version against the new one as well.

## Rules

- **Run the test first**; spend no judgment on what a parser checks.
- **Never edit without the user choosing to fix.**
- **The doc wins on reasoning, the skill on invocation detail.**
- This is judgment, not scoring: prose consistency is not mechanically measurable.
