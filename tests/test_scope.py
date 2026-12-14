"""Scope tests — which project a record belongs to, and what that filter may not do.

Three things are asserted here that would each fail silently in production.

The FIRST is normalisation. Two spellings of one remote must produce one
string; if they ever diverge, nothing breaks and nothing raises — the store
simply grows a sixth convention alongside the five already sitting in
task_commits.repo, and every scoped read quietly returns half its rows.

The SECOND is that unscoped records keep working. Every task written before
Task.scope existed carries ''. If the filter ever treats that as "belongs to no
project" rather than "project unknown", the entire pre-existing corpus vanishes
from related/lessons at once — a total, retroactive loss that no error reports.

The THIRD is that the filter narrows honestly. A scoped count is smaller than
the truth, and a count that does not say so reads as complete.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from taskfw import mcp_server as m
from taskfw import scope as scope_mod
from taskfw.accuracy import grooming_accuracy, loop_debt
from taskfw.context import _lessons_for, _related_candidates, _same_project
from taskfw.memory import MemoryStore
from taskfw.store import TaskStore
from taskfw.task import Task


@pytest.fixture(autouse=True)
def _clear_cache():
    """derive() memoises per directory, and tmp_path differs per test — but a
    repo built mid-test would otherwise inherit the pre-init answer."""
    scope_mod.reset_cache()
    yield
    scope_mod.reset_cache()


@pytest.fixture
def store(tmp_path):
    s = TaskStore(tmp_path / "t.db")
    yield s
    s.close()


def git_repo(path, origin: str):
    path.mkdir(parents=True, exist_ok=True)
    run = lambda *a: subprocess.run(a, cwd=path, capture_output=True, check=True)  # noqa: E731
    run("git", "init", "-q")
    run("git", "remote", "add", "origin", origin)
    return path


class TestNormaliseRemote:
    """The rule that decides whether two clones agree. Pure, so tested directly."""

    def test_ssh_and_https_agree(self):
        ssh = scope_mod.normalise_remote("git@github.com:Org/Repo.git")
        https = scope_mod.normalise_remote("https://github.com/Org/Repo.git")
        assert ssh == https == "git:github.com/org/repo"

    def test_ssh_url_form_agrees_too(self):
        assert scope_mod.normalise_remote("ssh://git@github.com/Org/Repo") == "git:github.com/org/repo"

    def test_port_and_trailing_slash_do_not_split_a_repo(self):
        assert scope_mod.normalise_remote("https://git.example.com:8443/a/b/") == "git:git.example.com/a/b"

    def test_non_remotes_are_none_not_guesses(self):
        for bad in ("", "   ", "not a url", "/plain/path"):
            assert scope_mod.normalise_remote(bad) is None


class TestDerive:
    def test_a_repo_derives_from_its_origin(self, tmp_path):
        repo = git_repo(tmp_path / "r", "git@github.com:Org/Repo.git")
        assert scope_mod.derive(str(repo)) == "git:github.com/org/repo"

    def test_two_clones_of_one_repo_share_a_scope(self, tmp_path):
        """The case a path-based scope gets wrong, and the reason for origin."""
        a = git_repo(tmp_path / "a", "git@github.com:Org/Repo.git")
        b = git_repo(tmp_path / "b", "https://github.com/Org/Repo.git")
        assert scope_mod.derive(str(a)) == scope_mod.derive(str(b))

    def test_a_non_repo_falls_back_distinguishably(self, tmp_path):
        derived = scope_mod.derive(str(tmp_path))
        assert derived.startswith(scope_mod.PATH)
        assert not derived.startswith(scope_mod.GIT)

    def test_never_raises_when_git_is_unusable(self, tmp_path, monkeypatch):
        """Fail open: a scope is a filter, and a missing filter must not block a write."""
        def boom(*a, **k):
            return None
        monkeypatch.setattr(scope_mod, "run_git", boom)
        assert scope_mod.derive(str(tmp_path)).startswith(scope_mod.PATH)


class TestForRepo:
    def test_a_real_directory_derives(self, tmp_path):
        repo = git_repo(tmp_path / "r", "git@github.com:Org/Repo.git")
        assert scope_mod.for_repo(str(repo)) == "git:github.com/org/repo"

    def test_an_unresolvable_hint_is_kept_verbatim_and_marked(self):
        """Never silently relabelled to the server's cwd — unverified, not wrong."""
        assert scope_mod.for_repo("task-framework") == "hint:task-framework"

    def test_a_hint_can_never_equal_a_derived_scope(self, tmp_path):
        repo = git_repo(tmp_path / "r", "git@github.com:Org/Repo.git")
        assert scope_mod.for_repo("github.com/org/repo") != scope_mod.for_repo(str(repo))

    def test_an_already_derived_scope_passes_through_unchanged(self):
        """task:2a7eacc8 — a caller holding a Scope value (the one tasks__context
        shows) gets that same scope back: not re-read as a directory under the
        server's cwd, and not wrapped as `hint:git:...`."""
        for value in ("git:github.com/org/repo", "path:/no/such/dir", "hint:task-framework"):
            assert scope_mod.for_repo(value) == value


