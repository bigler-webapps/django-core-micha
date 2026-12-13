# DCM-PRIV-13 — Standard and Context masking with app-owned field rules

## A. Envelope

**Tier 3 · Effort 8/10.** Shared core, disclosure boundary and additive minor release. Target `django-core-micha` on main.

### Outcome and prerequisites

Extend released DCM-PRIV-12 (3.69.0) before any app migrates. Ship the two modes and their trusted server interface in a standalone Privacy minor. This release must work independently of billing, BCO group policies, DCM-CHAT-38 and UCM. Verify the exact PyPI artifact and document adoption before any app changes its pin or contract. After verified publication, all nine app reviews and DCM and BCO billing may proceed in parallel. No app rollout is a prerequisite for billing development.

**Existing capabilities.** DCM owns assistant disclosure, typed replacement, protected history, private detection, releases and MCP egress. PRIV-12 already selects fields per surface. Existing technical profiles define supported types, detectors and restoration. UCM displays results and has no field authority.

### Normative contract for all consumers

- Only trusted app code selects the contract, declares mandatory direct replacements, mandatory detector text and explicit exclusions from additional detection, and confirms readiness per workload. No role, including Operator, may bypass the app minimum. Never accept fields, exclusions or mode overrides from a client, tool result or model.
- Standard (`standard`, default for adopters) is opt-in. Replace every present declared typed value directly without detection. Send only required free text to the private detector. Other text passes unchanged through this layer. Empty ordinary selection needs no profile or detector. Preserve separate release and profile checks for protected work.
- Context (`context`) is opt-out. Preserve the exact same mandatory replacements and detections. Additionally examine every other eligible outgoing text value, including newly added or nested text, except explicit app exclusions. No per-field allowlist for extra text. Exclusions affect only additional detection. Conflicting, invalid or ambiguous declarations must fail closed. An exclusion never cancels mandatory protection.
- Operate only within the already authorised outgoing payload of the supported workload. Include eligible user text, context, tool output and permitted citations, with scoped rules for nested lists, strings, native and serialized structures. Never expand retrieval or send raw containers, keys, protocol metadata, technical identifiers, system instructions, binary data, numbers, booleans or already replaced values to the detector. Treat technical strings consistently using the app schema and exclusions. Preserve original structure, unrelated values and per-occurrence boundaries.
- Modes are independent of technical baseline/context profiles. Standard can require a detector or a typed name. Use compatible profiles for required types and real detection. A pattern-only pass cannot satisfy mandatory detection. Keep technical publication, profile revision, authorisation, sensitivity limits and name restoration rules intact. No name restoration at MCP egress.
- An upgrade alone preserves legacy and existing PRIV-12 behaviour. Require explicit adoption of the new semantics and reviewed exclusions before Context is available. Provide a versioned server-side capability for Standard and Context scoped to the actual app/workload and supported route, usable locally before CHAT-38. Never infer readiness from version, detector provisioning or receipt of a profile. Unsupported, unknown or revoked modes must refuse dispatch. Recheck on continuation, cache, retry, history replay and rule changes. Never silently downgrade a requested mode.
- When protection cannot be proven (incompatible profile, invalid structure, timeout, oversized input, invalid spans, revoked release or detector failure), stop the affected disclosure before any raw content escapes. Zero calls when nothing needs detection. Preserve batching limits and avoid duplicate scans of mandatory text. No raw values in errors, logs, telemetry or capability reports.

### Scope + non-goals

- Include integration guidance, synthetic examples and changelog for old clients, empty Standard, direct protection, mandatory detection and an excluded Context field. Preserve upgrade compatibility and reject unsafe rollback of protected history. No schema change, new dependencies, detector service changes, app edits, BCO transport, billing, UI or provider activation.
- Carried: none. DCM-PRIV-10 e61657f5 and e201754c remain outside scope. Retain existing legacy limits and precedence.

### Risks

