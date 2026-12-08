# models

These `.sysml` files are a SysML v2 model of task-framework: structural
claims — state machines, requirements, calc defs — transcribed by hand from
the code they describe, not generated from it and not bound to it at
runtime. A doc comment saying "this is computed on read, never stored" is a
claim someone has to trust; the same claim as a `calc def`, checked against
the real source by a paired test in `tests/test_sysml.py`, is a claim that
can be caught drifting. It exists for the same reason the loop the rest of
the framework runs exists: an assertion nobody checks decays into theatre.

## Files

- `foundation.sysml` — the cross-cutting shared dependency (config, DB
  schema, migration, logging) that every other part sits on.
- `task_framework_system.sysml` — the top-level structural decomposition:
  four parts over Foundation, with the reasoning for why the boundaries sit
  where they do (a rule and the data it governs must live in the same part).
- `task_lifecycle.sysml` — the task/epic state machine and status
  transitions.
- `derived_values.sysml` — values computed on read rather than stored, and
  the calc defs backing that claim.
- `mcp_interface.sysml` — the MCP tool surface as a model.
- `requirements.sysml` — the system's requirements, each satisfied by
  exactly one part of the decomposition in `task_framework_system.sysml`.

## Staying honest about drift

Nothing runs these files at runtime. `tests/test_sysml.py` checks them against
the real source, including that every `taskfw/` or `tests/` path cited in a doc
comment still exists; the `mcp__sysml-mcp__*` tools and the `generate-sysml` /
`discover-sysml-req` skills are how you parse, validate, or query them.

Those checks cover only what they name. Model prose can fall behind its code
with nothing failing, so re-read the affected package when you change what it
describes.

This is structure over the **whole system** — state machines and
requirements, not a per-module record. See `concept_store/README.md` for the
per-module counterpart (architecture per file) and `ontology/README.md` for
the domain vocabulary shared across modules. The "Three things worth knowing
exist" section of the top-level `CLAUDE.md` covers how the three relate.
