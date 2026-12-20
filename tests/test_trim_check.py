"""The skill-trim comparison reports a dropped sentence and stays quiet about a kept one."""
from __future__ import annotations

import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).parent.parent / ".claude" / "skills" / "task-skills-audit" / "trim_check.py"
spec = importlib.util.spec_from_file_location("trim_check", SCRIPT)
trim_check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(trim_check)

KEPT = "Call tasks__context explicitly after activating the task."
DROPPED = "An unrecognised link relation is rejected by the server."


def test_only_the_dropped_sentence_is_listed():
    old = f"---\nname: x\n---\n\n{KEPT} {DROPPED}\n"
    new = "---\nname: x\n---\n\nAfter activating a task, call tasks__context explicitly.\n"
    assert [s for _, s in trim_check.uncovered(old, new)] == [DROPPED]


def test_an_unchanged_skill_lists_nothing():
    assert trim_check.uncovered(f"{KEPT} {DROPPED}", f"{KEPT} {DROPPED}") == []


def test_a_lost_log_slug_is_visible():
    assert trim_check.log_slugs('log(skill="a/1") log(skill="a/2")') == {"a/1", "a/2"}
