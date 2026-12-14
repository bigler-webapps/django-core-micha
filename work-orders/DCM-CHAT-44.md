# DCM-CHAT-44 — Resolve managed AI groups independently of billing activation

## A. Envelope

Release amendment, 2026-12-14. Supersede the release exclusion below for django-core-micha 3.76.0 only. Compare the complete delta with published 3.75.0 and rule out version collisions. Update package metadata and changelog, review the release, rerun the shared-core gate and both criteria, then publish through the regular main workflow. Verify both archives, checksums, contents, compatibility and a fresh installation before closing. No app pins, activation or production operations.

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

2026-12-14 — Operator approved the release amendment under WS-GOV-94 (BCO coordination 01a27611-4c49-7390-baa4-22ba243ca1c5, answer to call_1608ecbea02e4b8eadc904f02da3b7cf). Publish and verify DCM 3.76.0. This supersedes the publication hold only for this version. No app pins, activation or production changes.

Gate #1 approved by the operator 2026-12-14 (BCO coordination 01a27611-4c49-7390-baa4-22ba243ca1c5, reply to call_19582f3b3ffa480897009e3229f2ac48). Approved scope 18609f3. Core implementation may run alongside BCO-AI-4. No package publication, release bump or activation. Release, live operations and promotion remain separate.

2026-12-14 — The operator requested preparation only in BCO coordination 01a27611-4c49-7390-baa4-22ba243ca1c5, reply to call_bb81971882ab46ff8d36986eb4d206fc. Gate #1 pending for this scope. Release, activation and promotion require separate decisions.

## Completion