class TestLocalRoot:
    """Turning a stored scope back into a directory `files` can be joined to,
    without ever pointing at the wrong one."""

    def test_a_path_scope_is_its_own_root(self, tmp_path):
        assert scope_mod.local_root(f"{scope_mod.PATH}{tmp_path}") == str(tmp_path)

    def test_a_path_scope_for_a_vanished_dir_is_none(self):
        assert scope_mod.local_root(f"{scope_mod.PATH}/no/such/dir/here") is None

    def test_unscoped_has_no_root(self):
        assert scope_mod.local_root("") is None

    def test_a_hint_scope_has_no_root(self):
        assert scope_mod.local_root("hint:task-framework") is None

    def test_a_git_scope_resolves_only_when_it_is_this_workspace(self, tmp_path, monkeypatch):
        repo = git_repo(tmp_path / "r", "git@github.com:Org/Repo.git")
        monkeypatch.chdir(repo)
        scope_mod.reset_cache()
        here = scope_mod.derive()
        assert here == "git:github.com/org/repo"
        assert scope_mod.local_root(here) == str(repo.resolve())

    def test_a_foreign_git_scope_never_borrows_this_repos_root(self, tmp_path, monkeypatch):
        repo = git_repo(tmp_path / "r", "git@github.com:Org/Repo.git")
        monkeypatch.chdir(repo)
        scope_mod.reset_cache()
        assert scope_mod.local_root("git:github.com/someone/else") is None

    def test_the_root_is_the_workspaces_not_the_cwds(self, tmp_path, monkeypatch):
        """task:b6edc688 — the guard asked about TASKFW_SCOPE's repo and the
        answer came from the cwd's, so scope A was handed B's root. Pointed at
        a subdirectory, because the override need not name a toplevel."""
        a = git_repo(tmp_path / "a", "git@github.com:Org/Alpha.git")
        b = git_repo(tmp_path / "b", "git@github.com:Org/Beta.git")
        (a / "sub").mkdir()
        monkeypatch.setenv("TASKFW_SCOPE", str(a / "sub"))
        monkeypatch.chdir(b)
        scope_mod.reset_cache()
        assert scope_mod.local_root("git:github.com/org/alpha") == str(a.resolve())
        assert scope_mod.local_root("git:github.com/org/beta") is None


