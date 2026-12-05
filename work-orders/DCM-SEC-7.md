# DCM-SEC-7 — Billing webhook fails closed without a Stripe webhook secret

Prepared: 2026-12-05. Target repository: `django-core-micha` (`main`). Origin: webapp-management SECURITY_FINDINGS.md S281.

# A. Envelope — addressed to everyone

## Goal & expected outcome

- Goal: the shared billing webhook never accepts a Stripe event unless a non-empty webhook secret is configured, and an app that installs billing outside local development and tests cannot start its checks green without its Stripe secrets.
- Expected outcome: with `STRIPE_WEBHOOK_SECRET` empty or missing, every request to the billing webhook is rejected before any signature verification or event handling, and nothing is written; with a configured secret, correctly signed events are processed exactly as today. When `django_core_micha.billing` is installed and `ENV_TYPE` is neither `local` nor `test` (including unset), Django's system checks report an error for an empty `STRIPE_WEBHOOK_SECRET` and for an empty `STRIPE_SECRET_KEY`; in `local` and `test` they report nothing for these settings. The change ships as a minor release of the package with a CHANGELOG entry.
- Existing capabilities: `billing/apps.py` already registers the billing system check (`dcm_billing.E001`, `E002`); the `ENV_TYPE in {"local", "test"}` convention is used by `receipts/apps.py` for the same kind of guard; bigler-consult's own Stripe webhook already refuses an empty secret (reference behaviour only, no shared code).

## Why

Stripe signs webhooks with HMAC-SHA256, and an empty key is a valid key. The webhook passes `getattr(settings, "STRIPE_WEBHOOK_SECRET", "")` straight to signature verification, so wherever the secret is missing, an anonymous caller can forge `checkout.session.completed` and similar events and grant itself tokens, seats or active subscriptions. maana runs this module in production (`api/billing/` on `main`); its secret is declared in `secrets.yaml`, but nothing in the package enforces that it is present.

## Scope + non-goals

- In scope: the billing webhook view's handling of an empty secret; the billing system check for the two Stripe settings; tests; version bump and CHANGELOG.
- Non-goals: no change to event handling, idempotency, plan sync, checkout, portal or object subscriptions; no change to how `STRIPE_SECRET_KEY` is used at call time; no change in any consumer app (pin bumps in maana and other consumers follow their normal flow); no change to bigler-consult's own webhook; no new settings.

## Tier · precondition / gate

- Tier 3: shared core and money/billing. Effort 2/10.
- Precondition: none.

## Risks

- A consumer whose staging or production environment lacks either secret fails its system checks after the pin bump, which can stop a deploy. That is the intended fail-closed behaviour; maana declares both secrets per target.
- An environment that does not set `ENV_TYPE` counts as non-local and needs both secrets once billing is installed.
- The rejection must not reveal whether a secret is configured beyond what the status code implies, and must not log request bodies.

## Required evidence

- Webhook: a scoped test that a request with a signature computed over an empty key is rejected and changes no billing state when `STRIPE_WEBHOOK_SECRET` is empty or unset; the existing signed-event tests (`billing/tests/test_stripe_chunk_b.py`, `billing/tests/test_withdrawal_refund_event.py`) stay green.
- System check: scoped tests that an empty `STRIPE_WEBHOOK_SECRET` and an empty `STRIPE_SECRET_KEY` each produce an error when `ENV_TYPE` is `production`, `staging` or unset, and no error for `local` and `test`.
- The billing test suite passes; CHANGELOG entry and version bump present.

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- Webhook view: `src/django_core_micha/billing/views.py` (`webhook`, ~line 481; secret read ~line 486).
- Stripe client setup: `src/django_core_micha/billing/stripe_service.py` (`_stripe`, ~line 25; `STRIPE_SECRET_KEY` read ~line 30).
- Billing system check: `src/django_core_micha/billing/apps.py` (`billing_config_check`, ids `dcm_billing.E001`/`E002`).
- Environment-guard convention: `src/django_core_micha/receipts/apps.py` (~line 21, `ENV_TYPE not in {"local", "test"}`).
- Existing webhook tests as pattern: `src/django_core_micha/billing/tests/test_stripe_chunk_b.py` (~line 168, `override_settings(STRIPE_WEBHOOK_SECRET=...)`), `src/django_core_micha/billing/tests/test_withdrawal_refund_event.py`.
- Release metadata: `pyproject.toml` (version), `CHANGELOG.md`.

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

