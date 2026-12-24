"""Open an encrypted tasks.db without a second copy of the key or the opener.

The opener, the key and the sqlite3-shaped adapter live in cli-graph's
`mac/encdb.py` (task:8b0561d1). This module loads that one file by path, so
there is a single implementation and a single key file (`secrets/memory.key`
in that repo). Nothing is imported for a plain file.

Location: TASKFW_ENCDB_PATH, else `../cli-graph/mac/encdb.py` next to this repo.
Every failure to open ciphertext raises EncryptedDBError saying what to fix.

Never open() a live database file here, not even to read its header. POSIX locks
belong to the process, so closing any descriptor on the file drops the locks
SQLite holds on it for every open connection. Another process that then closes
its connection believes it is the last one and deletes the WAL, and this process
keeps writing to the deleted file: every call returns ok and nothing reaches
disk (task:8b0561d1, 2026-12-24). SQLite is asked instead.

The stdlib's SQLite and apsw's are separate libraries that cannot see each
other's locks, so stdlib must not probe a file apsw holds either: closing the
probe deletes the WAL. open_any() therefore remembers each file it found to be
ciphertext and goes straight to cli-graph's opener, which reads the header
without closing the file (task:675629ed).
"""
from __future__ import annotations

import importlib.util
import os
import sqlite3
from pathlib import Path
from types import ModuleType

_REPO = Path(__file__).resolve().parents[2]
_module: ModuleType | None = None
_ciphertext: set[tuple[int, int]] = set()  # (device, inode) of files found to be encrypted


class EncryptedDBError(RuntimeError):
    """The encrypted DB cannot be opened; the message says why."""


def _encdb() -> ModuleType:
    global _module
    if _module is None:
        src = Path(os.environ.get("TASKFW_ENCDB_PATH") or _REPO.parent / "cli-graph" / "mac" / "encdb.py")
        if not src.is_file():
            raise EncryptedDBError(
                f"{src} not found; set TASKFW_ENCDB_PATH to cli-graph's mac/encdb.py"
            )
        spec = importlib.util.spec_from_file_location("_taskfw_encdb", src)
        if spec is None or spec.loader is None:
            raise EncryptedDBError(f"{src} is not a Python module; TASKFW_ENCDB_PATH must name a .py file")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _module = mod
    return _module


def open_encrypted(path: Path | str, *, readonly: bool = False, timeout: float = 5.0):
    """A sqlite3-shaped connection to an encrypted DB (errors arrive as sqlite3's)."""
    mod = _encdb()
    try:
        con = mod.open_db(path, readonly=readonly)
    except mod.EncDBError as e:
        raise EncryptedDBError(str(e)) from e
    # open_db takes a timeout but drops it for ciphertext and sets its own 5 s, so set ours here.
    con.execute(f"PRAGMA busy_timeout={round(timeout * 1000)}")
    return con


def _file_id(path: Path | str) -> tuple[int, int] | None:
    try:
        st = os.stat(path)
    except OSError:
        return None
    return st.st_dev, st.st_ino


def open_any(path: Path | str, *, readonly: bool = False, timeout: float = 5.0):
    """Plain files open with stdlib sqlite3 exactly as before; ciphertext through the shared opener."""
    if _file_id(path) in _ciphertext:
        return open_encrypted(path, readonly=readonly, timeout=timeout)
    if readonly:
        con = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True, timeout=timeout)
    else:
        con = sqlite3.connect(str(path), timeout=timeout)
    try:
        con.execute("PRAGMA schema_version").fetchone()  # the first read of the file
    except sqlite3.DatabaseError as e:
        con.close()
        if e.sqlite_errorcode != sqlite3.SQLITE_NOTADB:
            raise
        con = open_encrypted(path, readonly=readonly, timeout=timeout)
        if (found := _file_id(path)) is not None:
            _ciphertext.add(found)
    return con