class TestCreateScope:
    """A new task belongs to the repo its work is in, not the one the session began in.

    The bug (task:ff8e0dfa): the server derived every new task's scope from
    its own launch directory. A session started in repo A that created a task
    for repo B stamped the task with A. Nothing failed, and every scoped read
    of that task was silently wrong afterwards. These tests use two real git
    repos, because what is being tested is exactly which repo git reports.
    """

    @pytest.fixture
    def two_repos(self, tmp_path, monkeypatch, store):
        m.set_store(store)
        monkeypatch.delenv("TASKFW_SCOPE", raising=False)
        a = git_repo(tmp_path / "a", "git@github.com:Org/Alpha.git")
        b = git_repo(tmp_path / "b", "git@github.com:Org/Beta.git")
        monkeypatch.chdir(a)          # the session started in A
        yield a, b
        m.set_store(None)

    def created(self, **kw):
        r = m.tasks__create(title="t", **kw)
        assert r.get("ok"), r
        return r

    def test_absolute_files_in_another_repo_win_over_the_launch_dir(self, two_repos):
        _, b = two_repos
        r = self.created(files=[str(b / "pkg" / "mod.py")])
        assert (r["scope"], r["scope_source"]) == ("git:github.com/org/beta", "files")
        assert m.store().get(r["id"]).scope == "git:github.com/org/beta"

    def test_explicit_repo_beats_files(self, two_repos):
        a, b = two_repos
        r = self.created(repo=str(b), files=[str(a / "x.py")])
        assert (r["scope"], r["scope_source"]) == ("git:github.com/org/beta", "explicit")

    def test_explicit_scope_value_passes_through(self, two_repos):
        r = self.created(repo="git:github.com/org/gamma")
        assert (r["scope"], r["scope_source"]) == ("git:github.com/org/gamma", "explicit")

    def test_a_file_not_created_yet_resolves_from_its_nearest_ancestor(self, two_repos):
        _, b = two_repos
        r = self.created(files=[str(b / "new" / "deeper" / "file.py")])
        assert r["scope"] == "git:github.com/org/beta"

    def test_relative_files_fall_back_to_the_launch_dir_and_say_so(self, two_repos):
        r = self.created(files=["pkg/mod.py"])
        assert (r["scope"], r["scope_source"]) == ("git:github.com/org/alpha", "server_cwd")

    def test_files_spanning_two_repos_pick_neither(self, two_repos):
        a, b = two_repos
        r = self.created(files=[str(a / "x.py"), str(b / "y.py")])
        assert r["scope_source"] == "server_cwd"

    def test_files_outside_any_git_repo_do_not_name_a_project(self, two_repos, tmp_path):
        plain = tmp_path / "plain"
        plain.mkdir()
        r = self.created(files=[str(plain / "notes.md")])
        assert r["scope_source"] == "server_cwd"


class TestTaskField:
    def test_scope_round_trips(self, store):
        store.save(Task(title="t", scope="git:github.com/org/repo"))
        assert store.list(status=None)[0].scope == "git:github.com/org/repo"

    def test_a_blob_written_before_the_field_loads_unscoped(self):
        """Not an error, and never invented — old rows read as 'project unknown'."""
        assert Task.from_dict({"id": "abc", "title": "old"}).scope == ""

    def test_scope_is_not_indexed_as_vocabulary(self):
        """A filter must narrow results in the WHERE clause, never widen the MATCH."""
        task = Task(title="t", scope="git:github.com/org/repo")
        assert "github.com" not in task.search_text()

    def test_list_filters_by_scope(self, store):
        store.save(Task(title="mine", scope="git:a/b"))
        store.save(Task(title="theirs", scope="git:c/d"))
        store.save(Task(title="legacy"))
        assert [t.title for t in store.list(status=None, scope="git:a/b")] == ["mine"]
        assert {t.title for t in store.list(status=None, scope="")} == {"legacy"}


class TestCommitRepoNormalisation:
    def test_the_fragmented_spellings_collapse(self, store, tmp_path):
        """The defect this task exists to stop: one project, many spellings."""
        repo = git_repo(tmp_path / "r", "git@github.com:Org/Repo.git")
        store.save(Task(id="t1", title="t"))
        store.add_commit("t1", "sha1", str(repo))
        store.add_commit("t1", "sha2", str(repo) + "/")
        assert {c["repo"] for c in store.commits("t1")} == {"git:github.com/org/repo"}


