"""Class mode storage (optional). Stores only {class code, misconception id, topic, time}.

Disabled entirely when DATABASE_URL is unset. Run `python -m redline.db` to migrate;
the app also applies the idempotent schema on first use.
"""

from __future__ import annotations

import os
import secrets
from pathlib import Path

SCHEMA = (Path(__file__).parent / "schema.sql").read_text(encoding="utf-8")
ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I/L
_migrated = False


class DBUnavailable(Exception):
    pass


def enabled() -> bool:
    return bool(os.getenv("DATABASE_URL"))


def _conn():
    if not enabled():
        raise DBUnavailable("DATABASE_URL is not set")
    import psycopg

    global _migrated
    try:
        conn = psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=8, autocommit=True)
    except psycopg.Error as e:
        raise DBUnavailable(type(e).__name__) from e
    if not _migrated:
        conn.execute(SCHEMA)
        _migrated = True
    return conn


def new_code() -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(6))


def create_class(name: str) -> str:
    with _conn() as c:
        for _ in range(5):
            code = new_code()
            if c.execute("insert into classes (code, name) values (%s, %s) on conflict do nothing", (code, name)).rowcount:
                return code
    raise DBUnavailable("could not allocate a class code")


def class_name(code: str) -> str | None:
    with _conn() as c:
        row = c.execute("select name from classes where code = %s", (code,)).fetchone()
    return row[0] if row else None


def add_event(code: str, misconception_id: str, topic: str) -> bool:
    with _conn() as c:
        if not c.execute("select 1 from classes where code = %s", (code,)).fetchone():
            return False
        c.execute(
            "insert into misconception_events (class_code, misconception_id, topic) values (%s, %s, %s)",
            (code, misconception_id, topic),
        )
    return True


def summary(code: str, days: int = 14) -> tuple[int, list[tuple[str, int]]]:
    with _conn() as c:
        rows = c.execute(
            "select misconception_id, count(*) from misconception_events "
            "where class_code = %s and created_at > now() - make_interval(days => %s) "
            "group by 1 order by 2 desc, 1",
            (code, days),
        ).fetchall()
    return sum(n for _, n in rows), [(m, n) for m, n in rows]


# ponytail: per-instance fallback when the database is down; the cap is only global with DATABASE_URL.
_local_usage: dict[str, int] = {}


def take_ai_call(cap: int) -> bool:
    """Count one model call against today's (UTC) global cap. False when the cap is reached."""
    try:
        with _conn() as c:
            row = c.execute(
                "insert into ai_usage (day, calls) values ((now() at time zone 'utc')::date, 1) "
                "on conflict (day) do update set calls = ai_usage.calls + 1 where ai_usage.calls < %s "
                "returning calls",
                (cap,),
            ).fetchone()
        return row is not None and cap > 0
    except Exception:  # noqa: BLE001 - never block a learner on a counter failure
        import datetime

        day = datetime.datetime.now(datetime.UTC).date().isoformat()
        if _local_usage.get(day, 0) >= cap:
            return False
        _local_usage[day] = _local_usage.get(day, 0) + 1
        return True


def ai_calls_today() -> int | None:
    try:
        with _conn() as c:
            row = c.execute("select calls from ai_usage where day = (now() at time zone 'utc')::date").fetchone()
        return row[0] if row else 0
    except Exception:  # noqa: BLE001
        import datetime

        return _local_usage.get(datetime.datetime.now(datetime.UTC).date().isoformat(), 0)


def health() -> str:
    if not enabled():
        return "disabled"
    try:
        with _conn() as c:
            c.execute("select 1")
        return "ok"
    except Exception:  # noqa: BLE001 - health must never raise
        return "error"


if __name__ == "__main__":
    with _conn():
        print("schema applied")
