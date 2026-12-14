# DCM-BILL-20 — Effective billing group, grants and individual limits

# A. Envelope

## Goal and expected outcome

Resolve the effective plan and spend limits for the authenticated account in its app. Apply a time-limited privilege without replacing the paid agreement.

Support User, Privileged and Operator. Only trusted app identity can establish Operator status. Return the effective feature keys, allowance, purchase permission, cost limits and expiry. Resolve expiration on access. Apply group defaults and personal overrides below mandatory caps. Treat zero separately from absence. Preserve existing free grants and benefit sources.

**Restore contract (BCO-UI-35).** For group and allowance rules, preserve the latest accepted value per scope across a BCO staging restore. Reject lower revisions and conflicting equal versions. Identical replays are idempotent. Never mint a replacement for a missing production revision.

**Pilot billing limits.** Keep separately purchased credits on the same app account after privilege expiry, cancellation or term end. Allow their use without a paid plan wherever the feature is available and within caps. A credit balance cannot grant access. Resolve temporary privileges independently of paid terms and never create an automatic top-up, complimentary credit or renewal on expiry.

### Central Stripe payments

An explicit purchase request needs the current trusted group and effective purchase permission before calling BCO. Re-evaluate on a new attempt, including after privilege expiry. Reject forged or revoked rights. A role change neither starts a purchase nor destroys a confirmed paid term or a payer's management rights. Keep permission decisions independent of the local balance and the browser.

### Corrections before the pilot release (2026-12-14)

The landed resolver (f00a2fe) deviates from the outcome above in three places. Correct them before DCM-CHAT-38 builds on it.

- **A privilege only adds.** While a time-limited privilege applies, the effective feature keys are the union of the paid agreement's and the privilege's. Allowance and cost limits are the higher of the two, still under the mandatory caps. A privilege never narrows what the paid agreement grants, and its expiry returns exactly the paid agreement.
- **Legacy free access keeps its features.** An existing free grant or benefit source (including legacy `FreeAccess`) contributes its feature keys to the effective plan in the managed resolution, as it did before managed resolution.
- **Operator usage stays separate.** Usage made under Operator status counts only against the Operator limits. It never consumes the account's personal monthly token allowance or its personal CHF limits, before or after a role change, and a role change resets no counter.

## Scope + non-goals

- Target: django-core-micha on main. Changes to linked repositories belong to their own orders.
- Existing capabilities: DCM already has Stripe checkout, grants, team seats, an append-only ledger and AI cost recording. UCM consumes billing responses.
- Non-goals: No client-supplied elevation, automatic purchase, plan cancellation, role creation in an identity provider or changes to seat ownership.
- Carried: de1ce130 (DCM-BILL-20), 66f25ee9 (DCM-BILL-20), 50c183a7 (DCM-BILL-20), 74f42925 (DCM-BILL-20), 652f164c (DCM-BILL-20)

## Tier and prerequisites

DCM-PRIV-13 is available. DCM-BILL-18 lands first, DCM-PRIV-14 publishes the intervening minor including the BILL-18 baseline, then DCM-BILL-19 and DCM-BILL-20 precede CHAT-38/39 and BILL-21. No consumer rollout gates billing development. BCO work may continue in parallel.

Tier 3 · Effort: 7/10 · shared core. The 2026-12-14 corrections alone: Effort 3/10.

BCO-AI-5 contract. Depends on DCM-BILL-18 and DCM-BILL-19. Own the trusted group resolver. Combine app-attested identity and Operator status with approved grants and expiry, then supply the scoped result to DCM-CHAT-38. Chat alone applies model eligibility.

**Release role.** Contributor to the pilot release owned by DCM-BILL-21. No version bump, separate publish or consumer pin in this order. No major release is authorized. A major requires separate Operator approval naming the exact version.

## Risks

Incorrect expiry or stale role cache can grant unauthorized access or silently start charging.

## Required evidence

- DCM-BILL-20-T1 (backend) — Test just before and at expiry, indefinite grant, concurrent revocation, existing paid plan, free access, forged role, hard cap, zero limit, missing group and independent Operator usage. Restore regression under BCO-UI-35. Restore an older privileged rule after revocation. It cannot restore elevated access. Verify compatibility with both the DCM-PRIV-13 and DCM-PRIV-14 baselines and consumers without managed modes. No billing operation may alter an app masking decision. Check surviving purchased credit under a free entitlement, denial on a paid-only feature and no transfer, purchase or cap reset on a role change. A stale or denied purchase permission causes zero checkout calls. An allowed explicit start passes only the effective local payer and subject to BCO.
- DCM-BILL-20-T2 (backend) — A paid plan with a narrower time-limited privilege keeps every paid feature and the higher allowance and limits until expiry, then exactly the paid agreement. Legacy free access adds its feature keys to the managed plan. Operator usage leaves the personal allowance and personal CHF limits untouched before and after a role change in both directions. An allowance-only settlement with zero purchased balance settles correctly. A revocation injected between attempt creation and the second permission check causes zero checkout calls for both subject paths. DCM-BILL-20-T1 stays green.

