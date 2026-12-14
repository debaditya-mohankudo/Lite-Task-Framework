"""Scope — which project a task belongs to, derived once and spelled one way.

WHY THIS IS NOT A PATH. The obvious scope is the working directory, and the
store already computes one (`mcp_server._workspace()`) and throws it away. It was
thrown away for a good reason that nobody wrote down: an absolute path is an
absolute path *on one machine*. It does not survive a move, a second checkout,
or a worktree, and it leaks a home directory into every row.

The evidence that free-text project identity fragments is already in this
database, in `task_commits.repo` — a caller-supplied column holding five
spellings of the same two projects (an absolute path, a bare name, a `~`-path,
an empty string). That is what happens when every writer decides for itself.
So this module is the only place a scope is produced, and both writers
(`Task.scope` and `task_commits.repo`) go through it — a second derivation
would just be a sixth convention.

THE SCHEME PREFIX IS LOAD-BEARING. A scope is `git:<host>/<path>` when it came
from a remote and `path:<abs>` when it did not. The prefix exists so two scopes
derived by different routes can never compare equal by accident, and so a
reader can always tell *how* a scope was known rather than guessing. A bare
string would make a fallback indistinguishable from a real answer, which is the
one failure mode this project refuses.

WHAT ORIGIN COSTS. A monorepo has one origin for many sub-projects, so this is
coarser than the working directory and will call two sibling projects the same
scope. That is a real loss, stated rather than papered over. It buys the
opposite case, which is more common here: worktrees and second clones of one
repo resolve to a single scope, which a path-based answer gets wrong today.

FAILING OPEN. Deriving a scope runs `git`. Every failure mode — not a repo, no
origin, git absent, git hung — returns the `path:` fallback rather than raising,
matching `backfill.git_log`'s established shape. A scope is a filter, and a
missing filter must degrade to "unscoped", never to a blocked write.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

from taskfw.gitutil import run_git
from taskfw.log import get_logger

log = get_logger(__name__)

#: Prefix for a scope derived from a git remote — portable across machines.
GIT = "git:"

#: Prefix for a scope that fell back to the working directory. Distinguishable
#: from GIT on purpose: see "THE SCHEME PREFIX IS LOAD-BEARING" above.
PATH = "path:"

#: Prefix for a caller-supplied repo string that could not be resolved to a
#: real directory, so no derivation was possible — see `for_repo`. Kept
#: verbatim after the prefix: unverified is not the same as wrong.
HINT = "hint:"

#: Seconds to wait on `git remote get-url`. Generous — this is a local read of
#: .git/config, so anything approaching this means git is wedged, not slow.
TIMEOUT = 10

#: scp-style remote: user@host:path. Not a URL, so urlparse cannot read it.
_SCP_RE = re.compile(r"^(?:[^@/]+@)?([^:/]+):(.+)$")

#: url-style remote: scheme://[user@]host[:port]/path
_URL_RE = re.compile(r"^[a-z][a-z0-9+.-]*://(?:[^@/]+@)?([^:/]+)(?::\d+)?/(.+)$", re.IGNORECASE)

#: Derivation is a subprocess and both writers call it on every write, while a
#: repository's origin does not change within a process's lifetime. Keyed by
#: the resolved directory, so two worktrees of one repo still each pay once.
_cache: dict[str, str] = {}

#: `local_root`'s git toplevel, memoised on exactly the terms `_cache` above
#: states. Same subprocess cost, same unchanging answer, same key — the
#: resolved directory — because the toplevel is a property of the
#: directory, not of the scope string we were asked about (task:de2b48b1).
#: Keying it on the scope instead would survive a change of workspace and hand
#: back the previous checkout's root, which is the one answer `local_root` refuses.
#: Holds None for a directory with no readable toplevel, so a failure is
#: remembered rather than re-forked on every call.
_toplevel_cache: dict[str, str | None] = {}


def normalise_remote(url: str) -> str | None:
    """`git:<host>/<path>` for a remote URL, or None if it is not one.

    Pure and git-free so the normalisation rule — the part that actually
    decides whether two clones agree — is testable without a repository.

    SSH and HTTPS spellings of one remote must land on the same string or the
    fragmentation this module exists to end just reappears under a new name.
    Both are reduced to host plus path, lowercased, with a `.git` suffix and
    surrounding slashes removed:

        git@github.com:Org/Repo.git      -> git:github.com/org/repo
        https://github.com/Org/Repo.git  -> git:github.com/org/repo
        ssh://git@github.com/Org/Repo    -> git:github.com/org/repo
    """
    url = (url or "").strip()
    if not url:
        return None
    match = _URL_RE.match(url) or _SCP_RE.match(url)
    if not match:
        return None
    host, path = match.group(1), match.group(2)
    path = path.strip("/")
    if path.lower().endswith(".git"):
        path = path[: -len(".git")]
    path = path.strip("/")
    if not host or not path:
        return None
    return f"{GIT}{host.lower()}/{path.lower()}"


def _resolve_key(cwd: str) -> str:
    """The cache key for a directory: its resolved absolute path, or `cwd`
    itself if resolution fails.

    One home for the fallback both `derive()` and `_toplevel()` need — each
    memoises a subprocess result per directory and must agree on what
    "the same directory" means, including the unlikely case where `resolve()`
    itself raises (a broken symlink, a permissions error). Two independent
    copies of this same three-line block is exactly the kind of duplication
    `gitutil.run_git` was already factored out to remove for the subprocess
    calls themselves; this removes it one layer up, for their shared key.
    """
    try:
        return str(Path(cwd).resolve())
    except OSError:
        return str(cwd)


def _origin_url(cwd: str) -> str | None:
    """`git remote get-url origin` in cwd, or None for any failure at all.

    Every failure is the same answer on purpose. A caller cannot act
    differently on "not a repo" than on "git is missing" — both mean no remote
    is knowable here — so distinguishing them would only add branches nobody
    can use. run_git already logs a process-level failure (missing binary,
    timeout); a clean non-zero exit is the common case for a scope derivation
    (most directories are not git repos at all), so it is logged quieter here
    than backfill's equivalent, which treats it as closer to an error.
    """
    out = run_git(["remote", "get-url", "origin"], cwd=cwd, timeout=TIMEOUT)
    if out is None:
        return None
    if out.returncode != 0:
        log.debug("scope: no origin in %s", cwd)
        return None
    return out.stdout.strip() or None


def workspace() -> str:
    """The directory this process is working in: TASKFW_SCOPE, else the cwd.

    The one home for that resolution (task:b0f9f8de). Two questions start
    from it -- "which project owns this?" (`derive()`) and "which task is
    open in this window?" (`mcp_server._workspace`) -- and they used to spell
    the lookup out separately, identical by coincidence rather than by
    construction. A change to one (a new override, symlink handling) would
    have silently keyed the active pointer and a new task's Scope off two
    different directories. Read on every call, never memoised: the env can
    change under a caller (tests monkeypatch it), and the answer is cheap.
    """
    return os.environ.get("TASKFW_SCOPE") or os.getcwd()


def derive(cwd: str | None = None) -> str:
    """The scope for a working directory. Never raises, never returns empty.

    Prefers the git origin; falls back to the resolved absolute path under the
    `path:` prefix. TASKFW_SCOPE overrides the *directory being asked about*,
    not the answer — an operator pointing it at another checkout still gets
    that checkout's origin, so the override cannot be used to smuggle in a
    sixth spelling of a project name.
    """
    cwd = cwd or workspace()
    key = _resolve_key(cwd)
    if key in _cache:
        return _cache[key]
    url = _origin_url(key)
    scope = (normalise_remote(url) if url else None) or f"{PATH}{key}"
    _cache[key] = scope
    log.debug("scope: %s -> %s", key, scope)
    return scope


def for_repo(repo: str = "") -> str:
    """The scope for a commit's `repo` hint — `task_commits.repo`'s one writer.

    `repo` arrives as free text from two very different callers: `backfill`
    hands over a real directory it is about to run `git log` in, while
    `tasks__add_commit` takes whatever a caller typed. Both end up in the same
    column, which is precisely how that column came to hold five spellings of
    two projects. Routing both through here gives them one vocabulary.

    Four outcomes, and the prefix always says which happened:

      empty               -> derive() on the working directory
      already a scope     -> returned unchanged (`git:`, `path:`, `hint:`)
      a real directory    -> derive() on that directory (`git:` or `path:`)
      anything else       -> `hint:<what the caller said>`, verbatim

    The pass-through makes this idempotent, so a caller can hand back the
    Scope a record already carries (the value tasks__context shows). Without
    it that value is not a directory, so it came back as `hint:git:...`, and
    `derive()` on it produced `path:<cwd>/git:...`: a confident scope for a
    project that does not exist (task:2a7eacc8). Nothing is invented. The
    caller's prefix already says how the scope was known.

    The third case is the interesting one. An unresolvable string — a bare
    repo name, a `~`-path from another machine — cannot be turned into a real
    scope, and quietly deriving the *server's* cwd instead would put a
    confident wrong answer where an honest unknown belongs. So the caller's
    text is kept exactly as given under a prefix that marks it unverified: it
    can never compare equal to a derived scope, and nothing is destroyed.
    """
    repo = (repo or "").strip()
    if not repo:
        return derive()
    if repo.startswith((GIT, PATH, HINT)):
        return repo
    try:
        expanded = Path(repo).expanduser()
        if expanded.is_dir():
            return derive(str(expanded))
    except OSError as exc:
        log.debug("scope: could not stat repo hint %r (%s)", repo, exc)
    return f"{HINT}{repo}"


def for_files(files: list[str] | None) -> str | None:
    """The one git scope every absolute path in `files` lives in, else None.

    A task's `files` say where its work is, which the server's launch
    directory does not. Only absolute (or `~`) paths count. A relative path
    has no root of its own, and reading it against the server's cwd would
    just restate the answer this exists to replace. A path that does not
    exist yet, such as a file the task will create, is resolved from its
    nearest existing ancestor.

    The answer is all-or-nothing. If the paths span two repos, or any of them
    sits outside a git checkout (a `path:` scope names a directory, not a
    project), there is no single project to name, so this returns None and
    the caller falls back rather than picking one.
    """
    roots: set[Path] = set()
    for f in files or []:
        p = Path(f).expanduser()
        if not p.is_absolute():
            continue
        root = _checkout_root(p)
        if root is None:
            return None
        roots.add(root)
    # git runs once per checkout, not once per directory: twelve files in
    # twelve directories of one repo cost one subprocess, not twelve (~17 ms
    # each, measured on task:ff8e0dfa).
    scopes = {derive(str(r)) for r in roots}
    if len(scopes) != 1:
        return None
    (only,) = scopes
    return only if only.startswith(GIT) else None


def _checkout_root(path: Path) -> Path | None:
    """The nearest directory at or above `path` holding a `.git` entry, else None.

    A filesystem walk, not a git call. `.git` is a directory in a normal
    clone and a file in a worktree, and `exists()` covers both.
    """
    d = path if path.is_dir() else path.parent
    while True:
        if (d / ".git").exists():
            return d
        if d == d.parent:
            return None
        d = d.parent


def for_create(repo: str = "", files: list[str] | None = None) -> tuple[str, str]:
    """A new task's scope and which source set it: (scope, source).

    In order of precedence:

      explicit    -- the caller named the repo; routed through for_repo, so a
                     path or an existing scope value both work
      files       -- the task's absolute `files` all sit in one git repo
      server_cwd  -- neither, so the directory the server runs in, as before

    The server's cwd comes last because it is the directory where a session
    began, not where the work is. One session can create tasks for several
    repos, and that fallback stamped them all with the first repo
    (task:ff8e0dfa). The source is returned so that a fallback is visible
    instead of looking like a decision.
    """
    if (repo or "").strip():
        return for_repo(repo), "explicit"
    from_files = for_files(files)
    if from_files:
        return from_files, "files"
    return derive(), "server_cwd"


def reset_cache() -> None:
    """Forget every derived scope and toplevel. For tests, which build repos
    mid-process.

    Clears both caches, because a test that rebuilds a repository under one
    directory invalidates the origin and the toplevel together — leaving
    either behind would make this function's name a half-truth.
    """
    _cache.clear()
    _toplevel_cache.clear()


def local_root(scope: str) -> str | None:
    """The local directory `scope`'s relative paths resolve against, or None.

    `Task.files` holds paths relative to a project root (`taskfw/task.py`, not
    an absolute path). Before `Task.scope` a reader had to guess that root;
    now the scope carries the answer, and this turns it back into a directory
    where one is knowable from here:

      path:<abs>   -> that directory, if it still exists
      git:<id>     -> the git toplevel of `workspace()`, but ONLY when <id> is
                      also that directory's scope. A `git:` scope names a repo,
                      not a checkout; which checkout is the reader's, and the
                      only one this process can point at is its workspace's.
      hint:<raw>   -> nothing resolvable, by construction
      '' unscoped  -> not recorded, never invented

    Never raises and never guesses: a foreign `git:` scope returns None rather
    than the current repo's root, because a wrong path is worse than an
    absent one. The workspace is read once, so the directory the guard approves
    is the directory the root comes from (task:b6edc688).
    """
    if scope.startswith(PATH):
        root = scope[len(PATH):]
        try:
            return root if Path(root).is_dir() else None
        except OSError:
            return None
    if scope.startswith(GIT):
        here = workspace()
        if derive(here) == scope:
            return _toplevel(here)
    return None


def _toplevel(cwd: str) -> str | None:
    """`git rev-parse --show-toplevel` for a directory, memoised per process.

    Split out of `local_root` so the memoisation has the same shape, the same
    key, and the same lifetime as `derive`'s — one subprocess per directory,
    for an answer that cannot change while the process runs. `local_root` used
    to fork this on every call, which put ~20 ms on every full
    `tasks__context` bundle, the sole pull path an agent has (task:de2b48b1).

    Deliberately reached only from inside `local_root`'s `derive(here) == scope`
    guard, which stays outside the cache: a foreign `git:` scope must never
    consult this at all, or a cached root would be exactly the borrowed
    answer the guard exists to prevent.

    Fails open like everything else here — any git failure is None, and the
    None is cached too, since a directory that has no toplevel now will not
    grow one mid-process either.
    """
    key = _resolve_key(cwd)
    if key in _toplevel_cache:
        return _toplevel_cache[key]
    out = run_git(["rev-parse", "--show-toplevel"], cwd=key, timeout=TIMEOUT)
    root = None
    if out is not None and out.returncode == 0:
        root = out.stdout.strip() or None
    _toplevel_cache[key] = root
    log.debug("scope: toplevel %s -> %s", key, root)
    return root
