# DCM-BILL-30 — Remove the legacy payment path and the dropped product kinds before the joint major

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Ziel: the core's billing keeps only what the simplified model uses: the configuration state, `ai_guard`, purchase state, three paid product kinds plus trial, and the team with one payer.
- Expected outcome:
  - Everything listed below is removed from dcm `main`, with its tables (forward-only migration).
  - No import, URL, setting, management command or system check of the removed parts remains.
  - Settings that only configured removed parts are added to the central removed-settings check that DCM-BILL-27 creates in `ai_policy` and yield its error naming each one still set, so every app removes them when it moves to the major. This covers `DCM_BILLING_FILE`, `STRIPE_SECRET_KEY` and any setting read only by the removed modules.
  - This lands on `main` without a version bump. The joint major is released once at the end; the operator approves the version.
- Existing capabilities: the paths that stay are DCM-BILL-27 (configuration state, groups, `ai_guard`), DCM-BILL-28 (purchase state, trial, cancel and resume) and DCM-BILL-29 (team).

## Scope + non-goals
- In scope, removed entirely:
  - **Legacy direct Stripe path:** `stripe_service.py`, the Stripe webhook view and URL, `billing_reconcile`, `billing_sync_plans`, loading `billing.yaml`, the `STRIPE_SECRET_KEY` system check, and the subscription schedules for the yearly-to-monthly continuation.
  - **Annual plans and installments:** `installments.py`, `installment_schedule.py` and the cadence handling for them.
  - **Team packages and the old team flow:** `TeamPackage`, its fulfilment, the binding request/confirm flow, the binding revision and per-member ceilings.
  - **Object subscriptions:** checkout, withdrawal, lifecycle and portal, and their model (the subject of DCM-BILL-15).
  - **Operator free access:** the function and `billing_grant_free_access`. The `privileged` and `operator` groups replace it.
  - **Declarations, withdrawal, reminders and termination:** public declarations with confirmation tokens, their processing commands, the withdrawal calculation, annual term reminders and their model, and extraordinary termination.
  - **Anything else** reachable only from the parts above.