Use synthetic actors and fixtures. Cover applicable permission and security tests, denial paths and the affected inventories. No real payments, prompts, credentials or personal records in evidence.

## B. Implementation map

- Existing scope: `src/django_core_micha/billing/services.py`, `src/django_core_micha/billing/models.py`, `src/django_core_micha/billing/config.py`, `src/django_core_micha/billing/views.py`, `src/django_core_micha/billing/operator.py`, `docs/design/billing.md`.
- Evidence locations: `src/django_core_micha/billing/tests/test_operator_endpoints.py`, `src/django_core_micha/billing/tests/test_me_details.py`, `src/django_core_micha/billing/tests/test_domain.py`.
- Environment: DCM test interpreter and existing database fixtures. PostgreSQL for concurrency.
- 2026-12-14 corrections: `src/django_core_micha/billing/effective.py`, `effective_usage.py`, `metering.py`, `central_object_checkout.py`, `published_checkout.py`; evidence `tests/test_effective_usage.py`, `tests/test_central_payments.py`, new `tests/test_effective_corrections.py`.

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

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Use the configured orchestrator workflow and independent review for this snapshot. Record actual routing, scoped tests, acceptance results per criterion and outstanding findings here. Keep every row unverified until evidence exists.

## Gate record

2026-12-14 — Operator decision in the BCO Expertenchat ("Ja, zuerst beheben"): fix the three product defects and two test gaps carried from the f00a2fe landing before DCM-CHAT-38, as the corrections in Part A. No version bump, publish or consumer pin.

Gate #1 approved by the operator 2026-12-14 ("Beide freigeben", BCO Expertenchat) for the 2026-12-14 corrections and DCM-BILL-20-T2.

Gate #1 approved by the operator 2026-12-14 for the 2026-12-13 revised scope (central BCO payments), with the start instruction (BCO Expertenchat, answer "Ja, beide"). DCM-BILL-18 and DCM-BILL-19 have landed. No version bump, publish or consumer pin.

2026-12-13 — Operator decision in the BCO planning chat (“Stripe zentral über BCO”): BCO alone handles Stripe for participating apps. DCM handles app authorization and local fulfillment. This amendment supersedes earlier direct payment assumptions. Gate #1 pending for the revised scope. Planning only, no new implementation, deployment or live payment approval.

2026-12-13 — Operator decision in the BCO planning chat (“Gut, bitte alles so anpassen”): split local subscription protection into DCM-PRIV-14 after BILL-18, with separate chat and completion permissions for every app. Central selection stays in CHAT-38/39. This planning amendment supersedes conflicting release and scope notes. No new handover, activation or promotion approval.

2026-12-13 — Operator amendment in the BCO planning chat. Operator decisions 5A and 5B and explicit approval of the simplified billing scope. Purchased tokens survive cancellation in the original app. No automatic top-up. Follow the pilot limits in Part A and bigler-consult/WORK_ORDERS.md. Planning only. No new implementation, handover or promotion approval.

2026-12-13 — Operator amendment in the BCO planning chat. DCM-PRIV-13 must be published and installable first. DCM and BCO billing may then proceed alongside all nine app reviews. No app rollout gates billing development. Planning only. No new implementation, handover or promotion approval.

Gate #1 approved by the operator 2026-12-12 (BCO planning chat, explicit reply approving the 23 pilot WOs, excluding Gemini and sciCORE). This approval covers DCM-BILL-20 at 8aef356.

The operator deferred implementation. Keep this WO planned and wait for an explicit start instruction. All prerequisites and later gates remain in effect.

## Completion

### Corrections before the pilot release, 2026-12-14

Part B: accurate for the amendment. The stale T1 domain expectation now includes paid benefits. No checkout production change was needed. No release or consumer change.

- de1ce130 resolved by combining paid and privilege features and taking higher allowances and CHF limits under mandatory caps. A current paid User rule is required.
- 66f25ee9 resolved by including active FreeAccess features and excluding revoked and future grants.
- 50c183a7 resolved by separating holds and settlements by the reservation's internal usage flag across role changes.
- 74f42925 resolved by settling entirely against allowance without purchased credit.
- 652f164c resolved by injecting revocation at the second permission check and asserting zero personal and project checkout calls.