class TestRelatedIsScoped:
    def test_a_neighbour_from_another_project_is_excluded(self, store):
        """Word overlap cannot do this job: both share 'review' honestly."""
        mine = store.save(Task(title="ontology review", tags=["review"], scope="git:a/b"))
        store.save(Task(title="ontology review", tags=["review"], scope="git:c/d"))
        assert _related_candidates(store, mine) == []

    def test_a_neighbour_in_the_same_project_survives(self, store):
        mine = store.save(Task(title="ontology review", tags=["review"], scope="git:a/b"))
        store.save(Task(title="ontology review two", tags=["review"], scope="git:a/b"))
        assert [c["title"] for c in _related_candidates(store, mine)] == ["ontology review two"]

    def test_an_unscoped_neighbour_is_never_dropped(self, store):
        """The whole pre-existing corpus is unscoped; excluding it would erase it."""
        mine = store.save(Task(title="ontology review", tags=["review"], scope="git:a/b"))
        store.save(Task(title="ontology review two", tags=["review"]))
        assert [c["title"] for c in _related_candidates(store, mine)] == ["ontology review two"]

    def test_unscoped_is_compatible_in_both_directions(self):
        assert _same_project("", "git:a/b")
        assert _same_project("git:a/b", "")
        assert _same_project("git:a/b", "git:a/b")
        assert not _same_project("git:a/b", "git:c/d")


class TestLessonsAreMarkedNotFiltered:
    """Where related and lessons deliberately diverge: loop memory is meant to
    generalise across projects, so a foreign lesson is labelled, not hidden."""

    def _memory(self, store, slug, text, task_scope):
        """A memory learned from a task in `task_scope`. record() cites the
        task itself, so the learned_from link needs no separate call."""
        owner = store.save(Task(title="owner", scope=task_scope))
        mem = MemoryStore(conn=store.conn)
        mem.record(slug=slug, text=text, task_id=owner.id, kind="constraint")
        return mem

    def test_a_foreign_lesson_is_still_returned_but_marked(self, store):
        mem = self._memory(store, "ontology-drift", "ontology claims drift from code", "git:c/d")
        task = store.save(Task(title="ontology drift check", tags=["ontology"], scope="git:a/b"))
        lessons = _lessons_for(store, task, mem)
        assert [lesson["slug"] for lesson in lessons] == ["ontology-drift"]
        assert lessons[0]["cross_project"] is True

    def test_a_same_project_lesson_carries_no_mark(self, store):
        mem = self._memory(store, "ontology-drift", "ontology claims drift from code", "git:a/b")
        task = store.save(Task(title="ontology drift check", tags=["ontology"], scope="git:a/b"))
        lessons = _lessons_for(store, task, mem)
        assert lessons and "cross_project" not in lessons[0]


class TestLoopDebtIsHonestAboutWhatItCounted:
    def _done_with_ungraded_risk(self, store, title, scope):
        task = store.save(Task(title=title, scope=scope,
                               grooming={"risks": [{"id": "r1", "text": "x"}]}))
        task.status = "done"
        return store.save(task)

    def test_an_unscoped_call_says_it_was_global(self, store):
        self._done_with_ungraded_risk(store, "a", "git:a/b")
        assert loop_debt(store)["scope"] == "global"

    def test_a_scoped_call_counts_only_that_project(self, store):
        self._done_with_ungraded_risk(store, "mine", "git:a/b")
        self._done_with_ungraded_risk(store, "theirs", "git:c/d")
        debt = loop_debt(store, scope="git:a/b")
        assert debt["scope"] == "git:a/b"
        assert debt["tasks_examined"] == 1
        assert debt["ungraded_risks"] == 1

    def test_narrowing_reports_what_it_left_out(self, store):
        """An omission must never be indistinguishable from an absence."""
        self._done_with_ungraded_risk(store, "mine", "git:a/b")
        self._done_with_ungraded_risk(store, "legacy", "")
        debt = loop_debt(store, scope="git:a/b")
        assert debt["ungraded_risks"] == 1
        assert debt["unscoped_not_counted"] == {
            "skipped_introspection": 1, "ungraded_risks": 1,
        }

    def test_nothing_is_claimed_when_there_is_no_remainder(self, store):
        self._done_with_ungraded_risk(store, "mine", "git:a/b")
        assert "unscoped_not_counted" not in loop_debt(store, scope="git:a/b")


