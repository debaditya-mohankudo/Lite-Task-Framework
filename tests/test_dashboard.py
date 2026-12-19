from taskfw.dashboard import Row, detail_lines, load_rows, scroll_window, summary_line
from taskfw.store import TaskStore
from taskfw.task import ResolutionItem, Task


def test_rows_are_newest_first_and_capped(tmp_path):
    store = TaskStore(tmp_path / "t.db")
    for i in range(12):
        t = Task(title=f"task {i}", status="done")
        store.save(t)
    store.conn.execute("UPDATE tasks SET updated_at=? WHERE json_extract(data,'$.title')='task 3'", ("2099-01-01 00:00:00",))
    store.conn.commit()
    rows = load_rows(store, None)
    assert len(rows) == 10
    assert rows[0].task.title == "task 3"


def test_lines_fit_width_and_show_checklist():
    t = Task(title="x" * 200, motivation="why " * 30, resolution=[ResolutionItem("a", True), ResolutionItem("b")])
    row = Row(t, 2)
    assert len(summary_line(row, 60)) <= 60
    body = "\n".join(detail_lines(row, 50))
    assert "[x] a" in body and "[ ] b" in body and "commits 2" in body
    assert all(len(line) <= 200 for line in detail_lines(row, 50))


def test_active_task_is_latest_activation_and_scope_is_short(tmp_path):
    import sqlite3
    from taskfw.dashboard import active_task_id, short_scope
    db = tmp_path / "sm.db"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE server_memory (ts REAL, type TEXT, ref TEXT)")
    c.executemany("INSERT INTO server_memory VALUES (?,?,?)", [(1, "task", "aaa"), (3, "task", "bbb"), (4, "prompt", None)])
    c.commit(); c.close()
    assert active_task_id(str(db)) == "bbb"
    assert active_task_id(str(tmp_path / "missing.db")) is None
    assert short_scope("git:github.com/o/repo") == "repo"
    assert short_scope("path:/a/kittyhook") == "kittyhook"
    assert short_scope("") == "-"


def test_task_colour_is_stable_distinct_and_kitty_commands_well_formed():
    from taskfw.dashboard import kitty_swatches, task_rgb
    assert task_rgb("4dc8ab15") == task_rgb("4dc8ab15")
    assert task_rgb("4dc8ab15") != task_rgb("9ace1d98")
    out = kitty_swatches([(3, 0, (1, 2, 3))])
    assert out.startswith(b"\x1b_Ga=d,d=A,q=2\x1b\\") and b"\x1b[4;1H" in out and b"AQID" in out


def test_scroll_window_clamps_to_the_text():
    assert scroll_window(27, 10, 0) == (0, 10)
    assert scroll_window(27, 10, 5) == (5, 15)
    assert scroll_window(27, 10, 99) == (17, 27)  # never past the last line
    assert scroll_window(27, 10, -4) == (0, 10)
    assert scroll_window(6, 10, 3) == (0, 6)  # a brief that fits is unchanged
    start, end = scroll_window(6, 0, 3)
    assert start == end  # no room: nothing is drawn


def test_done_latest_task_shows_no_active(tmp_path, monkeypatch):
    import sqlite3
    from taskfw import dashboard
    db = tmp_path / "sm.db"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE server_memory (ts REAL, type TEXT, ref TEXT)")
    store = TaskStore(tmp_path / "t.db")
    t = Task(title="t", status="open")
    store.save(t)
    c.execute("INSERT INTO server_memory VALUES (1,'task',?)", (t.id,))
    c.commit(); c.close()
    monkeypatch.setattr(dashboard, "SERVER_MEMORY_DB", str(db))
    monkeypatch.setattr(dashboard.active_task_id, "__defaults__", (str(db),))
    assert dashboard.active_row(store).task.id == t.id
    t.status = "done"
    store.save(t)
    assert dashboard.active_row(store) is None
    assert not dashboard.load_rows(store, None)[0].active
