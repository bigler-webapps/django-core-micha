# DCM-CHAT-39 — Restricted subscription models and protection profiles

# A. Envelope

## Goal and expected outcome

Resolve the Operator subscription default and explicit model subset independently of paid API choices. Apply the managed BCO-AI-2 grants independently for chat and one-shot completion. The common CLI protection and independent local workload permissions ship earlier in DCM-PRIV-14. This order binds managed selection to that capability.

Require server-confirmed Operator ownership of an eligible personal workspace on every request. A completion has its own grant and scope even without a chat. Neither grant implies the other. No team, delegated, customer or unattended access. Resolve only models approved for the app, workload and subscription. Refuse unavailable or exhausted routes without paid fallback, extra spend or a wallet debit. Hide private route details from other actors.

### Source-aware selection contract

For managed chat, each public entry has an opaque server-issued selection ID, policy revision and safe route label. Resolve the ID against the authenticated app, actor, project, effective group, revision, provider, family and exact funding route. The ID is a lookup key, never an authorization grant. Send only the issued ID, revision and permitted effort with the normal chat request. Keep private source IDs and credentials server-side.

An eligible Operator can see “Sonnet · Claude-Abo” and “Sonnet · Anthropic API” simultaneously when both are allowed. Only a deliberate choice of the API entry can switch a subscription chat to paid usage. A fresh chat may start with its applicable default. Bind an existing turn and retry to the original choice. When the route, context or revision changes, reject stale, ambiguous or forged IDs before dispatch. Refresh the choices and require explicit reselection. Never substitute another entry by family, list order or default. Legacy provider:family input is valid only on the legacy single-route contract. Consumers unable to distinguish funding routes cannot receive dual-route policies.

**Restore contract (BCO-UI-35).** For subscription grants and selection IDs, preserve the latest accepted value per scope across a BCO staging restore. Reject lower revisions and conflicting equal versions. Identical replays are idempotent. Never mint a replacement for a missing production revision.

**Subscription boundary.** Use DCM-PRIV-14 on top of DCM-PRIV-13 per app, trusted group and exact funding route. Standard (default) preserves mandatory direct replacements and detector text. Context additionally detects every other eligible outbound text field, including new ones, except app exclusions. The app owns these rules. No Operator bypass, client override or silent downgrade. Use the mode resolved by DCM-CHAT-38 for Claude-Abo independently of Anthropic API. Preserve the legacy and PRIV-12 contracts, the PRIV-14 disclosure checks and the ban on paid fallback.

**Summaries and titles of group-bound chats (carried from DCM-CHAT-38, amendment 2026-12-14).** A chat bound to a group selection under DCM-CHAT-38 is summarized automatically when its context crosses the configured limit, like any other chat. The summary uses a completion selection that the same group, funding route and masking mode authorize for the completion workload, revalidated at dispatch with the policy revision, never the chat's own chat-workload grant and never an ordinary route substituted for a private or subscription one. The generated title of DCM-CHAT-42 uses the same authorized completion selection. When no such selection exists, the chat stays usable: the summary is skipped as today and the title keeps the shortened first question; a long chat then reaches the context limit with the existing limit notice, not with a provider error.

## Scope + non-goals

- Target: django-core-micha on main. Changes to linked repositories belong to their own orders.
- Existing capabilities: DCM already resolves managed policy revisions and exposes assistant drivers. UCM consumes the public catalogue and selection contract.
- Non-goals: No CLI installation, extra usage, live subscription login, credentials or changes to paid defaults. Preserve disabled and inapplicable ordinary routing.
- Carried: b5918c10 (DCM-CHAT-38)

## Tier and prerequisites

Tier 3 · Effort: 6/10 · shared core.

Build on DCM-CHAT-27, verified DCM-PRIV-14 and DCM-CHAT-38. Coordinate BCO-AI-2 and UCM-CHAT-33. MAANA-AI-3 and MAANA-AI-7 constrain Maana activation only.

**Release role.** Contributor to the pilot release owned by DCM-BILL-21. No version bump, separate publish or consumer pin in this order. No major release is authorized. A major requires separate Operator approval naming the exact version.

## Risks

A stale explicit selection could switch to a paid source or expose private content.

## Required evidence

- DCM-CHAT-39-T1 (backend) — Use a fake driver to test revoked eligibility, invalid model, protected content, unsupported CLI model, timeout and exhaustion. Confirm no paid calls after an eligible failure and no subscription costs posted to personal credit. DCM-CHAT-38 owns the common selection matrix. Test subscription-only profile enforcement at the driver boundary and zero paid retries after exhaustion or revocation. Restore regression under BCO-UI-35. Replay a stale subscription grant after restore. Keep a revoked selection invalid and make zero provider calls.

- DCM-CHAT-39-T1 also verifies managed chat-only, completion-only, both and neither for two apps with the same model. Verify that older consumers receive no unsupported grant. Treat legacy and `field_selection` as compatibility cases only. Under `modes`, prove independent selection of Standard and Context for paid API, subscription chat and subscription completion at the final fake driver. Revoke a single grant or change its revision before retry. Verify the other workload is unchanged and no rejected request reaches either provider. Reuse the PRIV-14 disclosure matrix.

