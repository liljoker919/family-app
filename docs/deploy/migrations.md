# Database migrations on deploy

How `.github/workflows/deploy.yml` runs migrations on the Lightsail box, what
happens when one can't get a lock, and how to write migrations that don't break
the running site (#454).

## What the deploy does

1. `git reset --hard origin/main`: the new code is on disk, but gunicorn keeps
   serving the **old** code from memory until step 4.
2. `migrate`, with Postgres `lock_timeout=15s`, up to 3 attempts.
3. `collectstatic`.
4. `systemctl restart family-app`: gunicorn now serves the new code.

The old code runs against the new schema between steps 2 and 4. That window is
usually a few seconds, but it's longer if a migration is slow.

## When a migration can't get its lock

Schema changes (`ALTER TABLE`) need an exclusive lock on the table. If another
session holds a lock on that table, usually a connection sitting
`idle in transaction`, the migration waits.

- After 15 seconds the migration fails instead of waiting indefinitely. Each
  migration is its own transaction, so nothing is half-applied, and the next
  attempt continues from the first unapplied migration.
- After each failed attempt the deploy log shows `manage.py lock_report`: every
  other session holding or waiting on locks, with its state, how long its
  transaction has been open, and its last query.
- If all 3 attempts fail, the deploy stops with a clear message and **does not
  restart the app**. The site keeps serving the previous code, plus any
  migrations that did apply (which is safe when they're additive; see below).
  Fix whatever the lock report shows, then re-run the deploy from the Actions
  tab.

Before #454 the migration simply waited. GitHub's SSH step timed out after 10
minutes and the restart never ran, which is what happened to #449's
`school.0007`.

## Writing migrations that are safe for the old code

Because old code briefly runs against the new schema, a migration must not
remove anything the **currently deployed** code still reads or writes.

**Safe in a single deploy (additive):**
- adding a table
- adding a nullable column, or a column with a default
- adding an index (on large tables, consider `AddIndexConcurrently`)
- data migrations that only add or fill rows

**Needs two deploys (expand, then contract):**
- dropping or renaming a column or table
- making a column NOT NULL that the old code might leave empty

Do it in two PRs:

1. **Expand.** Add the new column or table, backfill it, and switch the code
   over to it. Leave the old column in place; it's just unused.
2. **Contract.** Once step 1 is deployed, drop the old column in a separate PR.
   By then no running code reads it.

Example: #449 moved the kid's login from `Student.user` to
`FamilyMember.user`. `school.0005` and `school.0006` (add and backfill) were
expand. `school.0007` (drop `Student.user`, require `Student.member`) was
contract and should have shipped in a later PR. Shipped together, the old code
could hit the dropped column during the window above.
