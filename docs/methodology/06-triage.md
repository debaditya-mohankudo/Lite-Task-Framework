# 6. Triage

Create, groom, implement and introspect all act on **one task**. Nothing in
the loop chooses which. Without a choosing step, the choice is made by whatever
was touched last, which is recency, not value; and the open list collects
blocked, duplicate and abandoned-in-spirit tasks that no pass ever clears.

Triage runs **before grooming**, at the start of a work block or between tasks:

```
triage ──▶ groom ──▶ implement ──▶ introspect ──┐
   ▲                                            │
   └────────────────────────────────────────────┘
```

## What it decides

1. Which tasks are not actually ready (blocked, duplicate, stale, orphan).
2. Which ready task to groom next, and why it beat the runner-up.

It does not groom, estimate or start work. A triage that begins grooming has
skipped the user's chance to disagree with the pick.

## Persistence without new storage

taskfw has no priority field and no place for a verdict that spans tasks. Triage
uses what exists, and a restarted session finds the result by reading the board:

| Output | Stored as |
|---|---|
| Next task | tag `triage-next`, on at most one task |
| Why it won | `tasks__add_decision` on that task, so `tasks__context` shows it to grooming |
| Blocked | `status=blocked` plus a `notes` line naming the blocker |
| Duplicate | `tasks__link(rel="duplicates")` |
| Stale or orphan | proposed to the user; `abandoned` only on an explicit yes |

`tasks__active` cannot carry this: it is in-memory and introspection is the only
thing that clears it. If a single "next" proves too coarse and an ordered
backlog is needed, that is a `priority` field on `tasks__update`, a framework
change, and should be made as one rather than simulated with tags.

## Why abandonment is gated

A task that looks stale may be the only record of a decision. Abandoning is
terminal. Grooming already forbids doing it unilaterally; triage is where the
proposal is made, so it is where the gate is kept.

## When to run it

Start of a session or day with no active task; between tasks after
introspection; after a batch of creates; when the open list has outgrown a
screen; when a blocker lands. Not mid-task.
