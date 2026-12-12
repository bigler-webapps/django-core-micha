# DCM-PRIV-12 — Opt-in field masking and free-text detection for chat and MCP

## A. Envelope

### Goal & expected outcome

In `django-core-micha`, let each app explicitly choose which data to mask and which free-text values to submit to the private detector. For an app using the new contract, the default is unchanged data and zero detector calls. Existing apps retain their current protection on upgrade until reviewed and migrated individually.

Today MCP applies every registered category profile to every action's content and sources. The masking walk includes unknown keys and uses aliases and patterns. Protected chat input can also cause the entire context to be scanned. The HRAM discovery measurement in WM-INF-270 recorded 2.02 s for content masking and 0.40–0.45 s for citations. The exact detector input size was not measured. The acceptance target is control over disclosure and actual detector inputs, with no timing assumption.

Existing capabilities: the shared capability catalogue assigns assistant dispatch to DCM and chat presentation to UCM. DCM already provides typed replacement, local detection, batched span mapping, release checks, protected history and restricted name restoration. UCM has no role in choosing fields. The published baseline and context profiles remain authoritative for supported types and restoration.

### Scope + non-goals

**Migration contract**

- Add a server-owned, explicit way for an app to adopt field selection consistently across its assistant surfaces. Upgrading the DCM pin alone keeps the existing contract, including legacy category checks, aliases, patterns, static text, missing-profile refusals and protected input behaviour. Absence of old categories or a failed policy lookup cannot select the new contract.
- In the new contract, an empty selection is valid. No declaration means no masking, no detector call and no dependency on a masking profile merely to pass ordinary data. This includes future fields, technical keys, messages, errors, source labels and references, ordinary chat input and context. No implicit selection by name, value pattern, language, tool, category or profile. Existing limits, output shape validation and access controls still apply.
- Only trusted app code chooses the contract and field rules. Document direct adoption without any prior legacy masking configuration as well as migration of a legacy app. Include synthetic examples for empty selection, direct masking and selected free text. Explain the risk of undeclared sensitive fields and the need to inventory all paths, including copies in prompts, tools, history and sources, before adoption. Document the minimum compatible DCM version and rollback to the matching app configuration and pin.

**Two independent choices**

- Direct masking replaces the entire explicitly typed value under the applicable policy without contacting the detector, even under the context profile. Preserve authorised name pseudonyms and existing restoration restrictions. A typed field does not opt in siblings or its enclosing object.
- Detection is reserved for text explicitly identified by the app as likely to contain protected information. Only the selected text values can enter the detector request, with required separators and type metadata. Exclude keys, paths, surrounding JSON, already masked values and unrelated text. Preserve the existing span checks, deterministic safeguards within selected text, batching limits, timeouts and offset correctness. Repeated matches must be masked at every selected occurrence.
- A rule belongs to its declared surface and scope. Support the entire text of an explicitly selected message, nested paths and repeated list items. A selection for one tool, category, content path or citation must not affect an unrelated occurrence. Do not infer opt-in from similar text. Only selected fields present in the output require processing. Invalid mode, conflicting or invalid declarations, incompatible types and unreadable selected structures must never silently bypass required protection.
- Apply the same selection semantics to chat input, context, tool content and permitted sources, and to MCP results and citations. Respect the existing distinction between native structures, serialized JSON and plain strings. An opted-in message must stay protected through prompt construction, continuations, repair and replay. Context must not be scanned wholesale because the message was selected. Preserve existing source suppression and the ban on restoring names at MCP egress.
- A required release, profile, type or detection failure must stop the affected disclosure before any raw protected value reaches a provider or MCP client. Unselected and direct-only flows remain usable during detector failure. Keep authorization, consent, revocation, release rechecks, cache isolation and history integrity intact. Incompatible prior selections, modes or cached results cannot weaken current protection. No new raw content in logs or diagnostics.

**Boundaries**

- DCM backend, integration documentation, changelog and an additive minor release only. No consumer edits or pin bumps, app field decisions, removal of the legacy contract, UI, new dependencies, schema, CI, policy publication changes, detector service changes, model or hardware changes. Technical secret filtering and permission checks remain independent of this feature.
- Carried: none
- DCM-PRIV-10 findings e61657f5 (aggregate batch limit) and e201754c (legacy typed field precedence over static text) remain outside this change. Preserve both legacy behaviours. DCM-PRIV-9 restoration extensions remain separate.

### Tier and prerequisites

