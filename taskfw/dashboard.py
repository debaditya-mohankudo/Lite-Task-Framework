"""Terminal dashboard: the most recently touched tasks and a brief of each.

Read-only. It opens the store the same way the MCP server does and never
writes, so it is safe beside a running session. Stdlib `curses` only, so the
framework gains no dependency.

Keys: up/down or j/k select (or click a row), r / F5 / the [ Refresh ] button reload, a toggle all-projects / this-project,
q quit. The list re-reads the store every few seconds.
"""
from __future__ import annotations

import argparse
import base64
import colorsys
import curses
import hashlib
import os
import sqlite3
import sys
import textwrap
import time
from dataclasses import dataclass

from taskfw.scope import for_repo
from taskfw.store import TaskStore
from taskfw.task import Task

LIMIT = 10
REFRESH_SECONDS = 5

#: The hook server's event log. The active task is held only in the MCP server's
#: memory (taskfw/store.py), so another process cannot ask for it; the log's most
#: recent `tasks__set_active` row is the closest readable record.
SERVER_MEMORY_DB = os.environ.get("CLAUDE_SERVER_MEMORY_DB", os.path.expanduser("~/.claude/server_memory.sqlite"))

BUTTON = "[ Refresh ]"
SWATCH_X, TEXT_X = 1, 4  # inside the left border: two cells for the colour swatch, one space
PAGE_LINES = 8
KITTY = bool(os.environ.get("KITTY_WINDOW_ID")) or "kitty" in os.environ.get("TERM", "")


def task_rgb(task_id: str) -> tuple[int, int, int]:
    """A stable, distinct colour per task id: hue from a hash, fixed lightness."""
    hue = int(hashlib.sha1(task_id.encode()).hexdigest()[:6], 16) / 0xFFFFFF
    r, g, b = colorsys.hls_to_rgb(hue, 0.55, 0.65)
    return round(r * 255), round(g * 255), round(b * 255)


def _xterm256(rgb: tuple[int, int, int]) -> int:
    r, g, b = (round(c / 255 * 5) for c in rgb)
    return 16 + 36 * r + 6 * g + b


def kitty_swatches(cells: list[tuple[int, int, tuple[int, int, int]]]) -> bytes:
    """Kitty graphics commands: one 1x1 RGB image per (row, col, rgb), scaled to 2x1 cells.

    Cursor moves use CSI row;col H (1-based); C=1 keeps the cursor where it was
    placed. The first command deletes the previous frame's images (a=d,d=A) so
    stale swatches never outlive a redraw. q=2 suppresses terminal replies, which
    would otherwise arrive on stdin as keystrokes.
    """
    out = [b"\x1b_Ga=d,d=A,q=2\x1b\\"]
    for row, col, rgb in cells:
        payload = base64.b64encode(bytes(rgb))
        out.append(f"\x1b[{row + 1};{col + 1}H".encode()
                   + b"\x1b_Ga=T,f=24,s=1,v=1,c=2,r=1,C=1,q=2;" + payload + b"\x1b\\")
    return b"".join(out)


_STATUS_PAIR = {"done": 1, "open": 2, "blocked": 3}


@dataclass
class Row:
    task: Task
    commits: int
    active: bool = False


def active_task_id(db: str = SERVER_MEMORY_DB) -> str | None:
    """Id of the task most recently activated in any session, or None.

    That is "last activated", not "currently active": finishing a task does not
    clear it, so the callers treat a done task as no active task.
    """
    try:
        conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=1)
        try:
            row = conn.execute("SELECT ref FROM server_memory WHERE type='task' AND ref!='' "
                               "ORDER BY ts DESC LIMIT 1").fetchone()
        finally:
            conn.close()
    except sqlite3.Error:
        return None
    return row[0] if row else None


def short_scope(scope: str) -> str:
    """`git:github.com/o/repo` -> `repo`; `path:/a/b/repo` -> `repo`; empty -> `-`."""
    return scope.rstrip("/").rsplit("/", 1)[-1] if scope else "-"


def load_rows(store: TaskStore, scope: str | None, limit: int = LIMIT) -> list[Row]:
    """The `limit` most recently updated tasks of any status, with commit counts."""
    active = active_task_id()
    tasks = store.list(status=None, scope=scope, limit=limit)
    return [Row(t, len(store.commits(t.id)), t.id == active and t.status != "done") for t in tasks]


def active_row(store: TaskStore) -> Row | None:
    """The active task as a row, even when it is not among the latest few."""
    tid = active_task_id()
    task = store.get(tid) if tid else None
    if not task or task.status == "done":
        return None
    return Row(task, len(store.commits(task.id)), True)


