# DCM-CHAT-38 — Group-aware policy resolution and compatibility

# A. Envelope

## Goal and expected outcome

Constrain available models and dispatch to the intersection of global, app, group and workload eligibility. Apply mandatory protection before sending any content.

Consume the trusted effective group from DCM-BILL-20 on each operation for participating apps. The app attests identity and scope. Never recompute the billing group in chat. Preserve existing authenticated policy resolution for legacy apps without billing. Retain app-specific acknowledgements and reject scope swaps, unknown grants and stale or incompatible revisions. No group payload supplied by the client can grant access. Preserve the earlier policy for legacy apps only when it cannot widen access. Report capability before publication. Keep provider and model rights independent from the price of a plan. A feature entitlement alone never selects a provider.

### Source-aware selection contract

For managed chat, each public entry has an opaque server-issued selection ID, policy revision and safe route label. Resolve the ID against the authenticated app, actor, project, effective group, revision, provider, family and exact funding route. The ID is a lookup key, never an authorization grant. Send only the issued ID, revision and permitted effort with the normal chat request. Keep private source IDs and credentials server-side.

An eligible Operator can see “Sonnet · Claude-Abo” and “Sonnet · Anthropic API” simultaneously when both are allowed. Only a deliberate choice of the API entry can switch a subscription chat to paid usage. A fresh chat may start with its applicable default. Bind an existing turn and retry to the original choice. When the route, context or revision changes, reject stale, ambiguous or forged IDs before dispatch. Refresh the choices and require explicit reselection. Never substitute another entry by family, list order or default. Legacy provider:family input is valid only on the legacy single-route contract. Consumers unable to distinguish funding routes cannot receive dual-route policies.

**Restore contract (BCO-UI-35).** For app policies, preserve the latest accepted value per scope across a BCO staging restore. Reject lower revisions and conflicting equal versions. Identical replays are idempotent. Never mint a replacement for a missing production revision.

**Managed masking after DCM-PRIV-13.** Apply DCM-PRIV-13 per app, trusted group and exact funding route. Standard (default) preserves mandatory direct replacements and detector text. Context additionally detects every other eligible outbound text field, including new ones, except app exclusions. The app owns these rules. No Operator bypass, client override or silent downgrade. DCM-PRIV-14 adds local Claude CLI protection. Match capabilities separately by workload, route and mode. Deny subscription grants without explicit verified CLI support for that workload. A single global ready flag or a chat grant cannot enable completion. This order binds its trusted mode to selection, dispatch, retries and replay. Preserve legacy and PRIV-12 on upgrade. Report verified app, environment, workload, route and supported modes before BCO publication. A profile receipt alone proves no enforcement. Reject unknown or unsupported modes, stale capabilities and incompatible selections before sending. Keep technical profile revisions separate. Never send fields or exclusions to BCO. DCM-CHAT-39 binds managed subscription choices to PRIV-14.

## Scope + non-goals

- Target: django-core-micha on main. Changes to linked repositories belong to their own orders.
- Existing capabilities: DCM already resolves managed policy revisions and exposes assistant drivers. UCM consumes the public catalogue and selection contract.
- Non-goals: No credentials in public model lists, new login groups, global operator flag, billing or provider activation. Preserve routine and extraction behavior.
- Carried: none

## Tier and prerequisites

Tier 3 · Effort: 7/10 · shared core.

Version the consumer contract together with BCO-AI-1. Release before requiring it in MAANA-AI-7. Require capability reporting before publishing any restrictive revision.

**Release role.** Contributor to the pilot release owned by DCM-BILL-21. No version bump, separate publish or consumer pin in this order. No major release is authorized. A major requires separate Operator approval naming the exact version.

## Risks

An older consumer might ignore group restrictions. An acknowledged policy must match actual enforcement.

## Required evidence

