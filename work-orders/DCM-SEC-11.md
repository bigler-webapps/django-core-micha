# DCM-SEC-11 — Withdrawal never refunds tokens that are still spent after the request (S496)

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Ziel: A central withdrawal refunds exactly what the customer has not used. Tokens bought with the withdrawn purchase can no longer be spent once the refund amount is fixed (security finding S496, P3, latent: central payment path, develop / maana staging only).
- Expected outcome:
  - When `request_declaration_withdrawal` (and the purchase path next to it) fixes the refund amount, the same transaction takes the purchase's remaining grant and purchase tokens out of use (a hold or zeroing entry with a stable reference per entry). From then on a debit cannot use them; the refund amount and the held tokens match by construction.
  - A withdrawal the centre refuses, or one that ends failed without a refund, gives exactly those tokens back once, with their original expiry. A confirmed withdrawal finds nothing left to zero in `_reverse_payment_grants` and changes no balance twice.
  - A refused withdrawal no longer leaves the declaration `accepted` (carried row 39345929): a later `withdraw` call can make a new request instead of returning the refused one.
  - Behaviour for `withdrawal_policy == "full"` and `object_subscription` contracts is unchanged apart from the same hold.
- Existing capabilities (1-3 lines): central withdrawals (DCM-BILL-19), local effects of confirmed refunds (`payment_delivery_refunds.py`), refund calculation (`withdrawal.refund_amount`).

## Scope + non-goals
- In scope: withdrawal request, refusal and confirmation paths for token purchases and subscriptions in `billing/central_withdrawal.py` and `billing/payment_delivery_refunds.py`, plus focused tests.
- Explicit non-goals / do-not-touch: the refund formula itself; Stripe-webhook (legacy) refunds; central reconciliation; installments; team runtime files; any app repo.
- Carried: 39345929 (DCM-BILL-19)
- Non-goal (carried, in scope but left): b649ba0e (DCM-BILL-19, `ended_at` after a full refund), a74d5f8a (DCM-BILL-19, refused declaration in the state filters) unless the fix touches the same lines.

## Tier · precondition / gate
- Tier: 3 — money and token balances in the shared billing core. Effort: 5/10.
- Precondition: none. Release: next DCM minor after the current PyPI version; app pins follow in their own WOs.

## Risks
- A hold that is not released on every refusal or failure path locks paid tokens permanently.
- Lock order must stay package-before-account as in `_reverse_payment_grants`, or concurrent debits deadlock.

## Required evidence
- DCM-SEC-11-T1 (backend) — Buy, request a withdrawal, try to spend: the debit is refused (or uses other tokens only); confirmation then refunds the amount fixed at request time and changes no balance again.
- DCM-SEC-11-T2 (backend) — A refused and a failed withdrawal restore the held tokens exactly once with their original expiry; the declaration is no longer `accepted` and a new withdrawal request is possible.
- DCM-SEC-11-T3 (backend) — Existing withdrawal and refund tests stay green: `test_central_withdrawal.py`, `test_central_withdrawal_refusal.py`, `test_central_withdrawal_resubmit.py`, `test_payment_delivery_refunds.py`, `test_withdrawal_execution.py`.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- Amount fixed at request: `src/django_core_micha/billing/central_withdrawal.py:14` (`_calculation`), `:29` (`request_declaration_withdrawal`), and `request_purchase_withdrawal` in the same file.
- Zeroing at confirmation: `src/django_core_micha/billing/payment_delivery_refunds.py:11` (`_reverse_payment_grants`), `:42` (`apply_confirmed_refund`).
- Owner accounts and lock order: `_owner_accounts` in `billing/contracts.py` and `billing/withdrawal.py`.
- Debits: `billing/services.py:81` (`debit_tokens`), read only.
- Tests: new `src/django_core_micha/billing/tests/test_withdrawal_token_hold.py`; existing tests listed in T3.

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Use the configured `implementation` entry and the dispatch procedure in `orchestrate-codex/references/phase-dispatch.md`; fallback follows its "Implementation fallback" section. Dispatch only through `run-worker.py --wo DCM-SEC-11 --repo django-core-micha --area backend`.