<!-- acceptance:begin -->
Acceptance (local-stack, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| DCM-CHAT-44-T1 | T | pass | 2026-12-15 00:06 | .claude/scratch/acceptance-DCM-CHAT-44 @8666a1a+2c942cd4; scope backend, 69 tests, batched x2; shared batch wall 17.07s; reported test time 13.53s; files/classes: src.django_core_micha.assistant.tests.test_completion 1.00s, src.django_core_micha.assistant.tests.test_managed_policy 2.99s, src.django_core_micha.billing.tests.test_effective_usage 1.70s, tests.test_ai_policy 7.83s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-CHAT-44-T2 | T | pass | 2026-12-15 00:06 | .claude/scratch/acceptance-DCM-CHAT-44 @8666a1a+2c942cd4; scope backend, 35 tests, batched x2; shared batch wall 17.07s; reported test time 13.53s; files/classes: src.django_core_micha.assistant.tests.test_completion 1.00s, src.django_core_micha.assistant.tests.test_managed_policy 2.99s, src.django_core_micha.billing.tests.test_effective_usage 1.70s, tests.test_ai_policy 7.83s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
<!-- acceptance:end -->
Local implementation and acceptance complete. The initial publication hold was superseded by the named 3.76.0 approval above.

Release preflight compared both PyPI 3.75.0 archives with 4f46a26. All 659 package files matched in each distribution. Both published SHA-256 values and the wheel RECORD matched. No 3.76.0 existed. The entire subsequent delta contained only this WO and the DCM-NOTIF-35 register closure. Round 3 covers the approved release amendment and the complete package delta from 3.75.0.

Release review and self-check, 2026-12-15. codex/gpt-6.1-terra · lenses: requirements, engineering, tests, sec_review · rounds 1–3 (round 3: approved 3.76.0 release amendment) · 9 raised · 9 accepted · worst accepted: defect · 8 fixed · 1 carried. The independent security and engineering lenses reported no findings. The requirements lens identified one non-blocking limitation recorded in work-orders/carried.md. Boolean local Operator attestation denies use during withdrawal but cannot distinguish reinstatement with otherwise identical authority. The tests lens requested coverage of expired and revoked privileged rules. The inspected test-only additions assert fallback and both revision changes. The historical unparameterized repair test ID now exercises actual revocation alongside the renamed revision and session cases. No runtime or dependency changes after review.

Release gate: tests.py --scope backend --full shared-core ran 3717 tests with zero failures and three skips. Its historical list required the original repair ID. The subsequent affected run covered 109 tests including all repair cases, 3722 historical entries green including previous parameter names. Logs: tests-django-core-micha-20261214-235844 and tests-django-core-micha-20261215-000553. Both acceptance criteria passed on the corrected tree. The two earlier local commits 858ad33 and 8666a1a belong to this order.

BCO-AI-5 and MAANA-AI-7 contract
- DCM_AI_POLICY_GROUP_ONLY defaults off. After authenticated import a consumer may resolve API choices using current local group and account snapshots without a feature mapper. Local Operator attestation requires explicit cost limits. Existing usage adapters and managed billing denials remain mandatory.
- Use the opaque entry and policy revision for the authenticated actor, scope and workload. Reselect after relevant authority changes. Completion requires current dispatch_check consent and matching route capability in modes. Consumer adoption requires a separate release and verified import.

Part B: errors: the implementer also needed turns.py, both API drivers and their common disclosure boundary, plus dedicated authority and chat tests. The checkout is 3.75.0. Use .venv-test for the sanctioned runners due to the global Django/DRF mismatch.

Implementation ran in scoped chunks on codex/gpt-6.1-terra medium after an incomplete first dispatch. No fallback. FOREIGN-OPEN paths belonged to earlier chunks or this WO's register update.
Review: codex/gpt-6.1-terra · lenses: requirements, engineering, tests, sec_review · rounds 1+2 · 7 raised · 7 accepted · worst accepted: defect · all fixed · 0 carried.
Round 1 narrowed authority evidence to applicable rules, isolated forged Operator elevation and verified managed denials through completion. The full run caught duplicate checks, now consolidated immediately before API requests. Round 2 self-check: Closing review fixes only add assertions and synthetic tests in three reviewed test files for replay/conflict, reselection, revoked session on retry and both API clients. Inspected the delta. No runtime change. All 106 selected tests and T1/T2 passed.
Full backend gate passed with 3714 listed, 3 skipped. Final affected run passed 106 tests, including the API drivers with fake clients. Combined gate green for 3718 listed, no missing or red results. Evidence folders tests-django-core-micha-20261214-234821 and tests-django-core-micha-20261214-235551.

### Release verification, 2026-12-15

Published [django-core-micha 3.76.0](https://pypi.org/project/django-core-micha/3.76.0/) from 214ba2963089262372b9618a0dcf9fafef78ce21 on main, register head a33d47cb28e10841c5388cf9e06586b2c123988e. The [regular workflow](https://github.com/bigler-webapps/django-core-micha/actions/runs/49416067371) passed tests, build and upload. Existing token authentication disabled attestations. After index propagation both distributions were present and not yanked. Their lengths and SHA-256 matched PyPI. All 662 tracked package files matched the Git blobs in each archive. The wheel RECORD and source pyproject matched. Python requirements, dependencies and extras matched 3.75.0 in both distributions.

- django_core_micha-3.76.0-py3-none-any.whl `0af01830cf37e67507dbfc9fe685f723bbe3297d6000008d261ceea9975c9c6e`
- django_core_micha-3.76.0.tar.gz `739c3befdfc998b4d69ba7afd328047626ae1a7ffd5d14b4507788a4d98988be`

Fresh Python 3.14.4 venv, Django 6.1.4 and DRF 3.18.3. The isolated pip install report matched the wheel SHA-256 and all 662 installed package files matched the wheel. Installed metadata reported 3.76.0. pip check passed. Django setup, DRF views, group resolution, chat and completion imports, dispatch_check signature and default-off behavior passed without an app deployment.

Commands from webapps, with the existing test venv first on PATH for test evidence

- python -I "C:/Users/Micha Bigler/Documents/webapps/.claude/scripts/tests.py" --repo django-core-micha --scope backend --wo DCM-CHAT-44 --full shared-core
- python -I "C:/Users/Micha Bigler/Documents/webapps/.claude/scripts/tests.py" --repo django-core-micha --scope backend --select src/django_core_micha/assistant/tests/test_group_only_chat.py --select src/django_core_micha/assistant/tests/test_completion.py --select src/django_core_micha/billing/tests/test_effective_usage.py --select tests/test_ai_policy.py --select src/django_core_micha/assistant/tests/test_lookup_authorization.py --select src/django_core_micha/assistant/tests/test_group_authority.py --wo DCM-CHAT-44
- python -I "C:/Users/Micha Bigler/Documents/webapps/.claude/scripts/acceptance.py" --repo django-core-micha --wo DCM-CHAT-44
- gh run watch 49416067371 -R bigler-webapps/django-core-micha --exit-status --interval 30
- python -I .claude/scratch/DCM-CHAT-44-verify.py 3.76.0 214ba29
- python -I -m venv .claude/scratch/DCM-CHAT-44-install
- .claude/scratch/DCM-CHAT-44-install/Scripts/python.exe -I -m pip --isolated install -q --disable-pip-version-check --no-cache-dir --index-url https://pypi.org/simple --report .claude/scratch/DCM-CHAT-44-install/report.json django-core-micha==3.76.0
- .claude/scratch/DCM-CHAT-44-install/Scripts/python.exe -I -m pip --isolated check
- .claude/scratch/DCM-CHAT-44-install/Scripts/python.exe -I .claude/scratch/DCM-CHAT-44-installed.py

Self-check after publication covers release evidence and the register only. No app pins, activation or production changes.
