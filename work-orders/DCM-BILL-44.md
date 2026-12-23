# DCM-BILL-44 — AI costs paid from a shared balance survive the deletion of a member's account

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Goal: the monthly AI costs an app reports to BCO stay right when a person with a seat deletes the account.
- Today: with the account of a member all their calls disappear, also those the shared balance of the payer has paid. The next report carries the lower sum of the month, and BCO replaces the right amount by it.
- Expected outcome:
  - **BILL44-01 Calls paid from a shared balance stay.** When an account is deleted, its settled calls paid from the balance of another person's team remain and count for that payer as before. The sums of the current and the previous month do not change by the deletion.
  - **BILL44-02 Nothing leads back to the person.** What remains holds month, model, price, usage, amounts and the paying team. It holds no user, and no reference or fingerprint from which the person, a chat or a project can be found.
  - **BILL44-03 Everything else goes as today:** calls paid from own tokens, free calls, calls that were still open, and all calls of a payer who deletes the own account.
  - **BILL44-04 Every way of deleting counts:** the person's own deletion, by an administrator, by a command, and of several accounts at once.
- Calls that are already gone cannot be recovered; the changelog says so.
- Release: together with DCM-BILL-43 in one minor version. This order lands first, without a new version, with its entry under "Unreleased".
- Existing capabilities: the report counts calls of a shared balance by paying team and does not need the user; the ledger of the shared balance already survives the deletion of a member; `AICostRecord` keeps its rows without the user.

## Scope + non-goals
- In scope: the outcomes above in `django-core-micha`, one migration, tests, `docs/design/billing.md` (what remains after a deletion), the changelog entry.
- Explicit non-goals / do-not-touch: the report's format and BCO; `AICostRecord` and the metering tables; how long calls are kept; the version in `pyproject.toml`; the pins of the apps.
- The other open rows of `ai_guard.py` stay open.
- Carried: 71e5a4f3 (DCM-BILL-42)

## Tier · precondition / gate
- Tier: 3 (billing and what remains of a deleted person).
- Effort: 3/10.
- Precondition: none.
- Package: one Orchestrator session implements DCM-BILL-44 and then DCM-BILL-43 and releases both in one version.
- Rollback: the migration only allows an empty user; older code keeps working with the remaining rows.

## Risks
- **Personal data remains by mistake.** The fingerprint is computed from the user id among other things, and a reference can name a chat turn; both have to go, not only the link to the user.
- **A call that ends after the deletion.** Its settlement finds nothing and charges nothing, as today; it must not fail in a new way.
- **Code that expects a user on every call** must cope with the remaining rows.

## Required evidence
- DCM-BILL-44-T1 `tests/test_usage_report.py` (extended): the sums of both months for the payer are equal before and after the deletion of a member, for one account and for several at once; the deleted payer and own-token calls behave as today.
- DCM-BILL-44-T2 `src/django_core_micha/billing/tests/test_ai_metering_account_deletion.py` (extended): what remains contains neither user, reference nor fingerprint of the person, also with two remaining calls of the same person; own, free and open calls are gone; a late settlement charges nothing.
- DCM-BILL-44-T3 the migration runs on a table with rows, and `tests/test_ai_guard.py`, `tests/test_ai_guard_abandoned_holds.py`, `tests/test_ai_policy_only_install.py` and `src/django_core_micha/billing/tests/test_team_pool_guard.py` stay green.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- The call: `src/django_core_micha/ai_policy/models_guard.py:52` (`AIGuardReservation`: `user` cascades, `reference` unique, `request_fingerprint`, `purpose`, `pool_team_id` without a foreign key); latest migration `ai_policy/migrations/0011_remove_team_route.py`
- The fingerprint and its parts: `src/django_core_micha/ai_policy/ai_guard.py:82`; references of chat turns `:42`, `src/django_core_micha/assistant/turns.py:556`
- Readers of the user of a call: `ai_guard.py:190`-`:290` (`settle`, `_debit_own_tokens`, `_record_metering`, `_locked`, `_free`), `assistant/chat_billing.py:32`, `assistant/turns.py:59`
- The report: `src/django_core_micha/ai_policy/usage_report.py:55` (`_accounts`), `:78` (`_payers`)
- `ai_policy` also runs without the billing app: `tests/test_ai_guard_without_billing.py`, `tests/test_usage_report_without_billing.py`
- What a deletion removes in billing: `src/django_core_micha/billing/models.py:7`-`:225`
- Documentation: `docs/design/billing.md` ("AI cost metering and token debits"), `CHANGELOG.md`

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Use the configured `implementation` entry and the dispatch procedure in `orchestrate-codex/references/phase-dispatch.md`; fallback follows its "Implementation fallback" section. Dispatch only through `run-worker.py --wo DCM-BILL-44 --repo django-core-micha`. The tests of the core need `.venv-test/Scripts` first in the PATH.

