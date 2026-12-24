"""tasks.db may be SQLCipher-encrypted (task:8b0561d1); the stores must not notice.

The opener, key lookup and adapter live in cli-graph's mac/encdb.py and are
loaded by path (taskfw/db/encrypted.py). These tests use a throwaway key file,
never the real one, and skip when apsw or that file is not available.
"""
from __future__ import annotations

import sqlite3

import pytest

apsw = pytest.importorskip("apsw")

from taskfw.db import encrypted
from taskfw.memory import MemoryStore
from taskfw.store import TaskStore
from taskfw.task import Task

KEY = "cd" * 32


@pytest.fixture
def enc_path(tmp_path, monkeypatch):
    try:
        mod = encrypted._encdb()
    except encrypted.EncryptedDBError as e:
        pytest.skip(str(e))
    keyfile = tmp_path / "memory.key"
    keyfile.write_text(KEY + "\n")
    monkeypatch.setattr(mod, "KEY_FILE", keyfile)
    mod._key_cache.clear()

    plain = tmp_path / "plain.db"
    store = TaskStore(plain)
    tid = store.save(Task(title="Encrypt the task store")).id
    store.close()
    src = apsw.Connection(str(plain), flags=apsw.SQLITE_OPEN_READWRITE | apsw.SQLITE_OPEN_URI)
    out = tmp_path / "tasks.db"
    src.execute("VACUUM INTO ?", (f"{out.as_uri()}?cipher=sqlcipher&hexkey={KEY}",))
    src.close()
    assert not out.read_bytes().startswith(b"SQLite format 3")
    yield out, tid
    mod._key_cache.clear()


def test_plain_and_missing_files_open_with_stdlib_sqlite(tmp_path):
    p = tmp_path / "p.db"
    for _ in range(2):  # missing, then existing
        con = encrypted.open_any(p)
        assert isinstance(con, sqlite3.Connection)
        con.execute("CREATE TABLE IF NOT EXISTS t(x)")
        con.close()


def test_store_reads_and_writes_an_encrypted_file(enc_path):
    path, tid = enc_path
    with pytest.raises(sqlite3.DatabaseError):
        sqlite3.connect(path).execute("select * from tasks")
    store = TaskStore(path)
    assert store.get(tid).title == "Encrypt the task store"
    new = store.save(Task(title="Written through the adapter")).id
    store.close()
    again = TaskStore(path)
    assert again.get(new).title == "Written through the adapter"
    again.close()


def test_search_and_memory_work_on_an_encrypted_file(enc_path):
    path, tid = enc_path
    store = TaskStore(path)
    assert [t.id for t in store.search("encrypt")] == [tid]
    # a malformed FTS5 query must still fall back to LIKE, not raise apsw's error
    store.search('"unbalanced')
    mem = MemoryStore(conn=store.conn)
    rec = mem.record("encrypted-memory", "Memories are written on the encrypted connection too.", tid)
    assert rec["learned_from"] == [tid]
    assert mem.recall("encrypted")
    store.close()


def test_wrong_key_fails_with_a_clear_error(enc_path, tmp_path):
    path, _ = enc_path
    mod = encrypted._encdb()
    mod._key_cache.clear()
    (tmp_path / "memory.key").write_text("ef" * 32 + "\n")
    with pytest.raises(encrypted.EncryptedDBError, match="wrong key"):
        TaskStore(path)


@pytest.mark.parametrize("opener", [encrypted.open_any, encrypted.open_encrypted])
def test_the_callers_timeout_reaches_an_encrypted_connection(enc_path, opener):
    """encdb ignores `timeout` on ciphertext and sets 5000 ms itself, so the caller's
    value was silently lost: the kitty hook asks for 2 s and waited up to 5 (task:67c17870)."""
    path, _ = enc_path
    for seconds in (2, 0.5):
        con = opener(path, readonly=True, timeout=seconds)
        assert con.execute("PRAGMA busy_timeout").fetchone()[0] == seconds * 1000
        con.close()


def test_an_encdb_path_python_cannot_load_is_a_clear_error(tmp_path, monkeypatch):
    src = tmp_path / "encdb.txt"
    src.write_text("")
    monkeypatch.setattr(encrypted, "_module", None)
    monkeypatch.setenv("TASKFW_ENCDB_PATH", str(src))
    with pytest.raises(encrypted.EncryptedDBError, match="TASKFW_ENCDB_PATH"):
        encrypted._encdb()


def test_a_second_open_of_an_encrypted_file_keeps_the_first_ones_wal(enc_path):
    """The stdlib probe and apsw are separate SQLite libraries that cannot see each other's
    locks: probing a file apsw holds deleted its WAL, and later writes never reached disk
    (task:675629ed)."""
    path, _ = enc_path
    held = encrypted.open_any(path)
    held.execute("PRAGMA journal_mode=WAL").fetchall()
    held.execute("CREATE TABLE lock_probe(x)").fetchall()
    held.execute("INSERT INTO lock_probe VALUES (1)")
    held.commit()
    wal = path.with_name(path.name + "-wal")
    before = wal.stat().st_ino
    encrypted.open_any(path).close()
    assert wal.exists() and wal.stat().st_ino == before
    held.execute("INSERT INTO lock_probe VALUES (2)")
    held.commit()
    fresh = encrypted.open_any(path, readonly=True)
    assert fresh.execute("SELECT count(*) FROM lock_probe").fetchone()[0] == 2
    fresh.close()
    held.close()
