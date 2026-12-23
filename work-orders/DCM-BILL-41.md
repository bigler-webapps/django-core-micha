# DCM-BILL-41 — Each app declares whether its AI costs something

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Goal: whether people pay for AI is a decision of the app, not a side effect of the catalogue in BCO.
- Today: an app sells as soon as the served catalogue has an entry, and is free as soon as it is empty. The rest does not follow: with an empty catalogue a person of the group "user" in Maana pays nothing for AI, but has no feature, cannot write and cannot buy.
- Expected outcome:
  - **One declaration** in the settings of the app, `DCM_AI_PAID`, true or false, without a value false. It is the same in staging and production and is not an environment variable.
  - **Paid app**: a person of the group "user" pays every AI call with tokens and has the features of the subscription, team or trial. An empty catalogue changes nothing about that: a call without tokens is refused, never free.
  - **Free app**: everybody has all declared features and full access, AI runs up to the monthly limit of the group. The app offers nothing for sale and refuses a purchase and a trial, also when BCO holds a catalogue for it.
  - **Privileged people and operators** stay free in both cases, as today.
  - **A change from paid to free** loses nothing: a running subscription is still shown and can be cancelled, and its state is still read from BCO. A scheduled cancellation cannot be taken back there (`resume` is refused). Tokens stay on the account and are not used.
  - **Wrong setup is refused at the start**: a paid app without the billing app, or a value that is neither true nor false.
  - **Landing** without a new version. The changelog entry under "Unreleased" says in its first line that an app that sells has to declare it. The shared version follows with DCM-BILL-42; there Maana declares itself paid in the same commit that raises its pin.
- Existing capabilities: the guard's one question whether the app sells, `usage_state` with `pays_with_tokens` (read by Maana and the shared page), the free groups in `access_state` and `resolve_effective_billing`.

## Scope + non-goals
- In scope: the outcomes above in `django-core-micha`, their tests and documentation, the changelog entry.
- Explicit non-goals / do-not-touch: the version in `pyproject.toml`; `maana`; BCO (the catalogue, limits and models stay there); the shared interface; which functions an app gates; the pins of the other apps (they stay free without a change); any promotion.
- The open rows of `ai_guard.py` from DCM-BILL-27, 29, 37 and 40 stay open.
- Carried: a08cf83b (DCM-BILL-41)

## Tier · precondition / gate
- Tier: 3 (billing).
- Effort: 4/10.
- Precondition: DCM-PRIV-16 has landed (one writer at a time in this repo).

## Risks
- **An app that sells and forgets the declaration becomes free**, up to the monthly limit per person. Only Maana sells today; its declaration comes with the pin in DCM-BILL-42 and is checked on staging there.
- **Free must not mean unguarded**: limits, released models and masking stay in force.

## Required evidence
- DCM-BILL-41-T1: all four combinations of paid or free with an empty or a filled catalogue, for the groups user, privileged and operator: who pays, which features, which access, what is on offer, whether purchase and trial are refused.
- DCM-BILL-41-T2: a running subscription in an app that became free is shown, synchronised and can be cancelled; its tokens stay; a scheduled cancellation cannot be taken back.
- DCM-BILL-41-T3: the checks at the start refuse a paid app without the billing app and an invalid value; the existing tests of guard and billing stay green.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- Where the catalogue decides today: `src/django_core_micha/ai_policy/app_config.py:143`, `:252` (`sells`); used in `ai_policy/ai_guard.py:112`, `:324`, `:333` and `ai_policy/checks.py:63`
- Free groups, features and access: `src/django_core_micha/billing/services.py:56`, `:75` (`access_state`); `src/django_core_micha/billing/effective.py` (`resolve_effective_billing`, `require_purchase_permission`)
- What is on offer: `src/django_core_micha/billing/purchase_catalogue.py:20` (`entries`), `billing/views.py:45`, `billing/trial.py:58`
- Reading of purchases: `src/django_core_micha/billing/purchase_sync.py`
- Tests: `tests/test_ai_guard.py`, `tests/test_ai_policy_only_install.py`, `src/django_core_micha/billing/tests/`; new test `src/django_core_micha/billing/tests/test_paid_declaration.py`
- Reader of the state in Maana (read only): `backend/maana_billing/views.py:35`, `backend/qda/coding_metering.py:74`
- Documentation: `docs/`, `CHANGELOG.md`

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Use the configured `implementation` entry and the dispatch procedure in `orchestrate-codex/references/phase-dispatch.md`; fallback follows its "Implementation fallback" section. Dispatch only through `run-worker.py --wo DCM-BILL-41 --repo django-core-micha`.