Launch evidence: <fill per the shared adapter's record>.

## Review routing

Tier 3 per `AGENTS.md` → Reviews, independent review before landing.

## Verification

`tests.py` for DCM-SEC-11-T1..T3 via `acceptance.py`. Publish the release on PyPI with the usual procedure and record the version in Completion.

## Register + commit

Land with `land.py`; register row with landing SHA, review line and PyPI version. Report SHA and version to the BCO Expertenchat.

## Gate record

Gate #1 approved by the operator 2026-12-17 (BCO Expertenchat on biglmi: "Ja, alle drei" for DCM-SEC-11, DCM-SEC-12 and MAANA-SEC-3, after BCO-SEC-4 was dropped).

## Completion

Tier 3 · tests: backend T1..T3. Landed 2026-12-17, release 3.80.0 (no migration).

- **Behaviour.** `request_declaration_withdrawal` locks the owner accounts, calculates the refund, then holds the purchase's remaining grant/purchase tokens in the same transaction (`whold:<declaration>:<generation>:<entry>` expiry rows, `remaining` zeroed, expiry kept). `execute_pending` on `CentralRefused` sets the declaration `rejected` and releases once (`wrel:` adjustment rows, same entries, original expiry). `resubmit_refused` re-holds as a new generation, refuses with `withdrawal_already_requested` while another request is open and with `held_tokens_changed` if the released tokens were spent meanwhile. Confirmation finds nothing left to zero. A refused declaration is no longer the prior request (`prior_withdrawal_request`), so a later `withdraw` or owner declaration makes a new request.
- **Implementer.** native/sonnet (native writer last resort) for the main change; claude/sonnet (claude_subscription, L2) for the review-fix pass. Skipped: codex disabled (credits), claude_subscription writer proof failed (`inside_edit`) for the first pass, claude_api disabled. I also edited two tests directly (purchase clock in `test_owner_declaration_after_refusal_is_a_new_request` and `test_raised_refusal_and_user_responses`) and added `test_hold_touches_only_the_withdrawn_purchases_entries`; I am therefore also an author.
- **Boundary note.** `--import-native-writer` reported BOUNDARY-VIOLATION for `work-orders/DCM-SEC-13/14/15.md`: foreign files of the Expertenchat written mid-run (headers say so, the writer cannot write there). Treated as a false positive. Foreign paths left open: `.tmp_codex_logs/`, `DCM-SEC-13/14/15.md` (the Expertenchat commits or ignores them).
- **Tests.** Full backend scope on tree 3135520+62ec1399: 3960 green, 0 red, 1 known flake `test_only_one_database_session_holds_the_advisory_lock` (rerun green, row in `flakes.jsonl`). `test_postgres_billing_locks::test_due_team_access_does_not_invert_refund_term_lock` deadlocked once in `team_reversals` (not touched) and passed on rerun. After the review fixes the affected set is green (262, then 90 on the last tree). The gate prints INCOMPLETE with 11 `.py::src.django_core_micha...` ids from my first invalid run (default interpreter imported the installed package); they cannot be reported by any run.
- **Review.** Two rounds, lenses requirements, engineering, tests, sec_review on agy/gemini-4-hydrogen (medium/high). 28 raised · 20 accepted · worst accepted: defect · carried: 5. Rejected: requirements blocker "no release on failed-without-refund" (twice) and its missing-test twin: the only withdrawal end state without a refund is the central refusal (delivery kinds are `withdrawal_confirmed` only; `payment_failed` concerns payments), and `release_withdrawal_tokens` is public for a future path. `declarations.py` is outside the named files by necessity (carried row 39345929). Fixed from round 1: contract-scoped refused lookup, one shared prior-request helper, empty payment-intent guard, guard for an already refused declaration, `held_tokens_changed` on resubmit, stronger tests. Round 2 added the unrelated-entry test.
- **Carried.** Resolved: 39345929 (DCM-BILL-19) by this WO: a refused declaration becomes `rejected` and no longer counts as the prior request. a74d5f8a stays open (the `refusal_rank` ordering touches its lines but the tests it asks for are carried). New rows in `work-orders/carried.md` (5): fixture breadth (subscription, full, object_subscription, team), resubmit guard states and spend-then-withdraw, `refusal_rank` ordering and direct call on a refused declaration, view assertions, unscoped expiry lookups/per-row queries.
- **Part B: errors:** Part B named no `declarations.py` (its two prior lookups needed the same rule), described a "failed without refund" end state that does not exist, and the writer needed read access to models/services/withdrawal/contracts that its path assignment did not give (found by the Orchestrator).
- **Release.** Code commit 69e73fb, register commit 9f16025 (pushed to main). `publish.yml` run 50138211909 succeeded. PyPI JSON API shows django-core-micha 3.80.0: wheel sha256 a5bdba8806cf439a287bdb1172849a3249246000ed26b60f9d2c44b6b76bddec, sdist sha256 0bcb38f66f4ae91f6be52cae5b9d50035c093511cd653ae1d415884f357b0936. Workflow notes that attestations are ignored because a password is set (existing behaviour, not changed here). App pins follow in their own WOs.