- DCM-CHAT-38-T1 (backend) — Cover narrowing and revoked access at dispatch, forged client role, older consumer fixture, mixed revisions, replay, opt-out and independent masking. Assert group lists and actual driver choice agree. Exercise two Sonnet entries with different funding, a valid explicit paid selection, a legacy ambiguous key, expiration between selection and send, project change, retry and revoked subscription. Count zero paid dispatches for every rejected choice. Preserve the existing DCM rejection of lower revisions as required by BCO-UI-35. Start with 15000006, reject 15000005 and 1, and verify a higher reconciled delivery and its acknowledgement after the app policy cutover. Restore regression under BCO-UI-35. Reject a delayed policy after a newer selection has been served. Never issue a selection ID for a superseded revision.

- DCM-CHAT-38-T1 also covers both masking contracts in the managed-policy tests. Use the same actor, grant, workload and policy with the setting omitted, explicit `legacy` and `field_selection`. Assert the effective profile, selection eligibility and actual dispatch agree. Exercise an ordinary workload with empty selection and a required protected workload. Profile revocation, incompatibility, invalid contract and attempts to override the contract from the client must never grant a protected dispatch. Prove masking publication and model policy revisions remain independent. Reuse the DCM-PRIV-12 chat fixtures for regression coverage. Add adopted Standard and Context on the same synthetic payload. Capture actual provider and detector inputs, prove new versus excluded siblings, mandatory text under Standard, route isolation, forged mode refusal, support loss before retry and no unsafe calls. Include a consumer with PRIV-13 only and one with PRIV-14 supporting only subscription chat. Neither can receive subscription completion.

Use synthetic actors and fixtures. Cover applicable permission and security tests, denial paths and the affected inventories. No real payments, prompts, credentials or personal records in evidence.

## B. Implementation map

- Contract and existing regression fixtures in `src/django_core_micha/assistant/masking_contract.py`, `src/django_core_micha/assistant/masking_selected.py` and `src/django_core_micha/assistant/tests/test_chat_field_selection.py`.

- Existing scope: `src/django_core_micha/ai_policy/policy.py`, `src/django_core_micha/ai_policy/resolver.py`, `src/django_core_micha/ai_policy/transport.py`, `src/django_core_micha/ai_policy/masking.py`, `src/django_core_micha/assistant/catalogue.py`, `src/django_core_micha/assistant/consumers.py`.
- Evidence locations: `src/django_core_micha/assistant/tests/test_managed_policy.py`, `tests/test_policy_independent_masking.py`.
- Environment: DCM test interpreter and existing database fixtures. PostgreSQL for concurrency.
- Legacy delivery checks: `tests/test_ai_policy.py`.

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

2026-12-13 — Operator decision in the BCO planning chat (“Gut, bitte alles so anpassen”): split local subscription protection into DCM-PRIV-14 after BILL-18, with separate chat and completion permissions for every app. Central selection stays in CHAT-38/39. This planning amendment supersedes conflicting release and scope notes. No new handover, activation or promotion approval.

2026-12-13 — Operator amendment in the BCO planning chat. Use app-owned Standard opt-in and Context opt-out after the standalone DCM-PRIV-13 release. Existing provider holds remain. Planning only. No new implementation, handover or promotion approval.

Gate #1 approved by the operator 2026-12-12 (BCO planning chat, explicit reply approving the 23 pilot WOs, excluding Gemini and sciCORE). This approval covers DCM-CHAT-38 at 8aef356.

The operator deferred implementation. Keep this WO planned and wait for an explicit start instruction. All prerequisites and later gates remain in effect.

2026-12-12 — Operator requested coverage following the DCM-PRIV-12 completion report. The central AI and billing roadmap in `bigler-consult/WORK_ORDERS.md` requires both contracts where profiles are used. T1 now names the compatibility cases. DCM-PRIV-12 landed at fd590db9. The existing start instruction requirement and release order remain in force.

