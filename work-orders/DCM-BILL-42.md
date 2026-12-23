# DCM-BILL-42 — Every app reports its AI costs to BCO

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Goal: BCO sees what AI costs in every app. Since DCM-BILL-27 removed the old sender, the costs stay in the app.
- Expected outcome:
  - **Reported by itself**: an app that reads its AI configuration from BCO also reports its AI costs there, at the latest one hour after a call. No new service, no new setting, no step in the app. It works in apps without the billing part too.
  - **What is sent**: for the current and the previous month, per account the sum in USD and the part that was free of charge for the person. The account is the same number BCO already knows from purchases; a call paid by a team counts for the account that pays the team. No name, no e-mail address, no text, no single call. A call paid by a team whose row no longer exists (the payer's account was deleted) is left out and never counted for the member; BCO keeps the last amount of the deleted account.
  - **What counts**: every finished call at the price fixed when it started, also when the tokens on the account did not cover it. Calls over a Claude subscription cost nothing extra and are not reported.
  - **A state, not a queue**: every report carries the full sums of the month, so a failed or lost report is made good by the next one. BCO being unreachable, old or refusing never disturbs AI calls or the reading of the configuration; the log names the error code.
  - **Shared release** of DCM-CHAT-49, DCM-PRIV-16, DCM-BILL-41 and this order as the next free minor version; the entries under "Unreleased" become its changelog, and its first line says that an app that sells has to declare `DCM_AI_PAID`. No migration.
  - **Maana** on `develop` is pinned to it and declares `DCM_AI_PAID = True` in the same commit.
- Existing capabilities: the guard's record of every call with price and usage, the bounded transport with the app credential, the running process that reads the configuration every ten seconds, the receiving side in BCO (BCO-BILL-11).

## Scope + non-goals
- In scope: the outcomes above in `django-core-micha`, their tests, the shared release, the pin and the declaration in `maana` on `develop`.
- Explicit non-goals / do-not-touch: BCO; the app's own cost records and billing pages; what a person pays; the pins of the other apps (jg-ferien raises its own; the rest follow with their move to the new core); any promotion.
- A call that finishes only after its reservation was closed as abandoned is not reported (rare; row 060e09ab, DCM-BILL-40, stays open), as do the other open rows of `ai_guard.py`.
- Carried: none

## Tier · precondition / gate
- Tier: 3 (billing; account numbers and amounts leave the app).
- Effort: 3/10.
- Precondition: BCO-BILL-11 is deployed on staging (met 2026-12-23, `fcdcafd`), DCM-BILL-41 has landed (one writer at a time in this repo).

## Risks
- **More than intended leaves the app.** The report holds the month, account numbers and amounts, nothing else; a test pins the whole body.
- **Load**: the sums are taken over the calls of two months once an hour, not at every configuration read.

## Required evidence
- DCM-BILL-42-T1: the exact body for free, token-paid and team-paid calls, for text and audio, including a call above the balance; a call of a team whose row is gone is left out and not counted for the member; open and released calls and other months do not count; the same with and without the billing app installed.
- DCM-BILL-42-T2: once an hour and not at every read; a refusal, a missing route or a timeout is logged with its code and disturbs neither the configuration nor the next report.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- Record of every call: `src/django_core_micha/ai_policy/models_guard.py:52` (`AIGuardReservation`: `month`, `mode`, `price`, `usage`, `settled_micros` only for free calls, `pool_team_id`)
- Cost from price and usage: `src/django_core_micha/ai_policy/guard_pricing.py` (`cost`)
- Payer of a team: `src/django_core_micha/billing/models.py` (`BillingTeam.payer`); account reference as sent with a purchase: `src/django_core_micha/billing/purchase_checkout.py:172`
- Transport: `src/django_core_micha/ai_policy/transport.py`; the running process: `src/django_core_micha/ai_policy/management/commands/sync_ai_policy.py`; reading of the configuration: `ai_policy/app_config_sync.py`; condition `bco_configured` in `ai_policy/app_config.py`
- Month as the limits count it: `src/django_core_micha/ai_policy/cap_ledger.py` (`month_start`)
- Receiving side: `bigler-consult/docs/api-contract.md`, "Monthly AI cost state of an app (BCO-BILL-11)"; one month per call, at most 5000 accounts and 2 MiB; the transport of the core limits only answers today
- Tests in `maana` that fake the detector have to clear the cache between tests (DCM-PRIV-16)
- Tests: `tests/test_ai_policy_transport.py`, `tests/test_app_config_sync.py`, `tests/test_ai_guard_without_billing.py`; new test `tests/test_usage_report.py`
- Release: `pyproject.toml`, `CHANGELOG.md`
- Maana: `backend/backend/settings.py:39` (billing settings), `backend/backend/e2e_settings.py`

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Use the configured `implementation` entry and the dispatch procedure in `orchestrate-codex/references/phase-dispatch.md`; fallback follows its "Implementation fallback" section. Dispatch only through `run-worker.py --wo DCM-BILL-42 --repo django-core-micha`.

Launch evidence: <fill per the shared adapter>.

## Review routing

Tier 3: general lenses and `sec_review`, concurrently. No frontend in the diff.

## Verification

`tests.py --wo DCM-BILL-42 --select` once after the last fix; the shared core allows `--full shared-core`. Acceptance through `acceptance.py`.

## Register + commit

- Register through `wo.py`. A push of `pyproject.toml` or `src/**` to `main` publishes at once: push code, version and changelog together, only own files (`work-orders/flakes.jsonl` is foreign), and confirm the release on PyPI. Minor release, normal flow.
- Report the published version to the coordinating chat at once, before the Maana step: jg-ferien waits for it.
- Maana afterwards, on `develop`: pin and declaration in ONE commit, otherwise Maana becomes free on staging. Check first that no other session writes there (`work-orders/MAANA-TRN-7.md` is foreign). No promotion.
- Staging read for the whole series: health 200 and `pip show`; backend memory before and after, and proof that the provider packages were loaded at the start of the server (DCM-CHAT-49, Completion); time of a first and a second search of the same synthetic text, and two simultaneous first searches of about 1200 characters each (DCM-PRIV-16 and its rows in `work-orders/carried.md`); a person of the group "user" still pays with tokens (DCM-BILL-41); BCO staging holds a cost row of Maana whose sum equals the one computed in the app.
- Then set all four orders to `done`, each with its evidence in its Completion.

## Gate record

Gate #1 approved by the operator 2026-12-23 (BCO Expertenchat: "Freigegeben, alle Cores übergibst du dem Core Expert zur Koordination", answer to: implement both orders, BCO up to staging, then a new core version with Maana on staging)

2026-12-23 · Operator · decision "releases erst nach Ende der Reihe" (chat "Core Expert"): code, tests and changelog land on `main` without a new version; one shared version, the pin in `maana` and the staging checks of DCM-CHAT-49, DCM-PRIV-16, DCM-BILL-41 and DCM-BILL-42 follow with DCM-BILL-42. Parts A to C were adapted to this by the coordinating chat before the start.

2026-12-23 · coordinating chat "Core Expert": the case of a deleted payer added on the answer of the BCO Expertenchat, which owns the content; the approved scope is unchanged.

2026-12-23 · Operator · decision "Ergänzung freigeben" (chat of the Orchestrator of DCM-BILL-42): the addition of `7caf89c` to Part A and to DCM-BILL-42-T1 is approved: a call paid by a team whose row no longer exists is left out and never counted for the member; BCO keeps the last amount of the deleted account.

## Completion


<!-- acceptance:begin -->
Acceptance (tests, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| DCM-BILL-42-T1 | T | pass | 2026-12-23 11:55 | .claude/scratch/acceptance-DCM-BILL-42 @487b358+96bba729; scope backend, 14 tests, batched x2; shared batch wall 12.20s; reported test time 10.26s; files/classes: tests.test_ai_policy_transport 0.06s, tests.test_app_config_sync 0.11s, tests.test_usage_report 10.10s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-BILL-42-T2 | T | pass | 2026-12-23 11:55 | .claude/scratch/acceptance-DCM-BILL-42 @487b358+96bba729; scope backend, 45 tests, batched x2; shared batch wall 12.20s; reported test time 10.26s; files/classes: tests.test_ai_policy_transport 0.06s, tests.test_app_config_sync 0.11s, tests.test_usage_report 10.10s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
<!-- acceptance:end -->

<!-- closeout:begin -->
Close-out (generated by closeout_render.py from records; edit only outside these markers)

- Tier: 3
- Tests: gate backend: affected set GREEN listed 51 green 47 red 0 flaky-known 0 removed 1 (source: .claude/scratch/test-gate/django-core-micha/DCM-BILL-42/backend.json)
- Acceptance: 2 pass, 0 fail, 0 unclear (source: django-core-micha/work-orders/DCM-BILL-42.md, acceptance block)
- Review: native/sonnet · lenses: requirements, engineering, tests, sec_review · 13 raised · 11 accepted · worst accepted: defect (source: .claude/scratch/review-quality/ledger.jsonl, .claude/scratch/review-DCM-BILL-42-r1/collected.json, .claude/scratch/review-DCM-BILL-42-r2/collected.json)
- Findings not accepted: e95631b5 none-for-rejected by_design; 2795e8f5 none-for-rejected incorrect (reasons in the notes below)
- Carried: opened 71e5a4f3, 72117377, 38eaedb3, e1f47811, cb47ca61; resolved none (source: django-core-micha/work-orders/carried.md)
- Runtime/model: native/sonnet
- Part B: accurate
- Lessons learned: a change of Part A after Gate #1 needs the operator's own line in the Gate record before the handover, otherwise the landing stops; a test of sums needs one account with several sources
<!-- closeout:end -->

Orchestrator notes (2026-12-23):

- Implementation by the native writer (Sonnet), the regular final route: codex was exhausted, claude_subscription over its worker limit, claude_api over its budget pace, the Google routes cannot write. The writer ran no tests (no shell).
- Both review rounds ran as native last resort on Sonnet for the same reasons (the Google CLIs are not installed on this PC), so author and reviewers are of the same model family.
- Own edits of the Orchestrator before the closing round: the version and the changelog heading, the tests for the accepted findings of round 1, one sentence in `docs/design/assistant-chat.md` (a call finishing after its hold was closed as abandoned is left out).
- Round 1, not accepted: a test that calls over a Claude subscription are not reported (they never create a reservation, the only source of the report); the load of the hourly sum (measured: pricing 100,000 calls takes 0.2 s).
- Two findings on the open Maana step are not in the counts; that step is part of this order and follows the release.
- `.venv-test` did not exist on this PC and was created for the test runs (ignored by git).
- Release: 5.4.0 is on PyPI (`publish.yml` run 51320353498 on `3ae6625`). The first two runs failed at the collection of `test_driver_logging.py` (import of `httpx`), nothing was uploaded; the Orchestrator of DCM-BILL-41 repaired it in `c127c9b`. Earlier runs skip the tests while the version is already on PyPI, so the red test showed only at the release.
- The amendment of DCM-BILL-41 (`resume` refused in a free app, reviewed there) landed before the upload and is part of 5.4.0.
- Full local core suite on `758d2d0`: 3919 of 3920 green, two flakes recorded. The red one, `test_checkout_restart.py`, relied on two rows getting different timestamps (coarse Windows clock) and is repaired after the release; test only, read by the Orchestrator.
- Maana: `5702a2f` pins 5.4.0 and declares `DCM_AI_PAID = True` in the same commit (backend suite 2556 passed, 4 skipped, test management 77 passed; two review rounds by fresh native reviewers, the closing one without findings); `a2bfb12` raises the pin to 5.4.1.
- Staging read 2026-12-23: the sum of the app for its paying account in 2026-12 is 3814 micros (0.003814 USD), free 0; BCO staging holds exactly this row for maana/staging/2026-12.
- 5.4.1 (`ed1136c`, `publish.yml` run 51327171561) followed because the staging timing showed a gap of DCM-PRIV-16; see there. The first builds of Maana did not find it for about 10 minutes: uv keeps the package index for that long.
- No promotion.