Launch evidence: <fill per the shared adapter>.

## Review routing

Tier 3: general lenses and `sec_review`, concurrently. No frontend in the diff.

## Verification

`tests.py --wo DCM-BILL-44 --select` once after the last fix; the shared core allows `--full shared-core`. Acceptance through `acceptance.py`. Self-started CI test runs wait while more than 5 jobs wait for our runners; no CI run of its own after landing.

## Register + commit

- Register through `wo.py`, status `in-review` until the shared release with DCM-BILL-43, then `done`. `pyproject.toml` keeps its version here: `publish.yml` uploads only a version higher than the one on PyPI. Only own files (`work-orders/flakes.jsonl` is foreign).
- No step in `maana`; the fix reaches Maana with its next core pin and must be there before Maana is promoted to production.

## Gate record

Gate #1 approved by the operator 2026-12-23 (chat "AUTH-Aufgaben koordinieren": "alles ist freigegeben ausser UCM-BILL-21", in answer to the question about DCM-BILL-44 and DCM-BILL-43).

Operator decision 2026-12-23 (chat "AUTH-Aufgaben koordinieren", reply "Ersetzen" to the question whether to replace the test file in the protocol and complete the order after a green run, or to except the criterion): DCM-BILL-44-T3 selects `tests/test_ai_policy_only_install.py` instead of `tests/test_ai_guard_without_billing.py`. The old file is skipped whenever the billing app is installed; the new one runs it without billing and fails when a test is skipped. Part A and the protocol are updated; the criterion itself stays.

## Completion