Gate #1 approved by the operator 2026-12-14 (BCO Expertenchat: "Gate #1 für CHAT-38, CHAT-39 und BILL-21 freigeben"). It covers the revised scope of the 2026-12-13 amendments recorded above and ends the deferral; implementation may start. Order in this repo: DCM-CHAT-38, then DCM-CHAT-39, then DCM-BILL-21, which owns the pilot release. Release, major version and promotion gates stay in effect.

## Completion


<!-- acceptance:begin -->
Acceptance (local-stack, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| DCM-CHAT-38-T1 | T | pass | 2026-12-14 17:20 | .claude/scratch/acceptance-DCM-CHAT-38 @c523067+f2c1fd4d; scope backend, 163 tests; wall 18.31s; reported test time 14.37s; files/classes: src.django_core_micha.assistant.tests.test_managed_policy 14.37s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup; wall 43.16s; reported test time 20.08s; files/classes: src.django_core_micha.assistant.tests.test_chat_masking_modes 20.08s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup; wall 64.07s; reported test time 14.12s; files/classes: src.django_core_micha.assistant.tests.test_chat_field_selection 14.12s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup; wall 76.08s; reported test time 8.32s; files/classes: tests.test_policy_independent_masking 8.32s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup; wall 87.14s; reported test time 8.36s; files/classes: tests.test_ai_policy 8.36s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup; wall 89.89s; reported test time 0.16s; files/classes: tests.test_masking_field_selection 0.16s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup; wall 100.32s; reported test time 7.00s; files/classes: src.django_core_micha.assistant.tests.test_chat_selection_boundaries 7.00s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
<!-- acceptance:end -->
2026-12-14. Persisted BCO Access v1 and bound chat and turn selections to the current trusted scope, revision, funding route and protection. Two additive migrations. DCM exposes scoped technical capability locally for later BCO consumption. No activation, release or pins.

Part B: errors: Orchestrator found missing producer reference (BCO-AI-1 docs/api-contract.md, current draft), billing/effective.py, models, migrations, views, turns and completion integration. The mapping understated the dispatch surface. The worker stopped before edits until the contract and additive storage scope were clarified.

RAN: codex/gpt-6.1-terra effort medium level medium
STEP-DOWN: implementation -> level medium: codex/gpt-6.1-terra effort medium
RAN: codex/gpt-6.1-terra effort high level high
STEP-DOWN: implementation -> level high: codex/gpt-6.1-terra effort high
STEP-DOWN: fix_defect -> level high: codex/gpt-6.1-terra effort high
Raised effort and split dispatch for coupled authorization, migration, masking and retry risks. Claude writing roles skipped for unverified hooks. No provider fallback. All reported open paths were this order's edits.

Two independent rounds. codex/gpt-6.1-terra ran envelope, regression, tests and sec_review, codex/gpt-6-luna ran duplication. 16 raised, 11 accepted after deduplication, worst accepted defect. Both rounds' system-text objection conflicts with the explicit PRIV-14 trusted system exemption in test_context_completion_refuses_a_plain_text_prompt_and_accepts_a_declared_one. Access v1 requires a valid group standard and a nonempty legacy intersection, so empty grants remain invalid. Security and duplication clear. Fixed workload selection, scoped CLI availability and coverage for actor, subscription, REST, socket and completion paths. One repeated long-chat limitation in carried.md. A chat ID cannot authorize a summary completion.

Orchestrator checked scope, public fields, credential handling, group grants, stale selections and denial paths. Corrected the migration app label and limited credentialless CLI to the granted path before closing review. Small closing corrections inspected against that review moved the existing active import before its conditional and extended the CLI and repair assertions to cover missing grants and extraction. No grant checks changed after review. Affected tests.py gate passed across c523067+c9a3ef10 and c523067+f2fa4d68 including assistant, security, WebSocket inventories and permission tests. Final affected rerun 79 green. T1 rerun passed as recorded above.
