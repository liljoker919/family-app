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

## Rules
- Roadmap: GitHub milestones "Release 3: Hub" and "Release 4: Smart" (Skylight parity). Build only what an issue's acceptance criteria ask for.
- Every user-facing change updates its help page in `templates/help/topics/` and adds a `WHATS_NEW` entry in `helpcenter/content.py` (#459).
- Every new feature or module gets its Free/Family row in `docs/PLANS.md` and the gate or cap it says (#446).
- Kid permissions follow `docs/KID_PERMISSIONS.md`.
- Migrations are additive (expand/contract, `docs/deploy/migrations.md`).
- Work on branches and open PRs; don't push to `main`.

## Weekly sprint workflow

This repo runs as its own weekly team: one feature a week plus bug fixes. Sprints run
Sunday to Saturday. Plan: [Weekly sprint operating plan](https://claude.ai/artifact/GjpS1pUptKwSeBeiXcQSRn).

**Labels**
- `sprint:current`: in this week's sprint. `sprint:next`: refined and Ready, starts next Sunday.
- `sprint-goal`: the week's one feature. Bugs and chores in the sprint don't carry it.
- `source:nightly`: opened by a failed nightly run. These come before feature work.
- `blocked`: waiting on a decision or another issue. `flaky`: a quarantined test.
- `risk:high`: Chris reviews the PR before merge.

**How a run works** (a run starts when Chris comments `@claude` on an issue, or assigns it)
1. Read this file and the whole issue first, including "Blocked by" and "Don't change".
   If the issue lacks acceptance criteria, or a criterion needs a product decision,
   comment the question, add `blocked`, and stop.
2. Comment a short plan on the issue: approach, files, tests to add.
3. Branch `<type>/<issue-number>-<short-slug>` from an up-to-date main.
4. Write the tests for each acceptance criterion first, then the code. Stay in scope:
   anything else you find becomes a new issue, not part of this PR.
5. Run lint and the tests (see Commands). Open a PR with `Closes #<n>` and fill in the
   PR template, mapping each criterion to its test. Don't merge it; Chris merges.
6. Finish with a status comment on the issue, in exactly this shape. The daily standup
   is built from these comments:

   ```
   **Status (YYYY-MM-DD)**
   Done: what changed, with the PR link
   Next: the next step for this issue, or "ready for review"
   Blockers: none, or the question and who must answer it
   ```

**Nightly runs.** The test workflows also run on a schedule (07:17 UTC). The Nightly
report workflow logs each result on the "Nightly status" issue and opens a
`source:nightly` bug on failure. Never loosen an assertion or delete a test to turn a
nightly green.