class TestOpenWithCommitsIsDebt:
    """Review 2026-11-23 L1 (task:b0e060ca): a committed task left open never
    finishes, so no finished-task window could see it."""

    def _open(self, store, title, scope, commit=True, status="open"):
        task = store.save(Task(title=title, scope=scope))
        if status != "open":
            task.status = status
            store.save(task)
        if commit:
            store.add_commit(task.id, "a" * 40)
        return task

    def test_store_lists_only_open_tasks_with_commits_in_scope(self, store):
        hit = self._open(store, "committed", "git:a/b")
        self._open(store, "no commit", "git:a/b", commit=False)
        self._open(store, "blocked", "git:a/b", status="blocked")
        self._open(store, "other repo", "git:c/d")
        assert store.open_with_commits(scope="git:a/b") == [hit.id]

    def test_loop_debt_counts_them_and_excludes_the_active_task(self, store):
        a = self._open(store, "one", "git:a/b")
        self._open(store, "two", "git:a/b")
        assert loop_debt(store, scope="git:a/b")["open_with_commits"] == 2
        assert loop_debt(store, scope="git:a/b", exclude=a.id)["open_with_commits"] == 1

    def test_unscoped_ones_land_in_the_remainder(self, store):
        self._open(store, "legacy", "")
        debt = loop_debt(store, scope="git:a/b")
        assert debt["open_with_commits"] == 0
        assert debt["unscoped_not_counted"]["open_with_commits"] == 1

    def test_grooming_accuracy_lists_ids_and_signals(self, store):
        t = self._open(store, "one", "git:a/b")
        report = grooming_accuracy(store, scope="git:a/b")
        assert report["open_with_commits"] == [t.id]
        assert any("already have commits" in s for s in report["signals"])

    def test_nudge_carries_the_count_alone(self):
        from taskfw.dispatcher.nudges import loop_debt_nudge
        assert loop_debt_nudge(0, 10, 0) is None
        text = loop_debt_nudge(0, 10, 3)
        assert text and "3 other open task(s)" in text


class TestListAndSearchAreScoped:
    """Review 2026-11-23 L4 (task:b0e060ca): an unfiltered listing mixed
    every repo's tasks. The default is the server's project; `all` is the
    escape; an excluded unscoped task is counted, never silently dropped."""

    @pytest.fixture
    def wired(self, store, monkeypatch):
        m.set_store(store)
        monkeypatch.setattr(m, "derive_scope", lambda: "git:a/b")
        store.save(Task(title="widget mine", scope="git:a/b"))
        store.save(Task(title="widget theirs", scope="git:c/d"))
        store.save(Task(title="widget legacy", scope=""))
        yield store
        m.set_store(None)

    def test_list_defaults_to_the_current_project(self, wired):
        out = m.tasks__list()
        assert [t["title"] for t in out["tasks"]] == ["widget mine"]
        assert out["scope"] == "git:a/b"
        assert out["unscoped_not_listed"] == {"count": 1}

    def test_all_lists_every_project_and_claims_no_remainder(self, wired):
        out = m.tasks__list(scope="all")
        assert len(out["tasks"]) == 3 and out["scope"] == "global"
        assert "unscoped_not_listed" not in out

    def test_an_explicit_scope_value_is_honoured(self, wired):
        assert [t["title"] for t in m.tasks__list(scope="git:c/d")["tasks"]] == ["widget theirs"]

    def test_parent_without_scope_is_not_project_filtered(self, wired):
        epic = wired.save(Task(title="epic", epic=True, scope="git:a/b"))
        wired.save(Task(title="child elsewhere", parent=epic.id, scope="git:c/d"))
        assert [t["title"] for t in m.tasks__list(parent=epic.id)["tasks"]] == ["child elsewhere"]

    def test_search_is_scoped_the_same_way(self, wired):
        out = m.tasks__search("widget")
        assert [t["title"] for t in out["tasks"]] == ["widget mine"]
        assert out["unscoped_not_listed"] == {"count": 1}
        assert len(m.tasks__search("widget", scope="all")["tasks"]) == 3