Tier 3, shared core and privacy-sensitive disclosure. Effort 7/10. DCM releases the contract before app adoption. Existing consumers retain their current protection until individual migration after field review. Removal of compatibility behaviour follows all migrations under separate approval.

**Onboardings already in progress**

| App | App work orders | Infrastructure work order |
| --- | --- | --- |
| spesix | SPX-AI-1, SPX-AI-3 | WM-INF-264 |
| reimbursements | RMB-AI-8 | WM-INF-265 |
| cockpit | CP-AI-1 | WM-INF-267 |

- Existing staging applies and enrolment checks proceed on their own schedule, independently of DCM-PRIV-12. Provisioning detector access does not select fields. No intermediate adoption of legacy masking is required.
- Once the DCM release is available, each of these three apps adopts the new contract directly in a separate follow-up before its own onboarding promotion. Each app reviews its actual data paths, pins a compatible release, declares its selection (possibly empty) and verifies the result on staging with production-equivalent configuration. Check which paths use DCM assistant disclosure, since central routing alone does not establish masking coverage.
- Each app's promotion depends on its own verified adoption. The apps do not wait for each other. These follow-ups remain outside DCM acceptance and do not delay the DCM release.

### Risks

An omitted field in an opted-in app can leave sensitive data visible. A silent switch on upgrade would expose existing consumers. Over-broad rules could send unrelated text to the detector. A second pass, stale cache entry or replay could undo selection or reveal originals. Test both modes against the same synthetic payloads at the actual outbound boundaries.

### Required evidence

Extend the named backend tests with synthetic values, recording fakes and assertions on final outputs. Keep the legacy assertions. No live user data, external model, detector service or staging traffic is required.

- **DCM-PRIV-12-T1 — Selection.** In the masking tests, prove zero calls and unchanged undeclared values including an email under `email`, a known name, a valid-looking IBAN, an unknown key and a newly added sibling. Prove typed-only replacement with zero calls. In mixed nested lists assert the exact detector input, repeated Unicode matches, unchanged equal text outside selected paths, and refusal of malformed rules, bad spans or failed required detection. Retain legacy alias, pattern, chunking and profile coverage.
- **DCM-PRIV-12-T2 — Chat.** Capture provider-bound requests and detector inputs for ordinary and selected input, context, tool results and permitted sources. Cover explicit empty selection, direct-only and mixed cases, unrelated context, protected replay and continuation, revoked access, invalid profile, detector outage and cache isolation across rule changes. Prove ordinary and direct-only flows remain independent of detector availability. Preserve legacy protected input, delivery and restoration tests.
- **DCM-PRIV-12-T3 — MCP.** Exercise real tools/call response bytes and recorded detector calls. A discovery-shaped action with no selected fields and fixed citations makes zero calls, including when another category uses detection. Test selected content and citations independently, nested JSON, tool isolation, plain text, malformed or duplicate-key JSON on a required path, failures without raw value exposure, no name restoration and unchanged permission checks. Prove both legacy missing-profile refusal and successful explicit empty selection without a profile.

## B. Implementation map

- Source root `src/django_core_micha/assistant/`. Existing app declarations and validation in `hooks.py`, `disclosure.py` and `mcp_actions.py`.
- Field semantics, batching and detector boundary in `masking.py`, `masking_detector.py`. Published profiles in `src/django_core_micha/ai_policy/masking.py`.
- Protected releases, names and cache in `disclosure.py`. Input, context, replay and delivery in `turns.py`, `protected_context.py`, `protected_input.py`, `protected_delivery.py`.
- Tool and provider boundaries in `drivers/base.py`. MCP output and transport in `mcp_service.py`, `mcp_protocol.py`.
- T1 test anchors in `tests/test_assistant_masking.py`, `tests/test_masking_batched_detection.py` and `tests/test_masking_static_text.py`.
- T2 anchors under the assistant source root in `tests/test_protected_provider_disclosure.py`, `tests/test_protected_input_context_and_replay.py` and `tests/test_protected_turn_flow.py`.
- T3 anchors in `tests/test_mcp_egress_structure_masking.py` and `src/django_core_micha/assistant/tests/test_mcp_disclosure.py`.
- Contracts in `docs/design/assistant-masking.md` and `docs/design/assistant-mcp.md`. Release metadata in `CHANGELOG.md` and `pyproject.toml`.
- Environment: DCM backend PostgreSQL test database from `compose.test-db.yml`, synthetic fixtures, fake detector and provider transports.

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