The approved 2026-12-14 amendment authorized rounds 3 and 4. Codex gpt-6.1-terra medium implemented and fixed the change. Both rounds used Codex gpt-6.1-terra for envelope, regression, tests and sec_review and gpt-6-luna for duplication. Round 3 duplication recovered on reattachment. No fallback. The original round 2 identified all five issues. Three new round 3 findings were fixed, covering missing paid policy, inactive free grants and open holds. Round 4 raised four findings. Two defects remain in carried.md covering paid precedence over personal privilege overrides and displayed expiry if the User rule ends first. Two test nits were rejected because the higher-privilege and inactive-grant assertions protect existing behavior alongside paired narrower-privilege and active-grant cases. Amendment total 7 raised, 5 accepted, worst defect.

Orchestrator checked the scoped diff for actor and app isolation, trusted group selection, caps, revocation and exposure. No new route, WebSocket or identity source. Synthetic evidence on PostgreSQL with the test environment first on PATH ran `python -I .claude/scripts/acceptance.py --repo django-core-micha --wo DCM-BILL-20 --ids DCM-BILL-20-T1 DCM-BILL-20-T2` (67 and 34 tests, overlapping) and `python -I .claude/scripts/tests.py --repo django-core-micha --wo DCM-BILL-20 --scope backend --select src/django_core_micha/billing/tests` (755 passed, none skipped, tree 571ef24+89f7f0cf). Test role transitions with both settled and pending usage.

### Original implementation


<!-- acceptance:begin -->
Acceptance (local-stack, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| DCM-BILL-20-T1 | T | pass | 2026-12-14 15:56 | .claude/scratch/acceptance-DCM-BILL-20 @571ef24+c640de8d; scope backend, 67 tests, batched x2; shared batch wall 22.14s; reported test time 18.94s; files/classes: src.django_core_micha.billing.tests.test_billing_privacy_isolation 1.47s, src.django_core_micha.billing.tests.test_central_payments 3.35s, src.django_core_micha.billing.tests.test_domain 0.84s, src.django_core_micha.billing.tests.test_effective_corrections 0.88s, src.django_core_micha.billing.tests.test_effective_usage 9.78s, src.django_core_micha.billing.tests.test_me_details 1.30s, src.django_core_micha.billing.tests.test_operator_endpoints 1.31s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-BILL-20-T2 | T | pass | 2026-12-14 15:56 | .claude/scratch/acceptance-DCM-BILL-20 @571ef24+c640de8d; scope backend, 34 tests, batched x2; shared batch wall 22.14s; reported test time 18.94s; files/classes: src.django_core_micha.billing.tests.test_billing_privacy_isolation 1.47s, src.django_core_micha.billing.tests.test_central_payments 3.35s, src.django_core_micha.billing.tests.test_domain 0.84s, src.django_core_micha.billing.tests.test_effective_corrections 0.88s, src.django_core_micha.billing.tests.test_effective_usage 9.78s, src.django_core_micha.billing.tests.test_me_details 1.30s, src.django_core_micha.billing.tests.test_operator_endpoints 1.31s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
<!-- acceptance:end -->
Part B: errors: Orchestrator found central checkout now in published_checkout and central_object_checkout, with separate metering modules. Added their coverage, privacy isolation and effective usage. The last dated start approval governs.

Codex gpt-6.1-terra medium implemented in chunks after two no-change stops. The local snapshot contract follows BCO-AI-5. No route fallback. The Orchestrator aligned the synthetic operator fixture with mandatory caps. Codex gpt-6.1-terra high fixed the first review and three failing tests. Only runner results count as evidence.

Both collected rounds used Codex gpt-6.1-terra for envelope, regression, tests and sec_review and gpt-6-luna for duplication. 15 distinct findings, 14 accepted, worst blocker. Round one corrected revocation fallback, allowance settlement, reservation retries, authorization without a feature mapper and five test gaps. Central payment still requires positive authorization. Round two's reported missing F import is contradicted by services.py line 93 inside debit_tokens and passing debit coverage. Five nonblocking defects are recorded in work-orders/carried.md for feature overlap, free grants, internal usage and two additional test cases.

Orchestrator scope and security check covered local actor and subject binding, trusted operator attestation, revision locks, checkout retries, account scope and the authenticated response. No new endpoints or WebSocket consumers. Legacy and workload masking fixtures passed. No external payment, browser, release or consumer changes.

With the test virtual environment first on PATH, ran `python -I .claude/scripts/acceptance.py --repo django-core-micha --wo DCM-BILL-20` and `python -I .claude/scripts/tests.py --repo django-core-micha --wo DCM-BILL-20 --scope backend --select src/django_core_micha/billing/tests`. Final billing gate passed all 741 tests including PostgreSQL locks and billing route inventory, tree 0278c54+44bf1ff8. The lesson is to exercise purchase permissions with explicit synthetic policies in lifecycle fixtures.
