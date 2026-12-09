from django.core.management.base import BaseCommand
from django.db import connection

# Every other session in this database that holds or is waiting on a lock,
# oldest transaction first — the usual suspect for a migration stuck on
# ALTER TABLE is a session sitting "idle in transaction".
_LOCK_REPORT_SQL = """
SELECT
    a.pid,
    a.usename,
    a.application_name,
    a.state,
    date_trunc('second', now() - a.xact_start) AS xact_age,
    date_trunc('second', now() - a.state_change) AS state_age,
    left(regexp_replace(a.query, '\\s+', ' ', 'g'), 160) AS query,
    string_agg(
        DISTINCT l.mode || CASE WHEN l.granted THEN '' ELSE ' (WAITING)' END
            || ' on ' || coalesce(c.relname, l.locktype),
        ', '
    ) AS locks
FROM pg_stat_activity a
JOIN pg_locks l ON l.pid = a.pid
LEFT JOIN pg_class c ON c.oid = l.relation
WHERE a.datname = current_database()
  AND a.pid <> pg_backend_pid()
  AND (c.relname IS NULL OR c.relname NOT LIKE 'pg\\_%')
GROUP BY a.pid, a.usename, a.application_name, a.state, a.xact_start, a.state_change, a.query
ORDER BY a.xact_start NULLS LAST
"""


class Command(BaseCommand):
    help = (
        "Prints the database sessions holding or waiting on locks (PostgreSQL only). "
        "The deploy runs this when a migration can't get its lock in time (#454)."
    )

    def handle(self, *args, **options):
        if connection.vendor != "postgresql":
            self.stdout.write(f"lock_report: only supported on PostgreSQL (this database is {connection.vendor}).")
            return

        with connection.cursor() as cursor:
            cursor.execute(_LOCK_REPORT_SQL)
            rows = cursor.fetchall()

        if not rows:
            self.stdout.write("lock_report: no other sessions are holding locks.")
            return

        self.stdout.write(f"lock_report: {len(rows)} other session(s) holding or waiting on locks:")
        for pid, user, app, state, xact_age, state_age, query, locks in rows:
            self.stdout.write(
                f"  pid={pid} user={user} app={app or '-'} state={state} "
                f"xact_age={xact_age} state_age={state_age}\n"
                f"    locks: {locks}\n"
                f"    last query: {query}"
            )