- DCM-CHAT-39-T2 (backend) — Group-bound chat crossing the summary limit: summarized through the group-authorized completion selection at the fake driver, billed with purpose `summary`; the generated title uses the same selection. Without an authorized completion selection, or after its revocation or a policy revision change: no summary and no title call, shortened title kept, no provider error; no substitution of an ordinary route for a private or subscription one. Extend `tests/test_operator_route_recheck_and_summary.py`; new `src/django_core_micha/assistant/tests/test_group_chat_summary.py`.

Use synthetic actors and fixtures. Cover applicable permission and security tests, denial paths and the affected inventories. No real payments, prompts, credentials or personal records in evidence.

## B. Implementation map

- Contract and existing regression fixtures in `src/django_core_micha/assistant/masking_contract.py`, `src/django_core_micha/assistant/masking_selected.py` and `src/django_core_micha/assistant/tests/test_chat_selection_boundaries.py`.

- Existing scope: `src/django_core_micha/ai_policy/policy.py`, `src/django_core_micha/ai_policy/resolver.py`, `src/django_core_micha/ai_policy/transport.py`, `src/django_core_micha/assistant/drivers/claude_cli.py`, `src/django_core_micha/assistant/operator_route.py`, `src/django_core_micha/assistant/catalogue.py`, `src/django_core_micha/assistant/consumers.py`, `src/django_core_micha/assistant/turns.py`.
- Evidence locations: `src/django_core_micha/assistant/tests/test_managed_policy.py`, `src/django_core_micha/assistant/tests/test_cli_bridge_answer.py`, `tests/test_operator_route_dispatch.py`, `tests/test_operator_route_recheck_and_summary.py`, `tests/test_policy_operator_route_v2.py`.
- Group-chat summary and title: `src/django_core_micha/assistant/turns.py:321` (summary trigger), `:360` (summary route), `src/django_core_micha/assistant/group_chat_selection.py:21`, `:77`, `src/django_core_micha/assistant/title.py` (`_route`).
- Environment: DCM test interpreter and existing database fixtures. PostgreSQL for concurrency.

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

Gate #1 approved by the operator 2026-12-12 (BCO planning chat, explicit reply approving the 23 pilot WOs, excluding Gemini and sciCORE). This approval covers DCM-CHAT-39 at 8aef356.

The operator deferred implementation. Keep this WO planned and wait for an explicit start instruction. All prerequisites and later gates remain in effect.

2026-12-12 — Operator requested coverage following the DCM-PRIV-12 completion report. The central AI and billing roadmap in `bigler-consult/WORK_ORDERS.md` requires both contracts where profiles are used. T1 now names the compatibility cases. DCM-PRIV-12 landed at fd590db9. The existing start instruction requirement and release order remain in force.

Gate #1 approved by the operator 2026-12-14 (BCO Expertenchat: "Gate #1 für CHAT-38, CHAT-39 und BILL-21 freigeben"). It covers the revised scope of the 2026-12-13 amendments recorded above and ends the deferral; implementation may start. Order in this repo: DCM-CHAT-38, then DCM-CHAT-39, then DCM-BILL-21, which owns the pilot release. Release, major version and promotion gates stay in effect.

2026-12-14 — Operator decision in the BCO Expertenchat after the DCM-CHAT-38 acceptance ("Ja, in CHAT-39"): the carried finding b5918c10 (group-bound chats are not summarized) joins this WO, together with the generated title for those chats. Gate #1 approved by the operator for this amended scope in the same message.

## Completion

The backend affected gate passed (949 tracked results across c8b30fa+a23d42f7 and c8b30fa+a247a398). The final run had 944 passes, one skip and a socket-abort warning in the CLI deadline test. Earlier setup collisions cleared on serial execution. Both acceptance criteria passed in the shared 162-test batch. The round 2 delta matched the final code and test diff.

Commands from the workspace root with django-core-micha/.venv-test/Scripts first on PATH

```text
python -I "C:/Users/Micha Bigler/Documents/webapps/.claude/scripts/tests.py" --repo django-core-micha --scope backend --wo DCM-CHAT-39 --select src/django_core_micha/assistant/tests --select tests/test_ai_policy.py --select tests/test_ai_policy_transport.py --select tests/test_policy_independent_masking.py --select tests/test_policy_operator_route_v2.py --select tests/test_operator_policy_ack_binding.py --select tests/test_operator_policy_regressions.py --select tests/test_operator_route_dispatch.py --select tests/test_operator_route_recheck_and_summary.py --select tests/test_security_abuse_bounds.py --select tests/test_ws_permissions.py --select tests/test_assistant_masking.py --select src/django_core_micha/messaging/tests/test_ws_inventory.py --select src/django_core_micha/notifications/tests/test_ws_inventory.py
python -I "C:/Users/Micha Bigler/Documents/webapps/.claude/scripts/acceptance.py" --repo django-core-micha --wo DCM-CHAT-39
```