Undeclared text may expose private data to the detector in Context. Overbroad exclusions, retries and stale capabilities can weaken protection. Verify actual egress and exact detector inputs, including newly introduced fields.

### Required evidence

Extend the named suites using recording fakes and synthetic data only. Retain PRIV-12 legacy and field-selection regression coverage.

- **DCM-PRIV-13-T1** — With identical inputs compare default Standard and Context. Assert exact detector text and call counts, typed names and IBAN, mandatory text, excluded siblings, new text, duplicate Unicode values, nested lists, technical data, empty input, invalid or conflicting rules, boundaries, batching and failures. Prove no mandatory text is skipped or scanned twice.
- **DCM-PRIV-13-T2** — Capture final chat requests, tools, source text, continuation, retry and replay. Check missing and revoked capability, forged mode or exclusion, cache isolation across modes and rule changes, old consumer behaviour, restored names, disabled detector and zero unsafe provider calls. Include permissions and security regressions.
- **DCM-PRIV-13-T3** — Assert MCP response bytes, exact detector inputs, tool and citation isolation, serialized JSON and malformed required paths, denied release, name suppression and zero unsafe egress. Check integration examples against the actual new API.

## B. Implementation map

- Source root `src/django_core_micha/assistant/`. Existing modes and selection in `masking_contract.py`, `masking_selected.py`. Existing app declarations and validation in `hooks.py`, `disclosure.py` and `mcp_actions.py`.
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

Use the shared-core Tier 3 workflow with independent general and security reviews. Record T1–T3, affected suites, upgrade compatibility and the exact released version, workflow and clean installation evidence. Verify the new API in the installed distribution. No major bump. No consumer changes or handover in this order.

## Completion