Launch evidence: <fill per the shared adapter>.

## Review routing

Tier 3: general lenses and `sec_review`, concurrently. No frontend in the diff.

## Verification

`tests.py --wo DCM-BILL-41 --select` once after the last fix; the shared core allows `--full shared-core`. Acceptance through `acceptance.py`.

## Register + commit

- Register through `wo.py`, status `in-review` until the shared release. `pyproject.toml` keeps its version: `publish.yml` uploads only a version higher than the one on PyPI. Push code, tests and changelog, only own files (`work-orders/flakes.jsonl` is foreign), and confirm in the run of `publish.yml` that the upload was skipped.
- No step in `maana`; it follows with DCM-BILL-42.

## Gate record

Gate #1 approved by the operator 2026-12-23 (chat of the BCO Expertenchat: "DCM-BILL-24 kannst du Core Expert übergeben"; the number is a slip, DCM-BILL-24 is done and DCM-BILL-41 was the order presented in the two messages before; up to Maana on staging).

Confirmed by the operator 2026-12-23 in the chat "Core Expert": "ja, DCM-BILL-41 war gemeint".

2026-12-23 · Operator · decision "releases erst nach Ende der Reihe" (chat "Core Expert"): code, tests and changelog land on `main` without a new version; one shared version, the pin in `maana` and the staging checks of DCM-CHAT-49, DCM-PRIV-16, DCM-BILL-41 and DCM-BILL-42 follow with DCM-BILL-42. Parts A to C were adapted to this by the coordinating chat before the start.

2026-12-23 · Operator · decision: `resume` of a scheduled cancellation is refused in a free app (chat of the Orchestrator session, answer "Sperren" to "Soll `resume` einer Kündigung in einer Gratis-App gesperrt werden?"). Adds that sentence to Part A and to DCM-BILL-41-T2 and adopts the carried row a08cf83b.

## Completion


