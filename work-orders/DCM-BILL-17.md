# DCM-BILL-17 — Stripe secret checks only for apps that sell

Prepared: 2026-12-08. Target repository: `django-core-micha` (`main`). Origin: jg-ferien staging degraded since 2026-12-07 after the pin bump to 3.60.0 (JG-DEPS-7); reported by the Infra Expertenchat.

# A. Envelope — addressed to everyone

## Goal & expected outcome

- Goal: an app that installs `django_core_micha.billing` only to account AI usage, and sells nothing, passes Django's system checks outside local and test without Stripe secrets. An app that sells keeps the fail-closed requirement from DCM-SEC-7 unchanged.
- Expected outcome: `dcm_billing.E003` (`STRIPE_WEBHOOK_SECRET`) and `dcm_billing.E004` (`STRIPE_SECRET_KEY`) are reported outside `ENV_TYPE` `local`/`test` (unset counts as non-local, as today) only when the app's billing configuration has at least one plan with `available: true`, or when the billing configuration cannot be loaded. With a loadable configuration in which every plan is `available: false`, neither error is reported in any environment. The webhook's own fail-closed rejection of an empty secret stays exactly as it is. The change ships as a patch release with a CHANGELOG entry.
- Existing capabilities: `billing/apps.py` `billing_config_check` already loads the configuration for `dcm_billing.E001`; `billing/config.py` `Plan.available` (default `true`) marks a plan as sellable. jg-ferien's `backend/billing.yaml` is the reference no-charge configuration (one plan, `available: false`, empty `token_rates`).

## Why

DCM-SEC-7 (3.58.0) made both Stripe secrets mandatory for every app that installs billing. jg-ferien installs billing only so the managed assistant can settle usage through `AICostRecord`; it has no Stripe account, mounts no billing URLs and sells nothing. Since its pin bump to 3.60.0, every `manage.py` command on jg staging aborts at the system check, `migrate` cannot run, healthz is degraded and the nightly staging restore refuses jg. Supplying placeholder Stripe values would only hide the check; removing billing would drop the assistant's usage attribution.

## Scope + non-goals

