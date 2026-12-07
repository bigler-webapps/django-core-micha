# DCM-SCHED-1 — shared in-stack scheduler runner (dcm side of webapp-management WM-INF-227)

Pointer stub. Feature, decisions, evidence and rollout: `webapp-management/work-orders/WM-INF-227.md`. This ID exists so this repo can carry its own review rounds and landing; it restates only this repo's deliverable.

# A. Envelope

- **Goal.** Apps declare bare `manage.py` command names in `project.yaml` `infra.scheduled_commands`; today a hosted workflow runs them over the tailnet. The scheduler moves into each app's own stack. This repo provides the runner that stack runs.
- **Outcome.** A runner (`python -m django_core_micha.scheduler`) that runs the commands the app lists in its Django setting `SCHEDULED_COMMANDS` (operator decision 2026-12-07: the list lives in the app's own code, not in project.yaml, the runtime env or compose) and writes one heartbeat per app.
- **Scope.** The runner, its allowlist (bare names only, only what the setting lists), a database advisory lock so replicas and redeploys never run a command twice, the heartbeat file writer (W3 format: status, reason code, finish time), tests, CHANGELOG entry, minor version.
- **Exclusions.** No change to any existing app code, no new dependency, no major release; no change to how commands are declared; spesix is not touched (WM-INF-232).
- **Tier.** 3 (shared-core, runs production commands). A major version needs the operator's approval first.
- **Tests to write.** An undeclared command is refused; a second instance does not run a command twice; each declared command runs once per cadence; the heartbeat is written for ok and failed.
- **Binding documents for review.** `webapp-management/docs/operations-architecture.md` (P6 app business jobs live in the app or its in-stack scheduler; W3 one heartbeat format, failed, missing and skipped runs are red) and the contract in `webapp-management/ansible/roles/server_health/files/probe.py` `compute_jobs` (a heartbeat `ok` needs a fresh `last_success`; reason codes are a closed set). The scheduler exposes a heartbeat only through a mounted state directory; no network path, no secret.
- **Cadence.** Per-command cadence `name@<N>m` (N at least 5, dividing 1440) or the default daily 04:00 UTC; a missed slot is never run twice and never replayed (operator-agreed with the Infra Expertenchat 2026-12-07).
- **Prerequisite.** Gate #1 recorded in `webapp-management/work-orders/WM-INF-227.md` (webapp-management@b98149e4).

## Gate record

Gate #1: see the owning work order `webapp-management/work-orders/WM-INF-227.md` (approved by the operator 2026-12-06, placement option A confirmed by the Infra Expertenchat 2026-12-07).

## Completion

- Delivered: `django_core_micha.scheduler` (`declaration.py`, `engine.py`, `runner.py`, `__main__.py`), started as `python -m django_core_micha.scheduler`; commands from the app's Django setting `SCHEDULED_COMMANDS`; one PostgreSQL advisory lock per app; slot recorded as started before the command runs; lock re-checked every 5 s while a command runs (a command is killed if the lock is lost); heartbeat `scheduled-<app>.json` (result_version 1) in `SCHEDULER_STATE_DIR`; CHANGELOG 3.60.0, version 3.60.0 (minor).
- Tests: 63 in `scheduler/tests` (declaration, engine, runner incl. real two-session advisory lock and a real subprocess killed on lock loss) plus `tests/test_declared_dependencies.py`, all green. Selection runs, not a full-scope gate.
- Review: round 1 (5 lenses) raised 11 findings; round 2 (5 lenses) raised 10; delta review of the blocker fix (regression, sec_review) raised 1. Accepted and fixed: slot persisted only after the run, lock lost during a run, cadence change stalling a command, invalid replacement overwritten by the old holder, weak persistence, takeover and settings tests (7 accepted after deduplication, worst accepted: blocker). Rejected with reason: missing `run_scheduler` management command (the Envelope names the module entry), late run of the current slot after an outage (once, no backlog), new command baselined as ok (waits for its next slot, no run is missing), missing `skipped` (a standby writes nothing), duplicate with `scheduled-commands.yml` (cutover matter, per app), state without `interval` after upgrade (this version was never released, no such state exists).
- Part B: accurate.
