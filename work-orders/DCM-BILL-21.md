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

## Completion

No implementation or acceptance evidence yet.