<!-- acceptance:begin -->
Acceptance (tests, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| DCM-BILL-41-T1 | T | pass | 2026-12-23 12:03 | .claude/scratch/acceptance-DCM-BILL-41 @69d5ed7+5cdd2177; scope backend, 24 tests, batched x3; shared batch wall 18.62s; reported test time 16.27s; files/classes: src.django_core_micha.billing.tests.test_free_groups_access 0.43s, src.django_core_micha.billing.tests.test_operator_endpoints 0.76s, src.django_core_micha.billing.tests.test_paid_declaration 8.22s, src.django_core_micha.billing.tests.test_purchase_api 0.65s, src.django_core_micha.billing.tests.test_trial_activation 0.21s, tests.test_ai_guard 2.10s, tests.test_ai_guard_abandoned_holds 1.12s, tests.test_ai_policy_only_install 2.61s, tests.test_ai_policy_removed_settings_check 0.16s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-BILL-41-T2 | T | pass | 2026-12-23 12:03 | .claude/scratch/acceptance-DCM-BILL-41 @69d5ed7+5cdd2177; scope backend, 1 tests, batched x3; shared batch wall 18.62s; reported test time 16.27s; files/classes: src.django_core_micha.billing.tests.test_free_groups_access 0.43s, src.django_core_micha.billing.tests.test_operator_endpoints 0.76s, src.django_core_micha.billing.tests.test_paid_declaration 8.22s, src.django_core_micha.billing.tests.test_purchase_api 0.65s, src.django_core_micha.billing.tests.test_trial_activation 0.21s, tests.test_ai_guard 2.10s, tests.test_ai_guard_abandoned_holds 1.12s, tests.test_ai_policy_only_install 2.61s, tests.test_ai_policy_removed_settings_check 0.16s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-BILL-41-T3 | T | pass | 2026-12-23 12:03 | .claude/scratch/acceptance-DCM-BILL-41 @69d5ed7+5cdd2177; scope backend, 218 tests, batched x3; shared batch wall 18.62s; reported test time 16.27s; files/classes: src.django_core_micha.billing.tests.test_free_groups_access 0.43s, src.django_core_micha.billing.tests.test_operator_endpoints 0.76s, src.django_core_micha.billing.tests.test_paid_declaration 8.22s, src.django_core_micha.billing.tests.test_purchase_api 0.65s, src.django_core_micha.billing.tests.test_trial_activation 0.21s, tests.test_ai_guard 2.10s, tests.test_ai_guard_abandoned_holds 1.12s, tests.test_ai_policy_only_install 2.61s, tests.test_ai_policy_removed_settings_check 0.16s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
<!-- acceptance:end -->

<!-- closeout:begin -->
Close-out (generated by closeout_render.py from records; edit only outside these markers)

- Tier: 3
- Tests: gate backend: GREEN listed 3901 green 3893 red 0 flaky-known 0 (source: .claude/scratch/test-gate/django-core-micha/DCM-BILL-41/backend.json)
- Acceptance: 3 pass, 0 fail, 0 unclear (source: django-core-micha/work-orders/DCM-BILL-41.md, acceptance block)
- Review: claude/haiku, claude/sonnet, agy/gemini-helium-medium, agy/gemini-helium-high · lenses: requirements, engineering, tests, sec_review · 46 raised · 10 accepted · worst accepted: defect (source: .claude/scratch/review-quality/ledger.jsonl, .claude/scratch/review-DCM-BILL-41-r1/collected.json, .claude/scratch/review-DCM-BILL-41-r2/collected.json, .claude/scratch/review-DCM-BILL-41-r3/collected.json)
- Findings not accepted: 83ac45a4 blocker incorrect; c21c5e6b defect by_design; 8da485b2 defect already_handled; a312b055 defect incorrect; 06e203e9 defect incorrect; 82c38049 defect already_handled; e5084a25 defect by_design; 8d976d6f nit by_design; e0cfb0a7 nit by_design; 893d375b nit out_of_scope; 3ac2f6d4 defect incorrect; ab639af7 nit already_handled; 9c042721 nit out_of_scope; 67ad52eb nit duplicate; 2d0b369a nit duplicate; 00f367f5 nit other; c364fea1 defect other; 5f296466 nit incorrect; dd9c042c defect incorrect; 747669cb defect by_design; 6eab0f45 defect by_design; 08c227bc blocker incorrect; 5797e510 defect incorrect; d8e30744 defect already_handled; 0df95ce0 defect by_design; 0d3066a1 defect by_design; a9418ce4 nit incorrect; 3332ca97 defect by_design; 1773ecbb nit already_handled; 649ada2e nit by_design; d7d8c7f5 nit duplicate; 8934a08a nit duplicate; dbc373f7 nit duplicate; 57e85e92 defect duplicate; b91f6872 defect already_handled; c3d11659 defect already_handled [Judgement: add per-finding reason text]
- Carried: opened feb1e9a4, f16cb498; resolved a08cf83b (source: django-core-micha/work-orders/carried.md)
- Runtime/model: claude/haiku, claude/sonnet, agy/gemini-helium-medium, agy/gemini-helium-high
- Part B: accurate
- Lessons learned: a new default that turns off selling makes many existing tests declare themselves paid; the writable paths of the first dispatch have to include every test folder of the core, `assistant/tests` was missing
<!-- closeout:end -->

Orchestrator notes (2026-12-23):

- Implementation claude_api/sonnet L3 effort high; fix pass claude_api/sonnet L2 effort medium; both stepped down because codex was on quota hold and claude_subscription disabled. The writers ran no tests (no shell); hook canary unverified.
- Own edits of the Orchestrator, all before the closing round: a `settings` declaration in `assistant/tests/test_turn_guard_bracketing.py`, one spacing fix in `ai_guard.py`, the overview of a free app counts active accounts only, one operator test.
- The `tests` lens of round 2 answered in a form the ledger could not read, so its 6 findings are not in the counts above: pool test without paid contrast and free app without configuration (carried); declaration derived from the expected code in the turn guard test, a redundant `store_config` line, `central.calls` (exists), a duplicated case (all nit, not changed).
- Existing tests: only their setup changed (they declare `DCM_AI_PAID`); the two E002 tests moved to `billing/tests/test_paid_declaration.py` and now pin the declaration instead of the catalogue.
- Full suite once with `--full shared-core` (3897 passed, 8 skipped), then the affected files after the later edits.
- Acceptance selection: the Orchestrator overwrote `DCM-BILL-41.acceptance.json` before the run (T2 one test node instead of the file, T3 six files more). The changed file is not committed; the committed one is the authored version. Its selections all passed: T2's file ran in full as T1, T3's three files are part of the T3 that ran.
- Release: `publish.yml` run 51311985909 on `e6718fb` succeeded and skipped the upload (published 5.3.1, current 5.3.1).
- Carried a08cf83b resolved: after the operator's decision `resume` of a free app answers 403 `purchase_not_allowed`, before the purchase is looked up.
- Round 3 (approved Envelope change), over the four files of the amendment: requirements, engineering and sec_review on Google Gemini, tests on claude/haiku; 3 findings in the ledger, 1 accepted (nit, fixed). Rejected: the changelog notice about `DCM_AI_PAID` is released with 5.4.0, not missing; `resume` in a paid app is already pinned by `test_purchase_actions.py` and `test_purchase_api.py`. The third item of the `tests` lens (test name) was not captured; the name promises cancelling only, nothing changed.
- Amendment: implemented by claude_api/sonnet L2 effort medium (STEP-DOWN as above); docs and changelog by the Orchestrator. After round 3, self-checked: one doc clause and one assertion for the accepted nit, then `test_paid_declaration.py` green (24) and the gate green.
- Release: DCM-BILL-42 raised the version to 5.4.0; `publish.yml` runs 51315339070 (`758d2d0`) and 51316907636 (`40e01d6`) failed at test collection. Operator 2026-12-23, answer "Reparieren" to "Soll ich den roten Test reparieren und damit 5.4.0 auf PyPI veröffentlichen?". The changelog line of the refused `resume` moved from "Unreleased" into 5.4.0.
- pre-existing red: fixed in the landing of this line: `assistant/tests/test_driver_logging.py` (from DCM-CHAT-49) imported `httpx`, which openai 3 in CI no longer installs; it now picks the HTTP module by the openai major. Fixed by claude_api/sonnet L2 (fix_defect, hook canary unverified), no review round of its own.
- Checked in a throwaway environment with the versions of CI (openai 3.76.1, anthropic 2.25.0, Django 6.1.4, Python 3.14 instead of 3.15): full suite 3920 passed, 7 skipped, 0 failed; the repaired file also with openai 2 (10 passed).
- 5.4.0 is on PyPI: `publish.yml` run 51320353498 on `3ae6625` passed (3914 passed, 6 skipped) and uploaded wheel and sdist.
- For DCM-BILL-42: Maana declares `DCM_AI_PAID = True` with the pin; the removed `app_config.sells()` and `AppConfig.sells()` count as a removed export when the version is chosen.
- Staging read in Maana, 2026-12-23 with 5.4.0: `DCM_AI_PAID` is True and `ai_paid()` answers True; the paying account is in the group `user` and pays with tokens; no message of the `dcm_ai_policy` checks. Now on 5.4.1: `/api/healthz` 200 with `a2bfb12`, database, cache, migrations and config ok.