## C. Orchestrator only

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

### Execution and verification

- Follow `orchestrate-codex` for a Tier 3 shared-core change. Include the security and disclosure pass, independent security review and all general review lenses. No frontend scope.
- Record the affected DCM backend and security evidence for T1–T3 via `work-orders/DCM-PRIV-12.acceptance.json`. Verify the integration documentation against both modes. Include the released minor version, direct adoption instructions and the three pending app follow-ups in the completion report.
- No consumer rollouts, legacy removal or production actions in this WO.

## Completion


<!-- acceptance:begin -->
Acceptance (tests, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| DCM-PRIV-12-T1 | T | pass | 2026-12-12 17:49 | .claude/scratch/acceptance-DCM-PRIV-12 @ee84edb+f1ba9528; scope backend, 60 tests, batched x3; shared batch wall 42.48s; reported test time 38.37s; files/classes: src.django_core_micha.assistant.tests.test_chat_field_selection 2.38s, src.django_core_micha.assistant.tests.test_chat_selection_boundaries 0.26s, src.django_core_micha.assistant.tests.test_mcp_actions 6.54s, src.django_core_micha.assistant.tests.test_mcp_disclosure 6.04s, src.django_core_micha.assistant.tests.test_mcp_field_selection 5.64s, src.django_core_micha.assistant.tests.test_mcp_permissions 0.47s, src.django_core_micha.assistant.tests.test_protected_context_static 0.21s, src.django_core_micha.assistant.tests.test_protected_delivery 0.19s, src.django_core_micha.assistant.tests.test_protected_input 4.30s, src.django_core_micha.assistant.tests.test_protected_input_context_and_replay 0.74s, src.django_core_micha.assistant.tests.test_protected_provider_disclosure 1.78s, src.django_core_micha.assistant.tests.test_protected_turn_flow 0.49s, tests.test_assistant_masking 0.03s, tests.test_masking_batched_detection 0.04s, tests.test_masking_chunked_detection 1.07s, tests.test_masking_field_selection 0.06s, tests.test_masking_profiles 7.66s, tests.test_masking_static_text 0.02s, tests.test_mcp_egress_structure_masking 0.46s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-PRIV-12-T2 | T | pass | 2026-12-12 17:49 | .claude/scratch/acceptance-DCM-PRIV-12 @ee84edb+f1ba9528; scope backend, 85 tests, batched x3; shared batch wall 42.48s; reported test time 38.37s; files/classes: src.django_core_micha.assistant.tests.test_chat_field_selection 2.38s, src.django_core_micha.assistant.tests.test_chat_selection_boundaries 0.26s, src.django_core_micha.assistant.tests.test_mcp_actions 6.54s, src.django_core_micha.assistant.tests.test_mcp_disclosure 6.04s, src.django_core_micha.assistant.tests.test_mcp_field_selection 5.64s, src.django_core_micha.assistant.tests.test_mcp_permissions 0.47s, src.django_core_micha.assistant.tests.test_protected_context_static 0.21s, src.django_core_micha.assistant.tests.test_protected_delivery 0.19s, src.django_core_micha.assistant.tests.test_protected_input 4.30s, src.django_core_micha.assistant.tests.test_protected_input_context_and_replay 0.74s, src.django_core_micha.assistant.tests.test_protected_provider_disclosure 1.78s, src.django_core_micha.assistant.tests.test_protected_turn_flow 0.49s, tests.test_assistant_masking 0.03s, tests.test_masking_batched_detection 0.04s, tests.test_masking_chunked_detection 1.07s, tests.test_masking_field_selection 0.06s, tests.test_masking_profiles 7.66s, tests.test_masking_static_text 0.02s, tests.test_mcp_egress_structure_masking 0.46s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-PRIV-12-T3 | T | pass | 2026-12-12 17:49 | .claude/scratch/acceptance-DCM-PRIV-12 @ee84edb+f1ba9528; scope backend, 44 tests, batched x3; shared batch wall 42.48s; reported test time 38.37s; files/classes: src.django_core_micha.assistant.tests.test_chat_field_selection 2.38s, src.django_core_micha.assistant.tests.test_chat_selection_boundaries 0.26s, src.django_core_micha.assistant.tests.test_mcp_actions 6.54s, src.django_core_micha.assistant.tests.test_mcp_disclosure 6.04s, src.django_core_micha.assistant.tests.test_mcp_field_selection 5.64s, src.django_core_micha.assistant.tests.test_mcp_permissions 0.47s, src.django_core_micha.assistant.tests.test_protected_context_static 0.21s, src.django_core_micha.assistant.tests.test_protected_delivery 0.19s, src.django_core_micha.assistant.tests.test_protected_input 4.30s, src.django_core_micha.assistant.tests.test_protected_input_context_and_replay 0.74s, src.django_core_micha.assistant.tests.test_protected_provider_disclosure 1.78s, src.django_core_micha.assistant.tests.test_protected_turn_flow 0.49s, tests.test_assistant_masking 0.03s, tests.test_masking_batched_detection 0.04s, tests.test_masking_chunked_detection 1.07s, tests.test_masking_field_selection 0.06s, tests.test_masking_profiles 7.66s, tests.test_masking_static_text 0.02s, tests.test_mcp_egress_structure_masking 0.46s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
<!-- acceptance:end -->
Released as 3.69.0 (additive minor). Registry baseline checked first: PyPI and `pyproject.toml` were both 3.68.0; the only change on `main` since the 3.68.0 bump was a test-only file, no other unreleased WO.

**Built:** `DCM_ASSISTANT_MASKING_CONTRACT` (`legacy` default, `field_selection` opt-in, invalid value fails closed); `masking_selected.py` (explicit rules: profile type = direct replacement with no detector call, `free_text` = only selected strings reach the detector in one batched pass); `ProtectedCategory.fields` / `ProtectedPayload.rules`, `ProtectedInputSpec.message_kind`, `FieldSelection` and `ToolSpec.masking` for MCP content and citations; protected-input provenance bound to a selection digest (MAC); wholesale context pass skipped under the new contract; cache keyed by contract and rules; docs, changelog, version.

**Built differently from or beyond the Envelope text:** rules for the three surfaces are declared as above (the Envelope left the declaration shape open); `static_text` and the operational kinds have no effect under the new contract; an empty `ProtectedPayload` selection still reads the category profile because the release record carries profile identity (review finding rejected); MCP outputs with no present selected field skip the profile lookup, so an unknown kind on an absent path is only refused once the path appears (carried row).

**Own pass against Part A:** (1) goal met for chat input, context, tool content, MCP content and citations; (2) nothing beyond scope, no consumer edit, no UI, no schema; (3) nothing named is missing: T1 to T3 are covered, legacy assertions untouched. Own finding fixed in round 1: unselected JSON text would have been re-serialized.

**Review:** round 1 raised 6 lens findings (3 blocker, 3 defect), all accepted and fixed in one fix dispatch with one own finding. Round 2 (closing) raised 4 defects: 2 test fixes accepted and fixed, 1 accepted and carried, 1 rejected (empty chat payload selection needs the profile for release provenance). No open blocker.

**Tests:** affected set 604 tests green (assistant test tree plus all masking, profile and MCP tests), acceptance T1 to T3 pass. No pre-existing red observed in the touched set. Part B: accurate.

**Pending app follow-ups (outside this WO):** spesix (SPX-AI-1, SPX-AI-3), reimbursements (RMB-AI-8) and cockpit (CP-AI-1) each adopt the new contract directly, after their own data-path inventory, before their onboarding promotion. DCM-CHAT-38 and DCM-CHAT-39 start after this landing and must cover both contracts where they touch masking profiles.

## Gate record

2026-12-12 — Operator confirmed field-level opt-in for both direct masking and detection, DCM first, then individual app reviews. The operator requested this WO with backwards-compatible migration in the requirements chat.

2026-12-12 — Operator amendment in this requirements chat. Staging applies continue for spesix, reimbursements and cockpit. After the DCM-PRIV-12 release, each app adopts the new contract directly in its own follow-up before its promotion. The existing T3 empty-selection case covers direct adoption without a profile. App verification belongs to the respective follow-ups.

Gate #1 approved by the operator 2026-12-12 (requirements chat, “Gate 1 gebe ich dir”, DCM-PRIV-12 at 85aafd5 including the onboarding amendment). Approval covers the DCM change. Consumer adoption stays with each app's follow-up.

2026-12-12 — Operator decision in the BCO Expertenchat: DCM-PRIV-12 joins the central AI and billing roadmap (`bigler-consult/WORK_ORDERS.md#central-ai-and-billing-roadmap`), coordinated by the BCO Expertenchat. It is the first DCM implementation and ships as its own additive minor release before DCM-BILL-18 lands on `main`; the billing pair follows as the next minor. Implementation start instructed by the operator the same day.