def summary_line(row: Row, width: int) -> str:
    t = row.task
    done, total = t.progress
    kind = "E" if t.epic else " "
    mark = "▶" if row.active else " "
    left = f"{mark}{t.id[:8]} {kind} {t.status:<7} {done}/{total} "
    right = f" {short_scope(t.scope):<14.14} {t.updated_at[5:16]}"
    room = max(width - len(left) - len(right), 10)
    title = t.title if len(t.title) <= room else t.title[: room - 1] + "…"
    return f"{left}{title:<{room}}{right}"[:width]


def detail_lines(row: Row, width: int) -> list[str]:
    """Brief of one task: why, checklist, and the facts that locate it."""
    t = row.task
    out = [t.title, ""]
    if t.motivation:
        out += textwrap.wrap(t.motivation, width) + [""]
    for item in t.resolution:
        out += textwrap.wrap(f"[{'x' if item.done else ' '}] {item.text}", width, subsequent_indent="    ")
    if t.resolution:
        out.append("")
    meta = [f"scope {short_scope(t.scope)} ({t.scope or 'unscoped'})", f"status {t.status}", f"commits {row.commits}", f"created {t.created_at}", f"updated {t.updated_at}"]
    if t.parent:
        meta.append(f"parent {t.parent[:8]}")
    if t.tags:
        meta.append("tags " + ",".join(t.tags))
    out += textwrap.wrap("  ·  ".join(meta), width)
    return out


_CORNERS = {"┌": "ACS_ULCORNER", "┐": "ACS_URCORNER", "└": "ACS_LLCORNER", "┘": "ACS_LRCORNER"}


def _edge(scr, y: int, w: int, left: str, right: str, title: str = "") -> None:
    """A horizontal box edge spanning columns 0..w-2 (the last column is left free for curses).

    Drawn with ACS characters, not a run of "─": ncurses compresses a repeated
    multi-byte glyph into a repeat-count escape that kitty renders as nothing.
    """
    if w < 4 or y < 0:
        return
    dim = curses.A_DIM
    scr.hline(y, 1, curses.ACS_HLINE | dim, w - 3)
    scr.addch(y, 0, getattr(curses, _CORNERS[left]) | dim)
    scr.addch(y, w - 2, getattr(curses, _CORNERS[right]) | dim)
    if title:
        scr.addnstr(y, 2, f" {title} ", w - 5, dim)


def _sides(scr, y: int, w: int) -> None:
    if w >= 4:
        scr.addch(y, 0, curses.ACS_VLINE | curses.A_DIM)
        scr.addch(y, w - 2, curses.ACS_VLINE | curses.A_DIM)


def scroll_window(total: int, avail: int, offset: int) -> tuple[int, int]:
    """Clamp a scroll offset so the window [offset, offset+avail) stays inside `total` lines."""
    return (m := max(min(offset, total - avail), 0)), m + min(avail, total)