Shared-core lane: configured implementer, writable root `django-core-micha` only. Release follows the normal dcm minor flow (publish from `main`). After landing, report the released version to the Security chat; consumer pin bumps (maana first) are not part of this WO.

## Review routing

Tier 3 shared core / billing: the configured review lenses concurrently plus `sec_reviewer`, one closing re-run.

## Verification

Per Required evidence, through `tests.py` (billing suite plus the new tests). The Security chat moves S281 to `[x]` once maana runs the released version in production.

## Register + commit

Register row via `wo.py`; landing SHAs and the released version in Completion.

## Gate record

Gate #1 approved by the operator 2026-12-05 (Security chat, button "Orchestrator starten").

## Completion

Tier 3 · tests: billing suite via full backend scope (`tests.py --scope backend`, 2592 tests green on the final tree; first full run 2591 green and 1 red, see below).

Built as specified. `billing/views.py` `webhook` returns 400 with an empty body before `_stripe()` or signature verification when `STRIPE_WEBHOOK_SECRET` is empty or unset. `billing/apps.py` `billing_config_check` adds `dcm_billing.E003` (webhook secret) and `dcm_billing.E004` (`STRIPE_SECRET_KEY`) when `ENV_TYPE` is not `local`/`test` (unset counts as non-local). Release 3.58.0 (`pyproject.toml`, `CHANGELOG.md`). New tests: `billing/tests/test_stripe_secret_guards.py` (empty-key signature rejected without writes, both empty and unset; configured secret accepts a signed event; both checks over production/staging/unset/local/test, empty and unset; configured secrets raise no error).

Implementer: codex/gpt-6.1-terra, level medium (RESULT: DONE, 22 tests passed in its sandbox). Fix dispatch: codex/gpt-6.1-terra medium, two tests-lens defects (configured-secret acceptance case, configured-secrets no-error case).

Envelope self-pass: (1) the diff does what Part A asks; (2) nothing beyond it (no event handling, idempotency, checkout or consumer changes); (3) nothing missing: webhook test, system-check tests, CHANGELOG and version present.

Review: round 1 and closing round 2, lenses envelope, regression, duplication, tests, sec_review (hosted OpenAI: envelope/regression/tests/sec_review gpt-6.1-terra, duplication gpt-6-luna). 3 raised (all tests lens), 2 accepted and fixed (round 1), 1 rejected (round 2: invalid-signature rejection with a configured secret is already covered by `test_stripe_chunk_b.py::test_webhook_rejects_bad_signature_and_replay_is_idempotent`). Carried: 0. No security, regression, envelope or duplication findings in either round.

Pre-existing/related red: the existing `test_withdrawal_refund_event.py::test_replayed_webhook_event_id_completes_once` mocks signature verification and relied on the empty secret being accepted; it failed with 400 after the change. Fixed by setting `STRIPE_WEBHOOK_SECRET` in that test's `override_settings` (one line, test only, found by the full backend run after the closing review). Self-check of that edit: it only supplies the now-required setting, verification stays mocked, no assertion changed; the test and its two siblings pass on the final tree (rerun with `--select`, gate GREEN 2592/2592). It joins the landing without a further review round (WS-GOV-194).

Operator-relevant note: maana and every other consumer with `django_core_micha.billing` installed need both Stripe secrets (or `ENV_TYPE` local/test) in every environment once they bump to 3.58.0; a consumer's own tests that post to the webhook with mocked verification must set `STRIPE_WEBHOOK_SECRET`.

Part B: accurate.