<!-- acceptance:begin -->
Acceptance (tests, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| DCM-PRIV-13-T1 | T | pass | 2026-12-13 08:23 | .claude/scratch/acceptance-DCM-PRIV-13 @e47b7df+e8a7a870; scope backend, 95 tests, batched x3; shared batch wall 41.89s; reported test time 37.86s; files/classes: src.django_core_micha.assistant.tests.test_chat_field_selection 2.12s, src.django_core_micha.assistant.tests.test_chat_selection_boundaries 0.41s, src.django_core_micha.assistant.tests.test_mcp_actions 5.02s, src.django_core_micha.assistant.tests.test_mcp_disclosure 5.78s, src.django_core_micha.assistant.tests.test_mcp_field_selection 8.14s, src.django_core_micha.assistant.tests.test_mcp_permissions 0.56s, src.django_core_micha.assistant.tests.test_protected_context_static 0.33s, src.django_core_micha.assistant.tests.test_protected_delivery 0.34s, src.django_core_micha.assistant.tests.test_protected_input 4.34s, src.django_core_micha.assistant.tests.test_protected_input_context_and_replay 0.61s, src.django_core_micha.assistant.tests.test_protected_provider_disclosure 1.88s, src.django_core_micha.assistant.tests.test_protected_turn_flow 0.51s, tests.test_assistant_masking 0.03s, tests.test_masking_batched_detection 0.03s, tests.test_masking_chunked_detection 1.06s, tests.test_masking_field_selection 0.16s, tests.test_masking_profiles 6.11s, tests.test_masking_static_text 0.02s, tests.test_mcp_egress_structure_masking 0.43s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-PRIV-13-T2 | T | pass | 2026-12-13 08:23 | .claude/scratch/acceptance-DCM-PRIV-13 @e47b7df+e8a7a870; scope backend, 87 tests, batched x3; shared batch wall 41.89s; reported test time 37.86s; files/classes: src.django_core_micha.assistant.tests.test_chat_field_selection 2.12s, src.django_core_micha.assistant.tests.test_chat_selection_boundaries 0.41s, src.django_core_micha.assistant.tests.test_mcp_actions 5.02s, src.django_core_micha.assistant.tests.test_mcp_disclosure 5.78s, src.django_core_micha.assistant.tests.test_mcp_field_selection 8.14s, src.django_core_micha.assistant.tests.test_mcp_permissions 0.56s, src.django_core_micha.assistant.tests.test_protected_context_static 0.33s, src.django_core_micha.assistant.tests.test_protected_delivery 0.34s, src.django_core_micha.assistant.tests.test_protected_input 4.34s, src.django_core_micha.assistant.tests.test_protected_input_context_and_replay 0.61s, src.django_core_micha.assistant.tests.test_protected_provider_disclosure 1.88s, src.django_core_micha.assistant.tests.test_protected_turn_flow 0.51s, tests.test_assistant_masking 0.03s, tests.test_masking_batched_detection 0.03s, tests.test_masking_chunked_detection 1.06s, tests.test_masking_field_selection 0.16s, tests.test_masking_profiles 6.11s, tests.test_masking_static_text 0.02s, tests.test_mcp_egress_structure_masking 0.43s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-PRIV-13-T3 | T | pass | 2026-12-13 08:23 | .claude/scratch/acceptance-DCM-PRIV-13 @e47b7df+e8a7a870; scope backend, 50 tests, batched x3; shared batch wall 41.89s; reported test time 37.86s; files/classes: src.django_core_micha.assistant.tests.test_chat_field_selection 2.12s, src.django_core_micha.assistant.tests.test_chat_selection_boundaries 0.41s, src.django_core_micha.assistant.tests.test_mcp_actions 5.02s, src.django_core_micha.assistant.tests.test_mcp_disclosure 5.78s, src.django_core_micha.assistant.tests.test_mcp_field_selection 8.14s, src.django_core_micha.assistant.tests.test_mcp_permissions 0.56s, src.django_core_micha.assistant.tests.test_protected_context_static 0.33s, src.django_core_micha.assistant.tests.test_protected_delivery 0.34s, src.django_core_micha.assistant.tests.test_protected_input 4.34s, src.django_core_micha.assistant.tests.test_protected_input_context_and_replay 0.61s, src.django_core_micha.assistant.tests.test_protected_provider_disclosure 1.88s, src.django_core_micha.assistant.tests.test_protected_turn_flow 0.51s, tests.test_assistant_masking 0.03s, tests.test_masking_batched_detection 0.03s, tests.test_masking_chunked_detection 1.06s, tests.test_masking_field_selection 0.16s, tests.test_masking_profiles 6.11s, tests.test_masking_static_text 0.02s, tests.test_mcp_egress_structure_masking 0.43s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
<!-- acceptance:end -->
Released as 3.70.0 (additive minor; release evidence below). Registry baseline checked first: PyPI and `pyproject.toml` were both 3.69.0; the only change on `main` since the 3.69.0 bump was DCM-BILL-18 (work-order text only), no other unreleased WO.

**Built:** `DCM_ASSISTANT_MASKING_CONTRACT = "modes"` (`legacy` and `field_selection` unchanged) with `masking_modes.py` (`MaskingCapability`, `WorkloadMasking` with optional per-route readiness, `DCM_ASSISTANT_MASKING_CAPABILITY`, `masking_capability_report`, exclusion helpers); Standard keeps the PRIV-12 semantics, Context detects all other eligible text unless app code excludes a reviewed path (`ProtectedCategory.exclusions`, `ProtectedPayload.exclusions`, `ProtectedInputSpec.exclude_message/exclude_context`, `FieldSelection.exclude_content/exclude_sources`); `mask_selected(mode, exclusions, strict)`; `DisclosureSession(workload, route)` with `mode()`, `bind_context`, `prepare_context_surface`, `prepare_tool_content`, `mask_surface` and `open_session`; chat, completion (Standard only) and MCP dispatch resolve and recheck the capability; the protected-history digest binds mode, schema and exclusions; chat tool results and MCP results share the same structured handling (serialized JSON parsed before masking); docs, changelog, version.

**Built differently from or beyond the Envelope text:** readiness can be narrowed per route through `WorkloadMasking.routes`; completion supports Standard only (Context refuses, documented); chat citations are UI-only and never reach the provider, so they are not examined; Context skips canonical UUIDs and non-string values only, other technical strings are governed by the app schema and exclusions (no further heuristic); a mandatory `free_text` UUID is still detected under modes; the MCP size bound after egress applies under `modes` only so released contracts keep their behaviour. Fixed a shadowed `json` import in `invoke_tool`. Test-isolation fix: a worker-written doc-example test assigned to the global settings and leaked into later tests; it now runs under `override_settings`.

**Own pass against Part A:** (1) goal met: Standard/Context, app-owned rules and exclusions, capability, history binding, upgrade compatibility; (2) nothing beyond scope, no consumer edit, no pin bump, no schema; (3) nothing named is missing. Own security and permission pass: capability and mode are server-side only (settings or callable), re-resolved on every call, never from a client, model or tool result; a flip or revocation refuses; an exclusion overlapping a mandatory rule, a selection for another category, an outer rule reaching a nested payload and any unreadable structure refuse; no raw values in errors; authorization and release checks unchanged. Own findings fixed: `None` context serialized as text, early payload preparation for MCP Context, stub-incompatible session construction.

**Review:** three rounds (round 3 on the operator's request after an additional static analysis, whose findings R1 to R3 were fixed: mandatory tool rules in both modes, nested payloads versus outer rules, serialized JSON in chat). Lenses openai/gpt-6.1-terra (envelope, regression, tests, sec_review), openai/gpt-6-luna (duplication). 19 raised, 15 accepted and fixed (worst accepted: blocker), 4 rejected with reasons (technical-identifier heuristic: by design, app schema and exclusions; completion Context: out of the supported route set by decision; chat citations in Context: not part of the outgoing payload; cache key profile: the release record in the key carries profile id, revision and version). No open blocker. Edits after the last full review were test and documentation changes only, inspected by the Orchestrator.

**Tests:** gate backend GREEN, whole scope `--full shared-core`, 3010 tests, 0 red. Acceptance T1 to T3 pass. The new modes tests (`test_chat_masking_modes.py`, `test_mcp_masking_modes.py`, extended T1 files) are not named in the acceptance select lists, which only the operator may change; they are covered by the whole-scope gate. Upgrade compatibility: PRIV-12 and earlier suites unchanged and green. Part B: accurate.

**Release evidence (2026-12-13):** django-core-micha 3.70.0 published to PyPI by the publish workflow (run 49081648732; CI 3007 passed, 3 skipped; wheel and sdist uploaded). Clean install in a fresh venv (`pip install --no-cache-dir django-core-micha==3.70.0`): `importlib.metadata` reports 3.70.0 and the package resolves from site-packages. In the installed distribution, `MaskingCapability`, `WorkloadMasking` (with `routes`), `masking_capability_report` (ready, not_ready and contract_not_modes results), `DisclosureSession(workload, route)` with `prepare_tool_content` and `mask_surface`, `open_session`, the exclusion fields on `FieldSelection`, `ProtectedCategory`, `ProtectedPayload` and `ProtectedInputSpec`, and the `mode`/`exclusions`/`strict` parameters of `mask_selected` are all present and behave as specified. No consumer was changed and no pin was bumped.

## Gate record

2026-12-13 — Operator requested Standard opt-in and Context opt-out with app-owned rules, a separate DCM Privacy release first, then all nine app reviews in parallel with DCM and BCO billing (latest operator clarification). Planning only. Gate #1 pending.

Gate #1 approved by the operator 2026-12-13 (BCO Expertenchat, answer "Gate #1 und starten"). Implementation start instructed the same day. BCO-AI-1 is paused until this release is published and its installation is verified.
