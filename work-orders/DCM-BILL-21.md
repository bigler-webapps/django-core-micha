# DCM-BILL-21 — Team-only charging and member ceilings

# A. Envelope

## Goal and expected outcome

Charge only the authorized team account for team work. Enforce per-member limits and the team balance atomically. No fallback to personal credit.

Derive team from active project membership. Check current seats and package term at each request. Bind reservation and settlement to that original account even if membership changes. Keep personal and team balances, fractional amounts and refunds separate. Report remaining team and personal ceilings without exposing unrelated members.

### Binding a project to its payer

Maana owns the durable link from Team UUID to DCM TeamPackage ID. Project.owner_team selects that team. DCM resolves the package's TokenAccount and checks the authenticated member's current seat, term, app and limits. Membership alone cannot select a package. A personal project uses its personal account even when its creator has team seats.

One active package per team and one team per package within the app. The authorized package owner must also have verified team authority to confirm a binding. Reject concurrent conflicting claims. Preserve binding history on replacement. Only future reservations use a replacement. Settlement, retries and credits stay on the original package and member.

Pre-existing teams start unbound unless an explicit verified link exists. Do not infer ownership from overlap, names, expiry order or available funds. Missing, ambiguous, revoked or expired bindings block billable team operations until resolved. Return a distinct reason and keep personal funds out of the preview.

Accept the app-attested billing context and require its package identity at reserve time. DCM remains independent of Maana models. Persist the binding revision with the reservation. Expose authorized package identifiers and per-member ceilings only for the requested context.

**Restore contract (BCO-UI-35).** For team package terms and app-attested binding revisions, preserve the latest accepted value per scope across a BCO staging restore. Reject lower revisions and conflicting equal versions. Identical replays are idempotent. Never mint a replacement for a missing production revision. Maana owns the local binding version independently of BCO offer versions. A restore cannot rewrite that binding.

**Pilot billing limits.** Team plans require their own purchase. A personal subscription or package never converts into a team balance. No mid-term tariff recalculation, personal fallback or automatic reload. Seat administration remains independent of tariff changes. Existing confirmed reversals stay on the original payer.

### Central Stripe payments

Consume the DCM-BILL-19 central payment contract for team purchases. Bind the app, environment, original authorized payer, team and package to the confirmed BCO purchase. Only its matching financial effect may establish or renew the paid term. Confirmed refunds adjust the original funding account once, even after seat reassignment. Require current local authority for seat use. A return URL, another team's purchase or a personal balance cannot establish team access. Include central personal, team and object scenarios in the combined release.

## Scope + non-goals

- Target: django-core-micha on main. Changes to linked repositories belong to their own orders.
- Existing capabilities: DCM already has Stripe checkout, grants, team seats, an append-only ledger and AI cost recording. UCM consumes billing responses.
- Non-goals: No personal retries, shared global wallet, cross-team transfer, automatic top-up or seat escalation. Retain package ownership and existing seat limits.
- Carried: none

## Tier and prerequisites

DCM-PRIV-13 is available. DCM-BILL-18 lands first, DCM-PRIV-14 publishes the intervening minor including the BILL-18 baseline, then DCM-BILL-19 and DCM-BILL-20 precede CHAT-38/39 and BILL-21. No consumer rollout gates billing development. BCO work may continue in parallel.

Tier 3 · Effort: 7/10 · shared core.

BCO-AI-7, DCM-BILL-18 and DCM-BILL-20. Consumer contracts for UCM-BILL-13 and MAANA-AI-9.

**Release role.** Release owner of the later pilot only. Verify upgrades from either Privacy minor, including consumers already migrated by BILL-18. Never reapply metering data or re-enable a disabled grant. After the other ready contributions, review the accumulated diff and changelog and run combined compatibility checks against both cores. Publish one DCM minor to PyPI after UCM has tested the contract. UCM needs only the tested response fixtures to prepare its controls. Verify the exact artifact and record the version and workflow evidence for MAANA-AI-7 and BCO-AI-9. No app pin here. No major release is authorized. A major requires separate Operator approval naming the exact version.

**Schema recovery.** Keep migrations additive. Before the first dependent write, abort adoption and leave the compatible schema in place. After use, suspend affected writes and repair forward, preserving binding references, member ceilings and team reservations. No down migration, database rewind or recreation of financial history.

## Risks

Membership changes or racing members can double-charge or bill the wrong account.

## Required evidence