class TestGroomingAccuracyIsHonestAboutWhatItCounted:
    """The sibling of TestLoopDebtIsHonestAboutWhatItCounted, and it exists
    because that class had no sibling (task:de2b48b1).

    Both tools narrow through the same `store.list(scope=...)` exact match, so
    both exclude every task written before Task.scope existed. loop_debt said
    so; grooming_accuracy said so only in a docstring, where no caller reads.
    models/task_framework_system.sysml already asserted that BOTH reported the
    remainder — these tests are what make that sentence true rather than
    aspirational.
    """

    def _done_with_ungraded_risk(self, store, title, scope):
        task = store.save(Task(title=title, scope=scope,
                               grooming={"risks": [{"id": "r1", "text": "x"}]}))
        task.status = "done"
        return store.save(task)

    def test_an_unscoped_call_says_it_was_global(self, store):
        self._done_with_ungraded_risk(store, "a", "git:a/b")
        assert grooming_accuracy(store)["scope"] == "global"

    def test_a_global_call_claims_no_remainder(self, store):
        """It excluded nothing, so it has nothing to account for."""
        self._done_with_ungraded_risk(store, "mine", "git:a/b")
        self._done_with_ungraded_risk(store, "legacy", "")
        assert "unscoped_not_counted" not in grooming_accuracy(store)

    def test_a_scoped_call_counts_only_that_project(self, store):
        self._done_with_ungraded_risk(store, "mine", "git:a/b")
        self._done_with_ungraded_risk(store, "theirs", "git:c/d")
        result = grooming_accuracy(store, scope="git:a/b")
        assert result["scope"] == "git:a/b"
        assert result["tasks_examined"] == 1
        assert result["risks"]["ungraded"] == 1

    def test_narrowing_reports_what_it_left_out(self, store):
        """An omission must never be indistinguishable from an absence."""
        self._done_with_ungraded_risk(store, "mine", "git:a/b")
        self._done_with_ungraded_risk(store, "legacy", "")
        result = grooming_accuracy(store, scope="git:a/b")
        assert result["risks"]["ungraded"] == 1
        assert result["unscoped_not_counted"] == {
            "skipped_introspection": 1, "ungraded_risks": 1,
        }

    def test_nothing_is_claimed_when_there_is_no_remainder(self, store):
        self._done_with_ungraded_risk(store, "mine", "git:a/b")
        assert "unscoped_not_counted" not in grooming_accuracy(store, scope="git:a/b")

    def test_it_cannot_disagree_with_loop_debt_about_the_remainder(self, store):
        """The point of sharing _unscoped_remainder: one rule, one answer.

        Same store, same scope, same limit — the two tools report different
        windows by design, and must report the SAME remainder. This is the
        assertion that fails if either grows its own second copy of the rule.
        """
        self._done_with_ungraded_risk(store, "mine", "git:a/b")
        self._done_with_ungraded_risk(store, "legacy-a", "")
        self._done_with_ungraded_risk(store, "legacy-b", "")
        assert (grooming_accuracy(store, limit=10, scope="git:a/b")["unscoped_not_counted"]
                == loop_debt(store, limit=10, scope="git:a/b")["unscoped_not_counted"])


