# DCM-BILL-45 — The apps fetch their AI configuration from BCO once a minute

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Goal: an app asks BCO for its AI configuration once a minute instead of every ten seconds.
- Today: `sync_ai_policy --watch` waits ten seconds after every fetch, up to 8640 requests per app and day, nearly all answered "unchanged". BCO allows 12000 per app and day; the core before version 5 needs about 17000 according to the Billing chat. BCO-AI-27 raises the limit to 25000 for those apps.
- Expected outcome:
  - **BILL45-01 Rhythm.** The running process waits 60 seconds after every fetch, also after a failed one. That is at most 1440 fetches per app and day.
  - **BILL45-02 Start.** After a start it still fetches at once, before any waiting.
  - **BILL45-03 Cost report.** The report to BCO still goes out at the start and then every 55 minutes.
- Accepted consequences: a change in BCO reaches an app after about a minute. An app that has never received a configuration and fails at its first fetch tries again after a minute instead of ten seconds; until then its AI calls are refused `not_served`, as today. All other apps keep working with their last good copy.
- Existing capabilities: the loop and its test on a simulated clock.

## Scope + non-goals
- In scope: the waiting time, the help text of `--watch`, the test, one sentence on the rhythm in `docs/design/assistant-chat.md`, the changelog entry.
- Explicit non-goals / do-not-touch: the sync a purchase triggers (`checkout/` and `checkout/attempts/`, limits of 10 seconds in `billing/purchase_sync.py`); the 55 minutes of the cost report; a setting for the rhythm; BCO and its limit; the start commands and pins of the apps; the version in `pyproject.toml`.
- Carried: none

## Tier · precondition / gate
- Tier: 2 (a changed default in a shared core, no new logic, no sensitive surface).
- Effort: 1/10.
- Release: lands on `main` without a new version, entry under "Unreleased"; goes out with the next planned dcm version. No version of its own.
- Precondition: no other Orchestrator writes in `django-core-micha`.
- Checked 2026-12-24: nothing else depends on the ten seconds. The core has no freshness check on the fetched state. BCO shows an app as disconnected after 90 seconds without contact, but only the old endpoint counts as contact, not `GET /api/app-config/`. The apps start the process without an interval of their own.

## Risks
- **The cost report slips over an hour** if the rhythm and the 55 minutes were mixed up. T1 checks the times of both.

## Required evidence
- DCM-BILL-45-T1 `tests/test_usage_report.py` (adapted): on the simulated clock the process fetches at second 0 and then every 60 seconds, with successful and with failing fetches, and reports at 0, 3300 and 6600 seconds.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- The loop and the help text: `src/django_core_micha/ai_policy/management/commands/sync_ai_policy.py:19`, `:40`
- Test on the simulated clock: `tests/test_usage_report.py` (`watch`, `test_the_watch_process_reports_at_its_start_and_then_hourly`, which counts 721 fetches in 7200 seconds today)
- Docs: `docs/design/assistant-chat.md:11`, `CHANGELOG.md`

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Use the configured `implementation` entry and the dispatch procedure in `orchestrate-codex/references/phase-dispatch.md`; fallback follows its "Implementation fallback" section. Dispatch only through `run-worker.py --wo DCM-BILL-45 --repo django-core-micha`. The tests of the core need `.venv-test/Scripts` first in the PATH.

Launch evidence: <fill per the shared adapter>.

## Review routing

Tier 2 without new logic: one independent review of the diff. No security review, no frontend.

## Verification

`tests.py --wo DCM-BILL-45 --select` once after the last fix. Acceptance through `acceptance.py`.

## Register + commit

- Register through `wo.py`, status `done` once the evidence is recorded. `pyproject.toml` keeps its version: `publish.yml` uploads only a version higher than the one on PyPI. Only own files.
- The order is implemented on the operator's other computer; the commit goes into the register row. The dcm version that contains the change is named to the Billing chat once it is published.

## Gate record

Gate #1 approved by the operator 2026-12-24 (chat "AUTH-Aufgaben koordinieren": "Freigegeben: DCM-BILL-45 (KI-Konfiguration einmal pro Minute) in django-core-micha", with the note that it gets no version of its own and goes out with the next planned dcm version after 5.5.0).

## Completion

- Built as in Part A: `sync_ai_policy --watch` waits `FETCH_SECONDS = 60` after every fetch, the help text says "every minute", one sentence in `docs/design/assistant-chat.md`, changelog entry under "Unreleased". `pyproject.toml` unchanged; no dcm version published.
- T1 asserts the fetch times (second 0, then every 60 seconds up to 7200) with successful and failing fetches, and the reports at 0, 3300 and 6600.
- Review: every configured route was closed (Codex quota hold, Claude subscription at the worker limit, Anthropic API above its monthly pace), so the three general lenses ran as native last resort on Sonnet, the same model family as the implementer. The prompt files were handed to the reviewers by path.
- Implementer (no shell) could not run the hook canary: hook coverage of that run is unverified.
- Part B: accurate
- Lessons learned: none


<!-- acceptance:begin -->
Acceptance (tests, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| DCM-BILL-45-T1 | T | pass | 2026-12-24 00:14 | .claude/scratch/acceptance-DCM-BILL-45 @0334320+80d97534; scope backend, 17 tests; wall 15.95s; reported test time 13.82s; files/classes: tests.test_usage_report 13.82s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
<!-- acceptance:end -->

<!-- closeout:begin -->
Close-out (generated by closeout_render.py from records; edit only outside these markers)

- Tier: 2
- Tests: gate backend: affected set GREEN listed 40 green 40 red 0 flaky-known 0 (source: .claude/scratch/test-gate/django-core-micha/DCM-BILL-45/backend.json)
- Acceptance: 1 pass, 0 fail, 0 unclear (source: django-core-micha/work-orders/DCM-BILL-45.md, acceptance block)
- Review: native/sonnet · lenses: requirements, engineering, tests · 0 raised · 0 accepted · worst accepted: none (source: .claude/scratch/review-quality/ledger.jsonl, .claude/scratch/review-DCM-BILL-45-r1/collected.json)
- Findings not accepted: none [Judgement: add per-finding reason text]
- Carried: opened none; resolved none (source: django-core-micha/work-orders/carried.md)
- Runtime/model: native/sonnet
- Part B: accurate | errors: ...
- Lessons learned: JUDGEMENT: add lessons learned
<!-- closeout:end -->