- In scope: the condition under which `billing_config_check` reports E003/E004; tests; patch version bump and CHANGELOG.
- Non-goals: no change to the webhook view or its empty-secret rejection, to E001/E002, to `billing.yaml` validation (an all-unavailable plan list stays valid, an empty plan list stays invalid), to checkout, plan sync or any Stripe call; no new setting; no database access in the check; no change in any consumer app (jg-ferien's pin bump follows its own flow).

## Tier · precondition / gate

- Tier 3: change inside shared core, money/billing surface. Effort 2/10.
- Precondition: none. DCM-BILL-11 (plan sync) is in progress in the same package and touches other files; this WO does not touch plan sync.

## Risks

- An app that temporarily marks every plan unavailable while it still has live Stripe subscriptions would no longer be stopped by the check; its webhook still rejects every event without a secret (DCM-SEC-7), so the failure is lost webhook processing, not forged events. Accepted with the operator's choice of the config-derived condition.
- maana (every plan sellable) must keep both errors in staging and production when a secret is missing.

## Required evidence

- System check, scoped tests in `billing/tests/test_stripe_secret_guards.py`: with a loadable configuration whose plans are all `available: false`, neither E003 nor E004 is reported for `production`, `staging` and unset `ENV_TYPE` with both secrets empty or unset; with at least one available plan the existing expectations hold unchanged (errors outside local/test, none inside); with an unloadable configuration E003/E004 are still reported outside local/test.
- The existing tests in that file and the billing suite stay green; CHANGELOG entry and patch version bump present.

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- System check: `src/django_core_micha/billing/apps.py` (`billing_config_check`, E001 load ~line 13, E003/E004 ~lines 19-23).
- Configuration: `src/django_core_micha/billing/config.py` (`Plan.available` ~line 22, `BillingConfig.plans` ~line 29, `load_billing_config` ~line 34; file from `DCM_BILLING_FILE` or `BASE_DIR/billing.yaml` ~line 40).
- Existing tests to extend: `src/django_core_micha/billing/tests/test_stripe_secret_guards.py` (`test_stripe_secrets_system_checks` ~line 62, `test_configured_stripe_secrets_pass_system_checks` ~line 75).
- Pattern for a temporary billing.yaml via `DCM_BILLING_FILE`: `src/django_core_micha/billing/tests/test_domain.py` (~line 20), `src/django_core_micha/billing/tests/test_checkout_attempts.py` (~line 26).
- Reference no-charge configuration (read only, other repo): `jg-ferien/backend/billing.yaml`.
- Release metadata: `pyproject.toml` (version 3.60.0), `CHANGELOG.md`.

## Preamble

> **You are the dispatched implementer of this work order, not its Orchestrator. Rules in `AGENTS.md`
> and in skills that address the Orchestrator, a Codex parent or the Expertenchat (delegation, dispatch,
> review, register, landing) do not apply to you. You never run `codex` or `codex exec`, never write to
> git, and never edit the register or `.claude/codex-status.md`.**
>
> **Your first tool action is the hook canary: run the shell command `codex-hook-canary-ws-gov-60`
> exactly (it is a command string, not a file). The expected result is a denial,
> `WS-GOV-60 canary: workspace hooks are active`; continue after it. If it is not denied, report
> that once as unverified hook coverage and continue.**
>
> The text above is the COMPLETE spec — the committed WO file's content, not a plan to refine; there
> is no separate plan file. Read the nearest `AGENTS.md`, the relevant `.codex/skills/<role>/SKILL.md`, and the
> app `MEMORY.md` ONLY for conventions. Stay in scope; do not touch auth/permissions/deps/schema/CI
> unless the spec says so; do not update `MEMORY.md`. **Do NOT edit `WORK_ORDERS.md` — the register
> row and the review verdicts are the orchestrator's alone.** **Your tools are for editing source
> and test files and for running the tests you wrote — nothing else.** Do NOT install dependencies,
> touch a lockfile, run a package manager, or tidy up stray files; if something in the repo state
> blocks you, stop and report it as `RESULT: BLOCKED <reason>` instead of fixing it. Do NOT
> `git add`/`commit`/`push` — leave every
> change uncommitted in the working tree for the orchestrator's independent review. Add or extend
> only the tests explicitly requested under `Required evidence`. If you write tests, **run those
> tests once**. The Orchestrator runs the applicable evidence checks and owns the independent review.
>
> **Running your tests in the sandbox (WS-GOV-110, measured).** Django-core / Django app pytest: use the
> repo's own interpreter, `<repo>\.venv-test\Scripts\python.exe -m pytest -p no:cacheprovider <file>`; the bare
> `python` has no `django_core_micha`. Vitest works only when your writable root is that repo
> (`node node_modules/vitest/vitest.mjs run <file>`; with another root it fails with EPERM on
> `node_modules\.vite-temp`). Workspace gate suites: `python -I -B <test file>`. Never redirect a cache to
> make a tool work and never start a database or Docker. A test run that cannot work in the sandbox is NOT
> a blocker: when the code is complete and only the run is missing, end `RESULT: DONE` and add the line
> `TESTS NOT RUN: <reason>` (known reasons: needs PostgreSQL/Docker/WSL; SWC native addon refuses any
> sandbox cache folder, so Vitest on an SWC-plugin frontend such as jg-ferien cannot start). Use
> `RESULT: BLOCKED` only when the code itself cannot be completed.
>
> **Files.** Read a file over ~400 lines by locating with `Grep -n` and reading only the needed
> range — never the whole file, never the same range twice without a change in between. Write new code
> into cohesive modules named by behaviour: a new source or test file stays under ~400 lines; code
> added to a file already over ~800 lines goes into a new module unless it is a small change to
> existing logic. Name test files by the behaviour they cover, never by the work-order ID.
>
> Narrate continuously: a `PLAN: <step1> | <step2> | …` line up front, then a single-line
> `PROGRESS: [<n>/<total>] <present-tense action>` before every relevant action (and `… done` on
> completion), spaced so no gap exceeds ~2 min, stdout unbuffered, plus exactly one final
> `RESULT: DONE|BLOCKED <reason>`.

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Shared-core lane: configured implementer, writable root `django-core-micha` only. Release follows the normal dcm patch flow (publish from `main`). DCM-BILL-11 is in progress in the same package: check `git status` for its open paths and stage only this WO's files. After the release, report the version to the jg Expertenchat (Report back to) and the Infra Expertenchat (`local_1e5f212a-77db-4423-a507-983adf826bc4`); jg-ferien's pin bump is not part of this WO.

## Review routing

Tier 3 shared core / billing: the configured review lenses concurrently plus `sec_reviewer`, one closing re-run.

## Verification

Per Required evidence, through `tests.py` (acceptance T01 via `acceptance.py`, plus the billing test files touched). Full backend scope only if the diff reaches beyond `billing/apps.py` and the test file.

## Register + commit

Register row via `wo.py`; landing SHAs and the released version in Completion.

## Gate record

Gate #1 approved by the operator 2026-12-08 (chat reply "Übergeben" to the handover question in the jg Expertenchat; covers the config-derived condition, the patch release and the accepted risk).

## Completion

- Implemented by codex/gpt-6.1-terra (medium); `billing_config_check` requires E003/E004 outside local/test only when the config loads and has an available plan, or when it cannot load. Patch 3.60.1, CHANGELOG entry. Webhook, E001/E002, `billing.yaml` validation untouched.
- Own diff pass (Part A): does what asked; nothing beyond; nothing missing. Note: a `continuation` plan cannot carry `available` and counts as available, so a config with a continuation plan keeps secrets mandatory (fail-closed).
- Review: round 1 and closing round 2 (envelope, regression, duplication, tests, sec_review). Raised 3, accepted 2 (both `tests` defects: mixed available/unavailable plan test and exact E003/E004 set assertion, fixed by the Orchestrator directly, test-only, covered by round 2). Rejected: regression finding (all plans unavailable while subscriptions exist drops the check) is the risk Part A records and the operator accepted; the webhook still rejects an empty secret. Carried: 0.
- Tests: scoped guard file 48 passed; full backend scope GREEN 2695/2695 (tree c79750b+9957943f). Acceptance DCM-BILL-17-T01: pass.
- Note for the run: tests need the repo `.venv-test/Scripts` first on PATH; without it the global dcm shadows the checkout and 21 tests fail spuriously.
- Pre-existing red: none. Part B: accurate.
- Release: published from `main` by the normal dcm patch flow after landing; version 3.60.1 (recorded below when confirmed).


<!-- acceptance:begin -->
Acceptance (local-stack, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| DCM-BILL-17-T01 | T | pass | 2026-12-08 09:54 | .claude/scratch/acceptance-DCM-BILL-17 @c79750b+9957943f; scope backend, 48 tests; wall 8.64s; reported test time 6.53s; files/classes: src.django_core_micha.billing.tests.test_stripe_secret_guards 6.53s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
<!-- acceptance:end -->