- DCM-BILL-21-T1 (backend) — Cover two teams and one user, two concurrent members taking the last credit, seat revocation, full team with funded personal wallet, individual ceiling, reversal and retries. Verify personal ledger remains unchanged. Cover unbound, ambiguous and expired packages, mismatched app, missing membership versus missing seat, parallel claims and renewal during settlement. An earlier-expiring funded seat on another team cannot pay. Include the combined compatibility checks for the release and retain legacy consumer coverage. Test upgrade from the preceding schema, pre-write abort and forward correction with populated binding references, member ceilings and team reservations. Restore regression under BCO-UI-35. Replay a prior team binding after a rebind. Deny new reservations against the stale package. Settle existing operations only against their original payer. Verify compatibility with both the DCM-PRIV-13 and DCM-PRIV-14 baselines and consumers without managed modes. No billing operation may alter an app masking decision. Check that an exhausted team triggers no purchase, even when personal purchased credit survives cancellation. A new team contract cannot import personal or other-app balances. Simulate concurrent central delivery, delayed renewal, wrong-team confirmation and refund after seat reassignment. Verify exactly one matching team effect and no personal debit.

Use synthetic actors and fixtures. Cover applicable permission and security tests, denial paths and the affected inventories. No real payments, prompts, credentials or personal records in evidence.

## B. Implementation map

- Existing scope: `src/django_core_micha/billing/services.py`, `src/django_core_micha/billing/models.py`, `src/django_core_micha/billing/views.py`, `docs/design/billing.md`.
- Evidence locations: `src/django_core_micha/billing/tests/test_domain.py`, `src/django_core_micha/billing/tests/test_postgres_billing_locks.py`, `src/django_core_micha/billing/tests/test_me_details.py`.
- Environment: DCM test interpreter and existing database fixtures. PostgreSQL for concurrency.
- Release files: `pyproject.toml`, `CHANGELOG.md`.
- Schema and migration tests: `src/django_core_micha/billing/migrations/`, `src/django_core_micha/billing/tests/test_billing_migrations.py`.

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

2026-12-13 — Operator decision in the BCO planning chat (“Stripe zentral über BCO”): BCO alone handles Stripe for participating apps. DCM handles app authorization and local fulfillment. This amendment supersedes earlier direct payment assumptions. Gate #1 pending for the revised scope. Planning only, no new implementation, deployment or live payment approval.

2026-12-13 — Operator decision in the BCO planning chat (“Gut, bitte alles so anpassen”): split local subscription protection into DCM-PRIV-14 after BILL-18, with separate chat and completion permissions for every app. Central selection stays in CHAT-38/39. This planning amendment supersedes conflicting release and scope notes. No new handover, activation or promotion approval.

2026-12-13 — Operator amendment in the BCO planning chat. Operator decisions 5A and 5B and explicit approval of the simplified billing scope. Purchased tokens survive cancellation in the original app. No automatic top-up. Follow the pilot limits in Part A and bigler-consult/WORK_ORDERS.md. Planning only. No new implementation, handover or promotion approval.

2026-12-13 — Operator amendment in the BCO planning chat. DCM-PRIV-13 must be published and installable first. DCM and BCO billing may then proceed alongside all nine app reviews. No app rollout gates billing development. Planning only. No new implementation, handover or promotion approval.

Gate #1 approved by the operator 2026-12-12 (BCO planning chat, explicit reply approving the 23 pilot WOs, excluding Gemini and sciCORE). This approval covers DCM-BILL-21 at 8aef356.

The operator deferred implementation. Keep this WO planned and wait for an explicit start instruction. All prerequisites and later gates remain in effect.

Gate #1 approved by the operator 2026-12-14 (BCO Expertenchat: "Gate #1 für CHAT-38, CHAT-39 und BILL-21 freigeben"). It covers the revised scope of the 2026-12-13 amendments recorded above and ends the deferral; implementation may start. Order in this repo: DCM-CHAT-38, then DCM-CHAT-39, then DCM-BILL-21, which owns the pilot release. Release, major version and promotion gates stay in effect.

2026-12-14 — Operator handover (DCM-BILL-21 implementation request in this thread) authorizes landing implementation only. DCM-BILL-21-T1 includes the new team contract and delivery tests. Hold PyPI for UCM-BILL-13 contract tests. No major or consumer pin.

2026-12-14 — Operator exception in this thread after two blocked zero-exit worker runs. Direct Orchestrator implementation authorized with all reviews and tests retained.

2026-12-14 — Operator release (follow-up in the DCM-BILL-21 thread after UCM-BILL-13 landed at a8ed4d6). Run the combined checks, publish the DCM minor to PyPI and verify the artifact. This ends the publication hold. No major, npm release or consumer pin.

## Completion