<!-- acceptance:begin -->
Acceptance (local-stack, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| DCM-CHAT-39-T1 | T | pass | 2026-12-14 17:54 | .claude/scratch/acceptance-DCM-CHAT-39 @c8b30fa+ff7f0ab5; scope backend, 162 tests, batched x2; shared batch wall 35.90s; reported test time 33.07s; files/classes: src.django_core_micha.assistant.tests.test_chat_field_selection 1.55s, src.django_core_micha.assistant.tests.test_chat_masking_modes 4.34s, src.django_core_micha.assistant.tests.test_chat_selection_boundaries 1.07s, src.django_core_micha.assistant.tests.test_cli_bridge_answer 1.90s, src.django_core_micha.assistant.tests.test_completion 0.17s, src.django_core_micha.assistant.tests.test_generated_title 8.29s, src.django_core_micha.assistant.tests.test_group_chat_summary 0.85s, src.django_core_micha.assistant.tests.test_managed_policy 9.38s, tests.test_operator_route_dispatch 2.39s, tests.test_operator_route_recheck_and_summary 2.88s, tests.test_policy_operator_route_v2 0.25s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-CHAT-39-T2 | T | pass | 2026-12-14 17:54 | .claude/scratch/acceptance-DCM-CHAT-39 @c8b30fa+ff7f0ab5; scope backend, 52 tests, batched x2; shared batch wall 35.90s; reported test time 33.07s; files/classes: src.django_core_micha.assistant.tests.test_chat_field_selection 1.55s, src.django_core_micha.assistant.tests.test_chat_masking_modes 4.34s, src.django_core_micha.assistant.tests.test_chat_selection_boundaries 1.07s, src.django_core_micha.assistant.tests.test_cli_bridge_answer 1.90s, src.django_core_micha.assistant.tests.test_completion 0.17s, src.django_core_micha.assistant.tests.test_generated_title 8.29s, src.django_core_micha.assistant.tests.test_group_chat_summary 0.85s, src.django_core_micha.assistant.tests.test_managed_policy 9.38s, tests.test_operator_route_dispatch 2.39s, tests.test_operator_route_recheck_and_summary 2.88s, tests.test_policy_operator_route_v2 0.25s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
<!-- acceptance:end -->
2026-12-14. Access v2 keeps the v1 group structure. Only operator.claude_subscription may carry a map with chat and completion. Each is false or has source_id, model_id and mode. Chat also requires allowed containing its default. Completion permits only its selected model. The enclosing production revision protects both. The consumer retains the last accepted revision across upstream restores.

BCO-AI-2 must gate delivery on support. Local CLI catalogue rows identify the exact source and model. For models absent from the API catalogue use subscription_family or the source's model_families map. Apps must attest ownership for the unsaved chat at creation and again for the persisted chat at dispatch. An unavailable Operator subscription default requires explicit selection. The API remains selectable.

Resolved b5918c10 by binding group summaries and generated titles to a separately authorized completion on the same source, mode and revision. PRIV-14 still excludes protected history. Context derived text requires DCM_ASSISTANT_PROTECTED_DERIVED_TEXT(chat, user, turn, purpose, prompt) returning an app-authorized ProtectedPayload for that prompt. No live provider, deployment, release, version or pin changes.

Part B: errors: Orchestrator and implementer identified missing ai_policy/access.py, ai_policy/group_selection.py, assistant/completion.py, subscription_route.py, derived routing and independent masking tests. BCO-AI-2 depends on this consumer contract. Its predecessor only specifies Access v1. The Orchestrator defined the opt-in v2 shape during integration.

RAN: codex/gpt-6.1-terra effort medium level medium
STEP-DOWN: implementation -> level medium: codex/gpt-6.1-terra effort medium
RAN: codex/gpt-6.1-terra effort high level high
STEP-DOWN: implementation -> level high: codex/gpt-6.1-terra effort high
STEP-DOWN: fix_defect -> level high: codex/gpt-6.1-terra effort high
STEP-DOWN: fix_blocker -> level high: codex/gpt-6.1-terra effort high

The first two runs stopped before edits. Split policy, dispatch, summary and test assignments on the same WO at high effort due to coupled grants, restore and billing risk. Integrated partial results and corrected fixture setup and staging identity. Claude writing routes skipped for unverified hooks. No provider fallback.

codex/gpt-6.1-terra · lenses: envelope, regression, tests, sec_review; duplication codex/gpt-6-luna · rounds 1+2 and regression/security delta · 11 raised · 9 accepted · worst accepted: blocker · fixed, 3 test gaps carried

Round 1 fixed derived Context declarations and three coverage findings. Round 2 fixed implicit paid selection on failed evidence and demonstrated zero driver construction on stale replay after revocation. The regression request in both rounds to reinstate an automatic paid default conflicts with the explicit funding choice requirement. Three additional non-blocking test gaps are in carried.md. The round 2 delta passed both lenses without findings. Orchestrator checked scope, public fields, app and owner binding, grants, disclosure checks, credentials and debit paths.