def _draw(scr, rows: list[Row], sel: int, all_scopes: bool, error: str, active: Row | None, loaded: str,
          dscroll: int = 0) -> int:
    """Draw one frame; returns the details scroll offset after clamping."""
    scr.erase()
    h, w = scr.getmaxyx()
    mode = "all projects" if all_scopes else "this project"
    scr.addnstr(0, 0, f" taskfw · last {LIMIT} tasks · {mode}", w - 1, curses.A_BOLD)
    if active:
        t = active.task
        scr.addnstr(1, 0, f" active ▶ {t.id[:8]} [{t.status}] {short_scope(t.scope)} · {t.title}", w - 1,
                    curses.color_pair(4) | curses.A_BOLD)
    else:
        scr.addnstr(1, 0, " active · none recorded", w - 1, curses.A_DIM)
    stamp = f"{loaded} "
    if w > len(BUTTON) + len(stamp) + 4:
        scr.addnstr(0, w - 1 - len(BUTTON), BUTTON, len(BUTTON), curses.A_REVERSE)
        scr.addnstr(0, w - 1 - len(BUTTON) - len(stamp), stamp, len(stamp), curses.A_DIM)
    scr.addnstr(h - 1, 0, " ↑↓ select   PgUp/PgDn scroll   r/F5 refresh   a scope   q quit " + error, w - 1, curses.A_DIM)
    swatches: list[tuple[int, int, tuple[int, int, int]]] = []
    _edge(scr, 2, w, "┌", "┐", "tasks")
    for i, row in enumerate(rows):
        y = 3 + i
        if y >= h - 3:
            break
        _sides(scr, y, w)
        attr = curses.color_pair(_STATUS_PAIR.get(row.task.status, 0))
        if i == sel:
            attr |= curses.A_REVERSE
        scr.addnstr(y, TEXT_X, summary_line(row, w - 2 - TEXT_X), w - 2 - TEXT_X, attr)
        if KITTY:
            swatches.append((y, SWATCH_X, task_rgb(row.task.id)))
        else:
            pair = 16 + i
            if curses.COLORS >= 256 and pair < curses.COLOR_PAIRS:
                curses.init_pair(pair, -1, _xterm256(task_rgb(row.task.id)))
                scr.addnstr(y, SWATCH_X, "  ", 2, curses.color_pair(pair))
    if rows:
        _edge(scr, 3 + len(rows), w, "└", "┘")
        top = 5 + len(rows)
        _edge(scr, top - 1, w, "┌", "┐", "details")
        for y in range(top, h - 2):
            _sides(scr, y, w)
        lines = detail_lines(rows[sel], w - 6)
        avail = max(h - 2 - top, 0)
        dscroll, end = scroll_window(len(lines), avail, dscroll)
        for j, line in enumerate(lines[dscroll:end]):
            scr.addnstr(top + j, 2, line, w - 5, curses.A_BOLD if dscroll + j == 0 else 0)
        _edge(scr, h - 2, w, "└", "┘")
        if len(lines) > avail:
            more = f" {dscroll + 1}-{end}/{len(lines)} " + ("↓ " if end < len(lines) else "")
            scr.addnstr(h - 2, max(w - 2 - len(more), 1), more, len(more), curses.A_DIM)
    else:
        scr.addnstr(3, 1, "no tasks", w - 2)
    scr.refresh()
    if KITTY:
        # After curses has flushed, so the image lands on the finished frame.
        sys.stdout.buffer.write(kitty_swatches(swatches))
        sys.stdout.buffer.flush()
    return dscroll


def _run(scr, store: TaskStore, scope: str) -> None:
    curses.curs_set(0)
    curses.use_default_colors()
    curses.init_pair(1, curses.COLOR_GREEN, -1)
    curses.init_pair(2, curses.COLOR_YELLOW, -1)
    curses.init_pair(3, curses.COLOR_RED, -1)
    curses.init_pair(4, curses.COLOR_CYAN, -1)
    curses.mousemask(curses.BUTTON1_CLICKED | curses.BUTTON1_PRESSED)
    scr.timeout(REFRESH_SECONDS * 1000)
    all_scopes, sel, rows, error, active, loaded = True, 0, [], "", None, ""
    dscroll, shown = 0, ""
    reload = True
    while True:
        if reload:
            try:
                rows, error = load_rows(store, None if all_scopes else scope), ""
                active = active_row(store)
                loaded = time.strftime("%H:%M:%S")
            except Exception as exc:  # a locked DB must not kill the view
                error = f"· read failed: {exc}"
            sel = min(sel, max(len(rows) - 1, 0))
        current = rows[sel].task.id if rows else ""
        if current != shown:  # a different task starts at the top of its brief
            dscroll, shown = 0, current
        dscroll = _draw(scr, rows, sel, all_scopes, error, active, loaded, dscroll)
        key = scr.getch()
        reload = True
        if key == ord("q"):
            return
        if key in (curses.KEY_DOWN, ord("j")):
            sel, reload = min(sel + 1, max(len(rows) - 1, 0)), False
        elif key in (curses.KEY_UP, ord("k")):
            sel, reload = max(sel - 1, 0), False
        elif key in (curses.KEY_NPAGE, curses.KEY_PPAGE):
            dscroll += PAGE_LINES if key == curses.KEY_NPAGE else -PAGE_LINES
            reload = False
        elif key == curses.KEY_MOUSE:
            try:
                _, mx, my, _, _ = curses.getmouse()
            except curses.error:
                continue
            w = scr.getmaxyx()[1]
            if my == 0 and mx >= w - 1 - len(BUTTON):
                pass  # the button: fall through to reload
            elif 3 <= my < 3 + len(rows):
                sel, reload = my - 3, False
            else:
                reload = False
        elif key == ord("a"):
            all_scopes = not all_scopes
        elif key == curses.KEY_RESIZE:
            reload = False


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="taskfw-dashboard", description=__doc__.split("\n\n")[0])
    ap.add_argument("--repo", default=".", help="repo whose tasks the 'this project' view shows")
    ap.add_argument("--db", default=None, help="tasks.db path (default: the framework's)")
    args = ap.parse_args(argv)
    store = TaskStore(args.db)
    curses.wrapper(_run, store, for_repo(args.repo))


if __name__ == "__main__":
    main()
