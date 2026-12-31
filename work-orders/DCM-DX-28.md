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

- Release 5.19.0. Implementation: claude/sonnet; fixes and release: Orchestrator.
- Review: package round 1, recorded in `work-orders/DCM-NOTIF-37.md` (agy/gemini-helium-medium, requirements,
  engineering, tests); for this WO: 2 findings raised, both rejected as nits (reset helper, executor signature).
- Tests: gate affected set green, 41 tests; acceptance T1 pass.
- Tier: the register row says 3, the approved Envelope says 2 (what counts as healthy is unchanged); reviewed as the
  Envelope orders. `wo.py` cannot lower a tier.
- Part B: accurate


<!-- acceptance:begin -->
Acceptance (tests, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| DCM-DX-28-T1 | T | pass | 2026-12-31 22:20 | .claude/scratch/acceptance-DCM-DX-28 @c4e567c+ebafc2f5; scope backend, 41 tests; wall 20.16s; reported test time 11.73s; files/classes: tests.test_health_view 3.03s, tests.test_health_view.TestBackwardCompat 8.12s, tests.test_health_view.TestConfigCheck 0.01s, tests.test_health_view.TestDbFailureRedaction 0.00s, tests.test_health_view.TestMigrationFilesAreKept 0.45s, tests.test_health_view.TestMigrationsCheck 0.00s, tests.test_health_view.TestVersionInfo 0.11s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup; wall 22.81s; reported test time 0.50s; files/classes: tests.test_security_abuse_bounds 0.50s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
<!-- acceptance:end -->