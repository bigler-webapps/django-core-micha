# DCM-CHAT-44 — Resolve managed AI groups independently of billing activation

## A. Envelope

## Goal and expected outcome

MAANA-AI-7 needs trusted model selection before billing cutover. In 3.72.0 a feature mapper enables both group resolution and managed usage checks. An empty mapper can deny existing workloads. A server may opt into group selection alone for ordinary API chat and completion. Metering, existing plans and purchase eligibility must stay unchanged.

## Scope + non-goals

- Target django-core-micha on main. Extend managed policy for consumers with the existing billing rule store. The new opt-in defaults off. Preserve existing consumers, the managed billing path and the BCO document extraction default.
- Use the same effective group semantics as DCM-BILL-20, with trusted BCO-AI-5 rules accepted by the enrolled consumer. Require matching app and authenticated active user, current project access and the exact workload. An active local Operator attestation and a current Operator rule with explicit cost limits are both necessary. Remote account data cannot assign Operator. Other users need a verified account binding and a valid group rule. Never fabricate a User assignment. Preserve the existing explicit expiry and revocation semantics, including a return to User only where already authorized and supported by a current User rule. Missing, corrupt, unverifiable or inconsistent authority denies selection and dispatch.
- A group-only decision confers no new features, purchase rights, subscriptions, quota, exemptions or billing activation. Continue enforcing the app's existing limits. When managed billing applies, its denials stand. Reject incompatible authorities. No automatic substitution of model, group, credential source or funding route.
- Bind each public selection to the applicable policy and group authority. Recheck on lookup, enqueue, dispatch and retry. A changed relevant grant invalidates the previous choice even when the model and policy revision are unchanged. Keep private identifiers, account details and provider configuration server-side.
- For API completion including QDA and translation, require the precise authorized API route, consent, current workload capability and group-specific protection at the provider boundary. Unsupported protection, lost permission, ambiguous source or missing project authority prevents the call. Preserve mandatory protection, separate chat and completion grants and all subscription restrictions.
- Existing capabilities include DCM group selection, versioned billing snapshots, effective groups, usage checks and masking. UCM already displays public choices. BCO owns publication and Maana owns authenticated import. No new transport, app changes, UI, schema, dependency, subscription extension, payment, release or live operation in this scope.
- Carried: none

## Tier and prerequisites

Tier 3 · Effort: 7/10 · shared core, authorization, protection and billing. Based on DCM-CHAT-38/39, DCM-BILL-20 and DCM-CHAT-43. Use synthetic snapshots matching the existing billing contract. App rollout is separate.

## Risks

Treating an absent rule as membership would grant access. An opt-in that also enables billing could change real charges. A queued request can outlive consent or a grant. Loss of trusted context must prevent provider contact.

## Required evidence

- DCM-CHAT-44-T1 (backend) — Prove User, Privileged, expired and revoked grants, active and inactive Operators, forged elevation, missing group or account, cross-app mismatch, replay and conflicting authority with real rule records and synthetic identities. Compare ordinary billing outcomes with and without the new opt-in. Verify existing metering, limits, balances, checkout rights and full billing denials remain intact. Include the off state, existing extraction and legacy group behaviour.
- DCM-CHAT-44-T2 (backend) — Use captured synthetic API driver calls for chat, retry and completion. Check masked payloads and no private UI metadata. Prove zero calls on changes between queue and dispatch, revoked membership or consent, stale selectors, invalid protection, unsupported Context and attempts to switch source or use a subscription. A valid higher revision requires a fresh selection. Keep the security and permission inventories green.

## B. Implementation map

- Policy and group resolution in `src/django_core_micha/ai_policy/group_selection.py`, `src/django_core_micha/assistant/group_chat_selection.py` and `src/django_core_micha/assistant/completion.py`.
- Existing group contracts in `src/django_core_micha/billing/effective.py`, `src/django_core_micha/billing/effective_usage.py` and `docs/design/billing.md`.
- Existing coverage in `tests/test_ai_policy.py`, `src/django_core_micha/billing/tests/test_effective_usage.py`, `src/django_core_micha/assistant/tests/test_managed_policy.py` and `src/django_core_micha/assistant/tests/test_completion.py`.
- Local core test environment with synthetic users, policy records and fake drivers.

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
> is no separate plan file. Read the nearest `AGENTS.md` and the
> app `MEMORY.md` ONLY for conventions; the engineering rules of your task's area are part of your prompt, so load no other skill. Stay in scope; do not touch auth/permissions/deps/schema/CI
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
> Narrate continuously: a `PLAN: <step1> | <step2> | …` line up front, then a single-line
> `PROGRESS: [<n>/<total>] <present-tense action>` before every relevant action (and `… done` on
> completion), spaced so no gap exceeds ~2 min, stdout unbuffered, plus exactly one final
> `RESULT: DONE|BLOCKED <reason>`.

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

