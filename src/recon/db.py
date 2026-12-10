"""Read-only SQLite access shared by the activities."""
import os
import sqlite3

DB_PATH = os.getenv("RECON_DB", "data/recon.db")
_ALLOWED = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION}


def connect(path: str | None = None) -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{path or DB_PATH}?mode=ro", uri=True)
    conn.set_authorizer(lambda action, *_: sqlite3.SQLITE_OK if action in _ALLOWED else sqlite3.SQLITE_DENY)
    return conn


def select(sql: str, params: tuple = (), max_rows: int = 100, path: str | None = None) -> dict:
    s = sql.strip().rstrip(";")
    if ";" in s or s.split(None, 1)[0].upper() not in ("SELECT", "WITH"):
        raise ValueError("only a single SELECT statement is allowed")
    conn = connect(path)
    try:
        cur = conn.execute(s, params)
        rows = cur.fetchmany(max_rows + 1)
        return {"columns": [d[0] for d in cur.description], "rows": [list(r) for r in rows[:max_rows]],
                "truncated": len(rows) > max_rows}
    finally:
        conn.close()
