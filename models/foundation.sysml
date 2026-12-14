package Foundation {
    doc /* Cross-cutting: configuration, database schema, migration, logging.
         * A shared dependency of every other part, not a peer subsystem.
         *
         * Corresponds to taskfw/config.py, taskfw/db/schema.py,
         * taskfw/db/connect.py, and taskfw/log.py.
         *
         * Two properties of this part are load-bearing elsewhere in the model
         * and are recorded here because they are easy to lose in a refactor:
         *
         *   1. Schema is ONE declarative structure (schema.TABLES) that
         *      generates DDL, drives migration, and is read directly by tests.
         *      There is no second definition, so no parity check is needed to
         *      keep two definitions aligned.
         *
         *   2. Connection pragmas (WAL, busy_timeout, foreign_keys) are set in
         *      connect() and nowhere else. Several processes write the same
         *      SQLite file concurrently, so this is correctness, not tuning.
         *      The file may be SQLCipher ciphertext (task:8b0561d1): connect()
         *      opens it through taskfw/db/encrypted.py:open_any and then
         *      applies the same pragmas, so the rule is unchanged. open_any
         *      itself only honours its timeout argument, which on ciphertext
         *      takes a busy_timeout pragma (task:67c17870). The one
         *      other opener is taskfw/memory_shared.py, for the memory database
         *      named by TASKFW_MEMORY_DB: taskfw does not own that file, so it
         *      sets busy_timeout only and never migrates it or changes its
         *      journal mode. */

    part def Foundation {
        doc /* One declarative schema, one set of connection pragmas —
             * see the package doc for why both are load-bearing. */
    }
}