- Decided: a module that the remaining path still uses stays, reduced to what that path calls. Example: parts of `contracts.py`, if purchase state still records contracts.
- Explicit non-goals / do-not-touch:
  - the remaining path's behaviour (DCM-BILL-27, -28, -29);
  - `assistant/` and `mcp/` (the assistant expert chat's WO);
  - the app repos (each app adapts when it moves to the major);
  - bring-your-own-key (DCM-BILL-2);
  - the version bump itself.
- Carried: e944534b (DCM-BILL-19), 43ff4085 (DCM-BILL-19), a64a4c3d (DCM-BILL-28), b39d60c6 (DCM-BILL-28), 49435b6b (DCM-BILL-28), 20120262 (DCM-BILL-28), 571754f5 (DCM-BILL-28), a3a1eb91 (DCM-BILL-28), ca28fdcc (DCM-BILL-28), 7207c9d3 (DCM-BILL-28), 511082e3 (DCM-BILL-29), 67f8b108 (DCM-BILL-29), 60f366f6 (DCM-BILL-29)

## Tier · precondition / gate
- Tier: 3 (breaking removal of public billing behaviour, schema drops).
- Effort: 6/10.
- Rollback stance: forward-only (recover with compatible code); decided by the operator 2026-12-21.
- Precondition: DCM-BILL-29 has landed on `main`.
- Removal approved with Gate #1: the deletions listed above, including their tables. There are no customers and no ledger to keep.

## Risks
- **A part still in use is removed.** Removing something the remaining path still uses breaks purchases or AI billing. The remaining suites of DCM-BILL-27/28/29 staying green is the guard.
- **Leftover app settings.** Apps carrying the old settings fail the system check on the major until they remove them. That is intended.

## Required evidence
- The existing suites of the remaining path (configuration state, guard, purchase state, trial, team) stay green.
- The tests of removed parts are removed with them.
- An import check shows no reference to removed modules.
- The migrations apply on an empty database and on one migrated from the current `main`.
- Each removed setting still set yields its system-check error.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- Lines refer to `main` at 56cdee2 (after DCM-BILL-29).
- Legacy Stripe: `src/django_core_micha/billing/stripe_service.py`, `src/django_core_micha/billing/views.py:46` (`_plans`), `:182` (`plan_key` branch), `:230`, `:378`, `src/django_core_micha/billing/management/commands/billing_reconcile.py`, `billing_sync_plans.py`, `billing_check.py`, `src/django_core_micha/billing/config.py:10`, `:37`, `src/django_core_micha/billing/apps.py:3`, `src/django_core_micha/billing/effective.py:49`, `src/django_core_micha/billing/services.py:20`
- Contracts, schedules and termination: `src/django_core_micha/billing/contracts.py:167`, `:211`, `:488`, `:594`, `src/django_core_micha/billing/models.py:318`-`:452`
- Annual and installments: `src/django_core_micha/billing/installments.py`, `src/django_core_micha/billing/installment_schedule.py`, `src/django_core_micha/billing/management/commands/billing_issue_installments.py`, `src/django_core_micha/billing/models.py:527`
- Published catalogue of the old central path: `src/django_core_micha/billing/published_catalogue.py`, `published_fulfilment.py`, `published_prices.py`, `offer_catalogue.py`, `src/django_core_micha/billing/management/commands/billing_check_catalogue.py`, `src/django_core_micha/billing/models.py:110`, `:121`, `docs/design/billing.md`
- Team package and old flow: `src/django_core_micha/billing/models.py:21`, `:27`, `:40`, `:540`-`:587`, `src/django_core_micha/billing/fulfilment_core.py`, `src/django_core_micha/billing/team_billing.py`, `src/django_core_micha/billing/team_contracts.py`, `src/django_core_micha/billing/team_grants.py`, `src/django_core_micha/billing/team_terms.py`, `src/django_core_micha/billing/team_reversals.py`, the `TeamContext` route in `src/django_core_micha/ai_policy/ai_guard.py`, `src/django_core_micha/billing/metering.py:70`
- Still used by the new team: `src/django_core_micha/billing/seat_invitations.py` (`payer_name`, `_notify`, `INVITED`), called from `src/django_core_micha/billing/team_service.py` and `team_views.py`
- Object subscriptions: `src/django_core_micha/billing/object_checkout.py`, `object_withdrawal.py`, `object_lifecycle.py`, `object_portal.py`, `object_access.py`, `src/django_core_micha/billing/models.py:455`-`:526`
- Free access: `src/django_core_micha/billing/operator.py:180`, `:191`, `src/django_core_micha/billing/models.py:57`, `src/django_core_micha/billing/management/commands/billing_grant_free_access.py`, `billing_revoke_free_access.py`; the kept operator overview and accounts: `src/django_core_micha/billing/operator.py:58`, `:136`
- Declarations, withdrawal, reminders: `src/django_core_micha/billing/declarations.py`, `src/django_core_micha/billing/withdrawal.py`, `src/django_core_micha/billing/annual_term_reminders.py`, `src/django_core_micha/billing/views.py:325`-`:377`, `src/django_core_micha/billing/operator.py:106`, `src/django_core_micha/billing/management/commands/billing_process_declarations.py`, `billing_resolve_declaration.py`
- Routes: `src/django_core_micha/billing/urls.py:5`, `:10`-`:12`; removed-settings check: `src/django_core_micha/ai_policy/checks.py:9`; settings read only by removed parts include `DCM_BILLING_TEAM_CONTEXT`, `DCM_BILLING_PORTAL_RETURN_URL`
- Environment: PostgreSQL in CI; migrations drop tables (no data to keep).

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Use the configured `implementation` entry and the dispatch procedure in `orchestrate-codex/references/phase-dispatch.md`; fallback follows its "Implementation fallback" section. Dispatch only through `run-worker.py --wo DCM-BILL-30 --repo django-core-micha`. Check the precondition (DCM-BILL-29 on `main`) first.

Launch evidence: <fill per the shared adapter>.

## Review routing

Tier 3: general lenses and `sec_review`, concurrently. Mass deletion: review payloads must stay below the lens limits (Codex 1,048,576 characters, Gemini silently truncates after about 190K). Build the review patch from live hunks in parts of at most about 150K. Whole-file deletions are reviewed by path list only if the operator approved that under `## Gate record`; otherwise they go into the size-split parts.

## Verification

`tests.py --wo DCM-BILL-30 --select` once after the last fix; acceptance through `acceptance.py`.

## Register + commit

Register through `wo.py`. No version bump, unless this is the last WO of the joint major on dcm `main`: then bump the major to the version the operator approved, as recorded under `## Gate record`.

## Gate record

Gate #1 approved by the operator 2026-12-21 (BCO Expertenchat, answer "Gate #1 freigeben" for the whole billing package; removals, schema drops, the masking id check and the write gate as named in the Envelope)

- Operator decision 2026-12-21 (billing expert chat, question round on the review route): whole-file deletions are reviewed by path list; changed code goes through size-split parts of at most about 150K characters.

Release gate: dcm major 4.0.0 approved by the operator 2026-12-22 (BCO Expertenchat, answer "Ja, dcm 4.0.0 und ucm 5.0.0 freigeben"). The bump is pushed only after this WO and UCM-BILL-15 have both landed; the BCO Expertenchat gives the signal.

- BCO Expertenchat 2026-12-22, no scope change: Carried line extended by the rows of DCM-BILL-28 and DCM-BILL-29 that the approved removals settle; Part B brought to `main` at 56cdee2.

## Completion
