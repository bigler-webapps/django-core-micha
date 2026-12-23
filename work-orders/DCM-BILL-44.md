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
- DCM-BILL-44-T3 the migration runs on a table with rows, and `tests/test_ai_guard.py`, `tests/test_ai_guard_abandoned_holds.py`, `tests/test_ai_guard_without_billing.py` and `src/django_core_micha/billing/tests/test_team_pool_guard.py` stay green.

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

## Completion
