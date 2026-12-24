# CLAUDE.md — Hey Famly (family-app)

Hey Famly (heyfamlyapp.com) is a live family-management app: calendar, tasks, chores,
school, meals and recipes, shopping, vehicles, property and vacations
(Oak City Software Solutions). Public repo: never commit secrets or real family data.

## Stack
- Python 3.11, Django, PostgreSQL 16; one Django app per module (`calendar_events`, `tasks`, `chores`, `school`, `cookbook`, …), project config in `family_project/`
- Settings per environment: `family_project.settings.{dev,ci,...}`
- Django test runner for unit tests; pytest + Playwright for E2E (`e2e/`), BrowserStack weekly

## Commands
- `pip install -r requirements.txt` (dev extras: `requirements-dev.txt`)
- `python manage.py migrate --settings=family_project.settings.dev` and `runserver --settings=family_project.settings.dev`
- Unit tests: `python manage.py test --settings=family_project.settings.ci`
- Migration check: `python manage.py makemigrations --check --dry-run`
- Lint: `ruff check .` (rule set and exclusions in `ruff.toml`; `ruff format` is a follow-up, not wired in yet)
- Coverage: `coverage run manage.py test --settings=family_project.settings.ci && coverage report` (config in `.coveragerc`)

## Rules
- Roadmap: GitHub milestones "Release 3: Hub" and "Release 4: Smart" (Skylight parity). Build only what an issue's acceptance criteria ask for.
- Every user-facing change updates its help page in `templates/help/topics/` and adds a `WHATS_NEW` entry in `helpcenter/content.py` (#459).
- Every new feature or module gets its Free/Family row in `docs/PLANS.md` and the gate or cap it says (#446).
- Kid permissions follow `docs/KID_PERMISSIONS.md`.
- Migrations are additive (expand/contract, `docs/deploy/migrations.md`).
- Work on branches and open PRs; don't push to `main`.

## Sources of truth

| Topic | Lives in |
|---|---|
| Roadmap | GitHub milestones "Release 3: Hub" and "Release 4: Smart" |
| Plan gating (Free vs. Family) | `docs/PLANS.md` (#446) |
| Help center rules | `templates/help/topics/`, `helpcenter/content.py` (#459) |
| Kid permissions | `docs/KID_PERMISSIONS.md` (#448) |
| Migration safety (expand/contract, lock handling) | `docs/deploy/migrations.md` (#454) |
| TLS / certbot | `docs/deploy/tls-certbot.md` (#344) |
| Postgres-in-Docker cutover | `docs/deploy/postgres-migration.md` |
| Self-hosted analytics (Umami) | `docs/deploy/umami-analytics.md` (#358) |
| Data retention | `docs/deploy/data-retention.md` |
| Site-down / redeploy steps | `docs/runbooks/site-down.md` |
| Backup locations, restore steps | `docs/runbooks/backup-restore.md` |
| CI/CD gate, Dependabot | `.github/workflows/`, `.github/dependabot.yml`, this file's Rules above |
| Verifying a change end to end | `.claude/skills/verify/SKILL.md` |
| Grooming the backlog (making issues Ready, splitting, sprint prep) | `.claude/skills/groom-backlog/SKILL.md` |
| Nightly run status | the open "Nightly status" issue (label `nightly-status`) |

## Decisions

Each settled owner decision, one line: who, date, issue. Seeded from closed issues and docs that
record a date — add a line here only when a decision is actually dated somewhere, don't guess.

- liljoker919, 2026-12-10, #448 — kids see the whole family's chore/routine/stars chart, but can
  only tick off items assigned to their own member (`docs/KID_PERMISSIONS.md`).
- liljoker919, 2026-12-19, #483 — CI gate splits by speed: lint + security scan +
  `makemigrations --check` on every PR (required, fast); unit/integration tests on push to
  `main` only where a deploy depends on them; the full suite (coverage, E2E, migrations from an
  empty DB, security) nightly; BrowserStack cross-browser weekly.
- liljoker919, 2026-12-24, #509 — Dependabot never proposes framework major versions
  (Django). A monthly check (`framework-majors.yml`) opens an "Investigate" issue when one ships;
  the upgrade waits until every requirement supports it.

## Weekly sprint workflow

This repo runs as its own weekly team: every sprint delivers one feature here, plus bug fixes. Sprints run
Sunday to Saturday. Plan: [Weekly sprint operating plan](https://claude.ai/artifact/GjpS1pUptKwSeBeiXcQSRn).

**Labels**
- `sprint:current`: in this week's sprint. `sprint:next`: refined and Ready for a coming sprint
  (refine as far ahead as you like). Tickets can still join a sprint mid-week, Ready or not:
  new features, bugs or chores. If one arrives without "Done when", write the acceptance
  criteria as your first step and ask if any are unclear.
- `sprint-goal`: the week's one feature. Bugs and chores in the sprint don't carry it.
- `source:nightly`: opened by a failed nightly run. These come before feature work.
- `blocked`: waiting on another issue. `flaky`: a quarantined test.
- `needs-chris`: you have a question only Chris can answer. Adding it alerts him.
- `risk:high`: Chris reviews the PR before merge.

**How a run works** (a run starts when Chris comments `@claude` on an issue, or assigns it)
1. Read this file and the whole issue first, including "Blocked by" and "Don't change".
   If a criterion needs a product decision, or anything in "When to stop and ask" below
   applies, ask (see below) and stop.
2. Comment a short plan on the issue: approach, files, tests to add.
3. Branch `<type>/<issue-number>-<short-slug>` from an up-to-date main.
4. Write the tests for each acceptance criterion first, then the code. Stay in scope:
   anything else you find becomes a new issue, not part of this PR.
5. Run lint and the tests (see Commands). Open a PR with `Closes #<n>` and fill in the
   PR template, mapping each criterion to its test. Don't merge it; Chris merges.
   Open the PR yourself with `gh pr create` and confirm it exists with `gh pr view`: a
   "Create PR" link in your comment doesn't count. If `gh pr create` fails, put the error
   in the status comment's `Blockers:`.
6. Finish with a status comment on the issue, in exactly this shape. The daily standup
   is built from these comments:

   ```
   **Status (YYYY-MM-DD)**
   Done: what changed, with the PR link
   Next: the next step for this issue, or "ready for review"
   Blockers: none, or the question and who must answer it
   ```

**When to stop and ask.** User-visible behavior the issue doesn't cover, weakening a
security, audit or privacy protection, a paid service, a dependency with a non-permissive
license, a migration that can't be rolled back, or acceptance criteria that conflict.
To ask: post one comment that starts `Question for @liljoker919:` with the question and
the options you see (with your recommendation), add the `needs-chris` label (the Needs
Chris alert workflow notifies him), end with the status comment (`Blockers:` = the
question), and stop. Don't guess on these. Chris answers on the thread and comments
`@claude` to resume.

**Nightly runs.** The test workflows also run on a schedule (07:17 UTC). The Nightly
report workflow logs each result on the "Nightly status" issue and opens a
`source:nightly` bug on failure. Never loosen an assertion or delete a test to turn a
nightly green.