<!-- acceptance:begin -->
Acceptance (tests, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| DCM-BILL-44-T1 | T | pass | 2026-12-23 23:07 | .claude/scratch/acceptance-DCM-BILL-44 @5779d2e+da39a3ee; scope backend, 17 tests, batched x3; shared batch wall 23.64s; reported test time 19.30s; files/classes: src.django_core_micha.billing.tests.test_ai_metering_account_deletion 0.77s, src.django_core_micha.billing.tests.test_team_pool_guard 2.28s, tests.test_ai_guard 1.26s, tests.test_ai_guard_abandoned_holds 0.69s, tests.test_ai_policy_only_install 2.25s, tests.test_usage_report 12.04s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-BILL-44-T2 | T | pass | 2026-12-23 23:07 | .claude/scratch/acceptance-DCM-BILL-44 @5779d2e+da39a3ee; scope backend, 5 tests, batched x3; shared batch wall 23.64s; reported test time 19.30s; files/classes: src.django_core_micha.billing.tests.test_ai_metering_account_deletion 0.77s, src.django_core_micha.billing.tests.test_team_pool_guard 2.28s, tests.test_ai_guard 1.26s, tests.test_ai_guard_abandoned_holds 0.69s, tests.test_ai_policy_only_install 2.25s, tests.test_usage_report 12.04s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-BILL-44-T3 | T | pass | 2026-12-23 23:07 | .claude/scratch/acceptance-DCM-BILL-44 @5779d2e+da39a3ee; scope backend, 53 tests, batched x3; shared batch wall 23.64s; reported test time 19.30s; files/classes: src.django_core_micha.billing.tests.test_ai_metering_account_deletion 0.77s, src.django_core_micha.billing.tests.test_team_pool_guard 2.28s, tests.test_ai_guard 1.26s, tests.test_ai_guard_abandoned_holds 0.69s, tests.test_ai_policy_only_install 2.25s, tests.test_usage_report 12.04s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
<!-- acceptance:end -->

<!-- closeout:begin -->
Close-out (generated by closeout_render.py from records; edit only outside these markers)

- Tier: 3
- Tests: gate backend: affected set GREEN listed 81 green 78 red 0 flaky-known 0 (source: .claude/scratch/test-gate/django-core-micha/DCM-BILL-44/backend.json)
- Acceptance: 3 pass, 0 fail, 0 unclear (source: django-core-micha/work-orders/DCM-BILL-44.md, acceptance block)
- Review: codex/gpt-6.2-sol, codex/gpt-6.3-astra, native/sonnet · lenses: requirements, engineering, tests, sec_review · 25 raised · 17 accepted · worst accepted: blocker (source: .claude/scratch/review-quality/ledger.jsonl, .claude/scratch/review-DCM-BILL-44-r1/collected.json, .claude/scratch/review-DCM-BILL-44-r2/collected.json, .claude/scratch/review-DCM-BILL-44-r2-patch-delta-a2/collected.json)
- Findings not accepted: 76c033d6 defect by_design; 1570aab4 defect already_handled; 7713d72b defect by_design; f9677fa7 defect out_of_scope; f0ce3469 defect by_design; 535f443a defect by_design; 7003973b defect already_handled; c468add3 defect by_design [Judgement: calls a deleted payer made on another person's shared balance stay because that payer's report needs them (76c033d6); the test results the reviewers missed come from the test gate and acceptance (1570aab4, 7003973b); the queries per deleted user are the price of the row locks (7713d72b, c468add3); the original reference in `AICostRecord` and the ledger is outside Part A and carried (f9677fa7); a team goes only with its payer's account, and its retained rows go with it (f0ce3469, 535f443a)]
- Carried: opened 148dcfc9, 043b6747, 61cddb13, ed1e97ee; resolved 71e5a4f3 (source: django-core-micha/work-orders/carried.md)
- Runtime/model: codex/gpt-6.2-sol, codex/gpt-6.3-astra, native/sonnet
- Part B: accurate
- Lessons learned: a worker's `--own-path` names files, not a directory; a deletion hook that locks rows needs its lock order checked against the settlement in the first round; an acceptance row has to select test files that run with the billing app installed, or the runner counts a skipped file as not run.
<!-- closeout:end -->
- Built: settled calls paid from the shared balance of another person's team stay after an account deletion, without user, fingerprint, purpose or original reference, dated to the start of their month (`ai_policy/guard_deletion.py`, migration `ai_policy/0012`). All other calls of the account are deleted as before. No version change of its own; released with DCM-BILL-43 as 5.5.0 (on PyPI 2026-12-23).
- Launch: implementation codex/gpt-6.3-astra (L3); fixes codex/gpt-6.2-sol and codex/gpt-6.3-astra; the last blocker fix (deadlock between a bulk deletion and a running settlement), a changelog sentence and one paragraph in `billing.md` by the Orchestrator (claude/claude-sonnet-5-6).
- Small change after the delta review, self-checked: one sentence in `billing.md` now says that the race residual is that member's anonymised rows, not one row (findings 12681749, 43cdfb37). Wording only.
- DCM-BILL-44-T3 passes since the operator's decision in the Gate record replaced the skipped `tests/test_ai_guard_without_billing.py` with `tests/test_ai_policy_only_install.py`, which runs it without billing.
- Carried 71e5a4f3 (DCM-BILL-42): resolved by this WO; a deleted member's calls paid by the team now stay for the payer.
- Left open on purpose: the team is not locked while an account is deleted, so a payer and a member deleted at the same moment can leave that member's anonymised rows. This takes back part of an accepted round-1 fix, because the lock deadlocked with a settlement.
- Observation for the operator: `AICostRecord.reference` and the token debit keep the original reference of a call after the account is deleted (out of scope by Part A; carried).