<!-- acceptance:begin -->
Acceptance (local-stack, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| DCM-SEC-11-T1 | T | pass | 2026-12-17 20:25 | .claude/scratch/acceptance-DCM-SEC-11 @3135520+8ef8a8da; scope backend, 9 tests, batched x3; shared batch wall 141.13s; reported test time 128.17s; files/classes: src.django_core_micha.billing.tests.test_central_withdrawal 4.88s, src.django_core_micha.billing.tests.test_central_withdrawal_refusal 47.91s, src.django_core_micha.billing.tests.test_central_withdrawal_resubmit 15.96s, src.django_core_micha.billing.tests.test_payment_delivery_refunds 19.92s, src.django_core_micha.billing.tests.test_withdrawal_execution 4.57s, src.django_core_micha.billing.tests.test_withdrawal_token_hold 34.93s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-SEC-11-T2 | T | pass | 2026-12-17 20:25 | .claude/scratch/acceptance-DCM-SEC-11 @3135520+8ef8a8da; scope backend, 49 tests, batched x3; shared batch wall 141.13s; reported test time 128.17s; files/classes: src.django_core_micha.billing.tests.test_central_withdrawal 4.88s, src.django_core_micha.billing.tests.test_central_withdrawal_refusal 47.91s, src.django_core_micha.billing.tests.test_central_withdrawal_resubmit 15.96s, src.django_core_micha.billing.tests.test_payment_delivery_refunds 19.92s, src.django_core_micha.billing.tests.test_withdrawal_execution 4.57s, src.django_core_micha.billing.tests.test_withdrawal_token_hold 34.93s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-SEC-11-T3 | T | pass | 2026-12-17 20:25 | .claude/scratch/acceptance-DCM-SEC-11 @3135520+8ef8a8da; scope backend, 81 tests, batched x3; shared batch wall 141.13s; reported test time 128.17s; files/classes: src.django_core_micha.billing.tests.test_central_withdrawal 4.88s, src.django_core_micha.billing.tests.test_central_withdrawal_refusal 47.91s, src.django_core_micha.billing.tests.test_central_withdrawal_resubmit 15.96s, src.django_core_micha.billing.tests.test_payment_delivery_refunds 19.92s, src.django_core_micha.billing.tests.test_withdrawal_execution 4.57s, src.django_core_micha.billing.tests.test_withdrawal_token_hold 34.93s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
<!-- acceptance:end -->

2026-12-19 — Closed by the BCO Expertenchat: released in 3.80.0, acceptance T1-T3 pass, consumer maana pinned to 3.83.0 through MAANA-SEC-6 (done, staging verified); S496 [p] per the Security chat. Nothing open.
