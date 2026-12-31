# DCM-DX-28 — The health check stays fast on a loaded host

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Ziel: `healthz` no longer reports an app as unhealthy only because reading all migration files took longer than the limit of 3 seconds.
- Expected outcome:
  1. The migration files of the app are read once per process. Every later check reuses them.
  2. Which migrations the database has applied is read from the database in every check, so a migration that is missing in the database is still reported, also when it goes missing while the process runs.
  3. What counts as healthy, the answers, the texts, the 3 second limit and the 10 second result cache stay as they are.
  4. If the first reading takes longer than the limit, this one check reports the timeout as today, and the reading is still used by the next check.
  5. Parallel checks do not read the files several times, and an error while reading is not kept.
- Existing capabilities: the process-wide result cache with its lock in the same file.

## Scope + non-goals
- In scope: the migration check of `healthz`, tests, `CHANGELOG.md`, version bump (with the package).
- Carried: none
- Non-goals: a longer time limit, other checks, the start scripts, the monitoring.

## Tier · precondition / gate
- Tier: 2 (changed logic; what counts as healthy stays the same). Effort: 3/10.
- Package: DCM-AUTH-16, DCM-NOTIF-37 and DCM-DX-28 are one package: one session, one release. The Tier 1 entry DCM-DX-22 joins it.

## Risks
- Main risk: a pending migration is no longer reported because too much is kept. Outcome 2 and T1 cover it.
- Each check runs in its own thread with its own database connection; a kept object must not hold on to the connection of a finished check.
- Rollback: the previous version.

## Required evidence
- T1, extended file `tests/test_health_view.py`: the files are read once over several checks; a migration removed from the database after the first check is reported; a failed first reading is repeated; a first reading beyond the limit is used by the next check; parallel checks read once.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- **Place:** `src/django_core_micha/health/views.py:171-196` (`_check_migrations`), `:67-77` (limits, cache, lock), `:80` onwards (`_bounded_checks`, threads with a shared limit).
- **Django:** `MigrationExecutor` builds a `MigrationLoader`, which reads all migration modules and the applied migrations in one step (`django/db/migrations/loader.py`).
- **Test reset:** `reset_healthz_cache` in the same file is used by the tests.

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Follow `orchestrate-codex` and its `references/phase-dispatch.md`.

## Review routing

Tier 2 without frontend: requirements, engineering and tests, one round over the diff of the whole package.

## Verification

Acceptance protocol `work-orders/DCM-DX-28.acceptance.json`. No CI run of its own beyond the release run.

## Register + commit

Per `AGENTS.md` → Finalize. The completion report names the published version.

## Gate record

Gate #1 approved by the operator 2026-12-31 (chat "AUTH-Aufgaben koordinieren", answer "Freigeben und starten" to the three packages): package DCM-DX-28, DCM-NOTIF-37, DCM-AUTH-16 with DCM-DX-22, including its minor or patch release.

## Completion