<!-- acceptance:begin -->
Acceptance (local-stack, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| DCM-BILL-21-T1 | T | pass | 2026-12-14 18:23 | .claude/scratch/acceptance-DCM-BILL-21 @3e7757e+809ad331; scope backend, 97 tests; wall 11.36s; reported test time 9.33s; files/classes: src.django_core_micha.billing.tests.test_domain 9.33s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup; wall 22.32s; reported test time 8.96s; files/classes: src.django_core_micha.billing.tests.test_postgres_billing_locks 8.96s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup; wall 31.30s; reported test time 6.70s; files/classes: src.django_core_micha.billing.tests.test_me_details 6.70s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup; wall 45.52s; reported test time 11.97s; files/classes: src.django_core_micha.billing.tests.test_billing_migrations 11.97s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup; wall 56.47s; reported test time 8.80s; files/classes: src.django_core_micha.billing.tests.test_payment_delivery 8.80s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup; wall 68.37s; reported test time 9.56s; files/classes: src.django_core_micha.billing.tests.test_team_billing 9.56s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup; wall 79.60s; reported test time 9.12s; files/classes: src.django_core_micha.billing.tests.test_payment_delivery_team 9.12s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
<!-- acceptance:end -->
**Current phase.** Implement and test the DCM contract with synthetic fixtures before BCO and Maana runtime integration. DCM defines the trusted app interface described above. The team UUID identifies the beneficiary independently of the payer. Hold the version bump and publication until UCM-BILL-13 has tested the contract. No consumer pin.

Landing self-check. Delta attempt 1 verified against the current repository before final documentation selection. The amendment selector requires the phase note and Part B corrections here in Completion. Moving those notes and adding the operator source changed the review envelope fingerprint, so the later envelope recheck refused. The original approved scope is unchanged. The complete selected landing patch and the reviewed delta patch match byte for byte (SHA-256 dae2ae44cf5643616db2659eaff0427c189af5c8a8150a97ddac618a5606e9b1). Only this WO document changed after verification.

Part B corrections at dispatch

- Central payment contract v1 under src/django_core_micha/billing/: published_checkout.py, payment_delivery.py, payment_delivery_refunds.py, fulfilment_core.py, tests/test_payment_delivery.py. The existing team beneficiary uses the payer ID. No app integration exists yet.
- Metering: metering.py, metering_settlement.py, effective.py. Synthetic DCM responses precede UCM and BCO integration (bigler-consult/WORK_ORDERS.md, phase 2b).

Implementation landed separately from release. The Orchestrator (Codex, operator-authorized direct implementation including fixes) authored the change after two codex/gpt-6.1-terra medium runs returned BLOCKED without edits, first on contract definition and then on the breadth of the coordinated change. The worker selector skipped Claude writing because CLI hooks were unverified. No foreign paths. Part B: errors: the Orchestrator found missing central checkout, delivery and metering files, added them to the map and extended T1 with team test modules.

review: lenses: envelope codex/gpt-6.1-terra; regression codex/gpt-6.1-terra; duplication codex/gpt-6-luna; tests codex/gpt-6.1-terra; sec_review codex/gpt-6.1-terra · R1 6 raised, 4 accepted · R2 7 distinct raised, 5 accepted · R2 delta regression and sec_review codex/gpt-6.1-terra 1 raised, 0 accepted · worst accepted: blocker

R1 addressed unbound legacy packages in managed mode, retry identity, simultaneous member limits and early renewals. The two proposed legacy fallbacks when the resolver is configured would expose a different team or permit checkout without team authority. Legacy consumers without the resolver remain covered.

R2 treated the duplicate retry authorization finding as a blocker. Live reservations recheck the seat, term and app authority. Trusted jobs retry settlement on the recorded payer. The delta also retains member identity without a deletion constraint and covers cross-member retries, prior-term refunds and historic packages. BCO-UI-35 restores the BCO staging database, not the consumer's local database. Local binding history and paid delivery sequences survive that restore and stale replays are tested. Rewinding the consumer ledger is expressly excluded. The member ceiling is the individual's remaining allowance in team context. The personal wallet remains separate and is never shown as a team funding option. No open carried findings. The delta reviewer assumed an existing installation of 0020, which is a new unpublished migration in this patch. Both supported upgrade paths passed.

Security and exposure check by the Orchestrator covered the trusted request resolver, seat administration, payer and environment match, checkout idempotency, grant isolation, locking, refunds, stale versions and denial responses. No new public route, consumer, dependency or masking policy. The executable UCM fixture is tests/test_team_billing.py::test_context_only_response_and_limits under billing. See docs/design/billing.md for the server contract.

PostgreSQL evidence on 3e7757e+809ad331 with the DCM test environment first on PATH. Ran `python -I "C:/Users/Micha Bigler/Documents/webapps/.claude/scripts/tests.py" --repo django-core-micha --wo DCM-BILL-21 --scope backend --select src/django_core_micha/billing/tests --select src/django_core_micha/assistant/tests/test_chat_masking_modes.py --select src/django_core_micha/assistant/tests/test_mcp_masking_modes.py --select src/django_core_micha/assistant/tests/test_completion.py` (844 passed, zero skipped), and `python -I "C:/Users/Micha Bigler/Documents/webapps/.claude/scripts/acceptance.py" --repo django-core-micha --wo DCM-BILL-21 --ids DCM-BILL-21-T1` (97 passed). Initial fixture failures used an invalid zero output bound, corrected before final evidence.

The implementation landing kept 3.71.0 unchanged. UCM-BILL-13 subsequently tested the contract and landed at a8ed4d6.

### Pilot release

Round 3 is for the explicit operator release of the new version and accumulated changelog. Reviewed the changes since 57a7656 (3.71.0) across billing, ai_policy and assistant, including BILL-19/20/21 and CHAT-38/39/42. No dependency, workflow or consumer change. PyPI baseline 3.71.0 matched the corresponding Git sources in both archives. The consumer contract is unchanged since c6f64d2.

Combined checks before bump on DCM f90fbb0 and UCM d893571 (register 3cbbb62). The full UCM run found five inline styles in team billing and chat. The owning UCM session fixed the styles and recorded the full frontend pass (1655, zero skipped) and T2 (58) in UCM-BILL-13. DCM Orchestrator repeated the two frontend selections recorded in that WO, excluding its register flag (36 chat/account files and 30 billing files, 328 and 238 passed). Repeated the DCM team and payment compatibility selection (22 passed). The DCM test environment was first on PATH. Full DCM gate via tests.py --repo django-core-micha --wo DCM-BILL-21 --scope backend --full shared-core passed on f90fbb0+da39a3ee with 3585 cases, zero failures and three skips (Windows symlinks, allauth reader variant, real Docker disposal proof). Synthetic coverage includes independent subscription grants, managed selection, masking, fractional CHF, fixed EUR, duplicate effects, lost acknowledgements, refund ordering, project payer isolation, central mode without direct Stripe, team exhaustion and legacy opt-out. No real payments.

Release review: codex/gpt-6.1-terra · lenses: envelope, regression, tests, sec_review, duplication (codex/gpt-6-luna) · R1 6/4 · R2 7/5 + delta regression/security 1/0 · R3 explicit operator release 0/0 · 14 raised · 9 accepted · worst accepted: blocker (fixed). R3 independently inspected the release diff. No findings. The Orchestrator verified the release changes are limited to metadata, notes and the WO. The existing workflow publishes on a main version increase.

### Verified release for MAANA-AI-7 and BCO-AI-9

Published [django-core-micha 3.72.0](https://pypi.org/project/django-core-micha/3.72.0/#files) on 2026-12-14. Implementation c6f64d2, release 516c67f5661962626f8ac15d5157cc54afc085b6, workflow head 008363d72a796eabbeb391e677566b50057486bb. [Publish workflow 49364178765](https://github.com/bigler-webapps/django-core-micha/actions/runs/49364178765) succeeded. Job 151919164068 ran 3582 passed and 3 skipped, then built and uploaded both artifacts. The existing token-based workflow skipped attestations (tracked separately under DCM-SEC-10). The watch connection dropped once and reattached to the same run. No redispatch.

| PyPI file | SHA-256 matched workflow and registry |
| --- | --- |
| django_core_micha-3.72.0-py3-none-any.whl | `d6ac06bce85ac4c6a1719495f6d58b32b7d4bd931aa5eab68f1888e97fcec28f` |
| django_core_micha-3.72.0.tar.gz | `621b21018ab02203a495a62619d2afa4432f58c675538e78d4ee65f07aa742e8` |

Downloaded both non-yanked artifacts from PyPI. Verified the hashes, distribution metadata and 336 tracked Python files under billing, ai_policy and assistant in each archive against 516c67f. Installed the exact wheel in a fresh Python 3.14.4 environment using `python -I -m pip --isolated install --disable-pip-version-check --no-cache-dir --index-url https://pypi.org/simple django-core-micha==3.72.0`. Verified the pip report hash, installed version and locations of the team billing module, migration 0020, policy access and group chat selection. `python -I -m pip --isolated check` found no broken requirements.

Final self-check covers this evidence and the register only. UCM-BILL-13 owns the separate npm release. No consumer manifest, lockfile or production configuration changed.