class TestLocalRootMemoisation:
    """local_root's git branch forks a subprocess for an answer that cannot
    change within the process (task:de2b48b1). derive() was already memoised
    for that exact stated reason; this is the same rule reaching its twin.

    What must NOT change is the refusal: caching may never make local_root
    hand back a root it would otherwise have declined to give.
    """

    def test_the_toplevel_is_forked_once_per_directory(self, tmp_path, monkeypatch):
        repo = git_repo(tmp_path / "r", "git@github.com:Org/Repo.git")
        monkeypatch.chdir(repo)
        scope_mod.reset_cache()
        here = scope_mod.derive()

        calls = []
        real = scope_mod.run_git

        def counting(args, **kwargs):
            calls.append(args)
            return real(args, **kwargs)

        monkeypatch.setattr(scope_mod, "run_git", counting)
        first = scope_mod.local_root(here)
        for _ in range(5):
            assert scope_mod.local_root(here) == first
        assert first == str(repo.resolve())
        assert [a for a in calls if "rev-parse" in a] == [["rev-parse", "--show-toplevel"]]

    def test_reset_cache_forgets_the_toplevel_too(self, tmp_path, monkeypatch):
        """Otherwise the function's name is a half-truth and a test that
        rebuilds a repo mid-process inherits the stale root."""
        repo = git_repo(tmp_path / "r", "git@github.com:Org/Repo.git")
        monkeypatch.chdir(repo)
        scope_mod.reset_cache()
        assert scope_mod.local_root(scope_mod.derive()) == str(repo.resolve())
        assert scope_mod._toplevel_cache
        scope_mod.reset_cache()
        assert not scope_mod._toplevel_cache

    def test_a_foreign_git_scope_still_never_borrows_a_cached_root(self, tmp_path, monkeypatch):
        """The guard runs before the cache, so warming it on this workspace
        cannot leak the root to a scope that names another repository."""
        repo = git_repo(tmp_path / "r", "git@github.com:Org/Repo.git")
        monkeypatch.chdir(repo)
        scope_mod.reset_cache()
        assert scope_mod.local_root(scope_mod.derive()) == str(repo.resolve())
        assert scope_mod.local_root("git:github.com/someone/else") is None

    def test_a_directory_with_no_toplevel_is_remembered_as_none(self, tmp_path, monkeypatch):
        """A failure is cached too — a directory that is not a repo now will
        not become one mid-process, and re-forking to rediscover that is the
        cost this change exists to remove."""
        monkeypatch.chdir(tmp_path)
        scope_mod.reset_cache()
        assert scope_mod._toplevel(str(tmp_path)) is None
        assert str(tmp_path.resolve()) in scope_mod._toplevel_cache
        assert scope_mod._toplevel(str(tmp_path)) is None


class TestWorkspaceHasOneHome:
    """The active pointer and a new task's Scope start from the same directory.

    task:b0f9f8de -- the TASKFW_SCOPE-or-cwd lookup was spelled out twice
    (scope.derive's default and mcp_server._workspace), identical only by
    coincidence. If they ever diverge, a task created here would be activated
    under one directory and scoped from another, and nothing would say so.
    """

    def test_env_override_reaches_both(self, tmp_path, monkeypatch):
        repo = git_repo(tmp_path / "r", "git@github.com:Org/Repo.git")
        monkeypatch.setenv("TASKFW_SCOPE", str(repo))
        scope_mod.reset_cache()
        assert m._workspace() == str(repo)
        assert scope_mod.derive() == "git:github.com/org/repo"

    def test_cwd_reaches_both_when_env_is_unset(self, tmp_path, monkeypatch):
        repo = git_repo(tmp_path / "r", "git@github.com:Org/Repo.git")
        monkeypatch.delenv("TASKFW_SCOPE", raising=False)
        monkeypatch.chdir(repo)
        scope_mod.reset_cache()
        assert Path(m._workspace()).resolve() == repo.resolve()
        assert scope_mod.derive() == "git:github.com/org/repo"

    def test_both_read_the_one_function(self, tmp_path, monkeypatch):
        monkeypatch.setattr(scope_mod, "workspace", lambda: str(tmp_path))
        scope_mod.reset_cache()
        assert m._workspace() == str(tmp_path)
        assert scope_mod.derive() == f"{scope_mod.PATH}{tmp_path.resolve()}"