After Gate #1 follow orchestrate-codex with independent security and general review, affected inventories, both criteria and the shared-core gate. Record the tested group-only contract for BCO-AI-5 and MAANA-AI-7. Keep publication separate. No version change or package publish without the operator's named release decision. Check the entire release delta and verify artifacts and a clean installation before consumer adoption.

## Gate record

Gate #1 approved by the operator 2026-12-14 (BCO coordination 01a27611-4c49-7390-baa4-22ba243ca1c5, reply to call_19582f3b3ffa480897009e3229f2ac48). Approved scope 18609f3. Core implementation may run alongside BCO-AI-4. No package publication, release bump or activation. Release, live operations and promotion remain separate.

2026-12-14 — The operator requested preparation only in BCO coordination 01a27611-4c49-7390-baa4-22ba243ca1c5, reply to call_bb81971882ab46ff8d36986eb4d206fc. Gate #1 pending for this scope. Release, activation and promotion require separate decisions.

## Completion


<!-- acceptance:begin -->
Acceptance (local-stack, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| DCM-CHAT-44-T1 | T | pass | 2026-12-14 23:56 | .claude/scratch/acceptance-DCM-CHAT-44 @c68fd12+1b8506b7; scope backend, 69 tests, batched x2; shared batch wall 16.08s; reported test time 13.20s; files/classes: src.django_core_micha.assistant.tests.test_completion 1.43s, src.django_core_micha.assistant.tests.test_managed_policy 3.48s, src.django_core_micha.billing.tests.test_effective_usage 1.95s, tests.test_ai_policy 6.34s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-CHAT-44-T2 | T | pass | 2026-12-14 23:56 | .claude/scratch/acceptance-DCM-CHAT-44 @c68fd12+1b8506b7; scope backend, 35 tests, batched x2; shared batch wall 16.08s; reported test time 13.20s; files/classes: src.django_core_micha.assistant.tests.test_completion 1.43s, src.django_core_micha.assistant.tests.test_managed_policy 3.48s, src.django_core_micha.billing.tests.test_effective_usage 1.95s, tests.test_ai_policy 6.34s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
<!-- acceptance:end -->
Local implementation and acceptance complete. Push held under the no-publication condition. The main workflow watches source paths and publishes on a failed PyPI version lookup. No version, pin, activation or deployment changes.

BCO-AI-5 and MAANA-AI-7 contract
- DCM_AI_POLICY_GROUP_ONLY defaults off. After authenticated import a consumer may resolve API choices using current local group and account snapshots without a feature mapper. Local Operator attestation requires explicit cost limits. Existing usage adapters and managed billing denials remain mandatory.
- Use the opaque entry and policy revision for the authenticated actor, scope and workload. Reselect after relevant authority changes. Completion requires current dispatch_check consent and matching route capability in modes. Consumer adoption requires a separate release and verified import.

Part B: errors: the implementer also needed turns.py, both API drivers and their common disclosure boundary, plus dedicated authority and chat tests. The checkout is 3.75.0. Use .venv-test for the sanctioned runners due to the global Django/DRF mismatch.

Implementation ran in scoped chunks on codex/gpt-6.1-terra medium after an incomplete first dispatch. No fallback. FOREIGN-OPEN paths belonged to earlier chunks or this WO's register update.
Review: codex/gpt-6.1-terra · lenses: requirements, engineering, tests, sec_review · rounds 1+2 · 7 raised · 7 accepted · worst accepted: defect · all fixed · 0 carried.
Round 1 narrowed authority evidence to applicable rules, isolated forged Operator elevation and verified managed denials through completion. The full run caught duplicate checks, now consolidated immediately before API requests. Round 2 self-check: Closing review fixes only add assertions and synthetic tests in three reviewed test files for replay/conflict, reselection, revoked session on retry and both API clients. Inspected the delta. No runtime change. All 106 selected tests and T1/T2 passed.
Full backend gate passed with 3714 listed, 3 skipped. Final affected run passed 106 tests, including the API drivers with fake clients. Combined gate green for 3718 listed, no missing or red results. Evidence folders tests-django-core-micha-20261214-234821 and tests-django-core-micha-20261214-235551.
