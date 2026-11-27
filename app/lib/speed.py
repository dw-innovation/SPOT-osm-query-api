"""The settings of the speed work (CAP-speed1/3) and the check that the database has its indexes.

`TAG_TOKENS` (default `auto`): "=" on an ordinary key is answered from the GIN index on
`spot_tag_tokens(tags)` that `sql/speed.sql` of the import repository creates, instead of reading
`tags->>key` of every row. `auto` uses it when every table the view reads has that index (checked
in the database, remembered for `SPEED_CHECK_SECONDS`, default 30, so an import or a migration is
noticed), `on` always (the migration must have run), `off` never (today's SQL). The answers are
the same either way; only the time differs.

`TEMP_TABLES` (default `on`): the objects of a node that takes part in a relation are put in an
indexed temporary table before the join (`lib/constructor.py`), so the join probes an index instead
of comparing every pair. `off` keeps the single query.
"""

import os
import threading
import time

from psycopg2 import sql

_lock = threading.Lock()
_remembered = {"until": 0.0, "value": False}


def setting(name: str, default: str) -> str:
    return os.getenv(name, default).strip().lower()


def temp_tables_enabled() -> bool:
    return setting("TEMP_TABLES", "on") not in ("off", "false", "0", "no")


# The tables the view reads (or the table itself) and whether each has an index on the tokens.
TOKEN_INDEXES_SQL = sql.SQL(
    """
    SELECT COALESCE(bool_and(EXISTS (
        SELECT 1 FROM pg_index i
        WHERE i.indrelid = t.oid AND i.indisvalid AND pg_get_indexdef(i.indexrelid) LIKE '%spot_tag_tokens%'
    )), FALSE)
    FROM (
        SELECT c.oid FROM pg_class c WHERE c.oid = {view}::regclass AND c.relkind IN ('r', 'p')
        UNION
        SELECT d.refobjid FROM pg_rewrite r
        JOIN pg_depend d ON d.objid = r.oid AND d.classid = 'pg_rewrite'::regclass
        JOIN pg_class base ON base.oid = d.refobjid AND base.relkind IN ('r', 'p')
        WHERE r.ev_class = {view}::regclass AND d.refobjid <> r.ev_class
    ) t(oid)
    """
)


def tag_tokens_ready(connection=None) -> bool:
    """True when "=" may read the token index (`TAG_TOKENS`, see the module's text)."""
    mode = setting("TAG_TOKENS", "auto")
    if mode in ("off", "false", "0", "no"):
        return False
    if mode in ("on", "true", "1", "yes"):
        return True
    now = time.monotonic()
    with _lock:
        if now < _remembered["until"]:
            return _remembered["value"]
    value = False
    try:
        if connection is None:
            from .database import get_db
            connection = get_db()
        with connection.cursor() as cursor:
            cursor.execute(TOKEN_INDEXES_SQL.format(view=sql.Literal(os.getenv("TABLE_VIEW"))))
            value = bool(cursor.fetchone()[0])
        connection.rollback()
    except Exception:
        # no database (a test of the SQL text), a table view that is not there: today's SQL
        try:
            connection.rollback()
        except Exception:
            pass
        return False
    with _lock:
        _remembered["until"] = now + float(os.getenv("SPEED_CHECK_SECONDS", "30"))
        _remembered["value"] = value
    return value


def forget() -> None:
    """Forget the remembered check (tests, and a migration run while the service is up)."""
    with _lock:
        _remembered["until"] = 0.0
