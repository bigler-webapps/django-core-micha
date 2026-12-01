# DCM-PRIV-5 Mask submitted text in protected assistant chats

## A. Envelope

**Target:** `django-core-micha` on `main`. **Tier 3** for protected disclosure and shared chat behavior.

### Goal and outcome

An app can require provider-bound masking of user-entered text for a protected chat workload. The first consumer is [JG-AI-11](../../jg-ferien/work-orders/JG-AI-11.md), whose T02 acceptance requires protection of the current message, replayed history and repair attempts in the event-page assistant.

DCM-PRIV-4 already protects app-supplied context and eligible tool results. In DCM 3.52.0 the chat turn still appends the submitted text directly when building the provider message. The new contract closes that gap at the shared disclosure boundary.

### Scope

- Let the app require protected input for a chat using server-owned workload, category, release and source context. Use the current DCM-PRIV-4 masking profiles and authorization rules. A browser or provider response cannot disable the requirement, select a weaker profile, or supply authorization.
- Mask the submitted input before constructing provider-bound text, messages or structured request payloads for OpenAI and Anthropic APIs. Apply the protection to the whole text sent on the user's behalf, including when the chat has no protected tool output or extra context. Context masking follows the existing supported types and detector behavior.
- Keep provider-facing history masked and revalidate each included protected input against the current release, source and profile. Replay a saved provider representation only if its provenance is valid. A legacy turn or summary without verifiable provenance must not be sent as part of a protected conversation. If that history is required, refuse its reuse and let the consumer start a fresh protected chat. Preserve existing app-side history access and retention.
- Route every attempt that consumes protected input through the same disclosure checks. This includes tool continuation, structured repair, replay and any summary input. A repair must not reinsert the original message, raw diagnostic or validation feedback. A protected range may be excluded from summarization under the existing contract. Previously stored summaries must not reintroduce unverified text into a protected provider request.
- Refuse an unsupported route, invalid or missing protection, a required detector failure, and a stale or revoked release before sending the affected request. Recheck authorization at provider dispatch, including subsequent attempts. Use the existing protected-content error and usage behavior. Refusals before dispatch incur no provider usage and expose no raw input in errors or diagnostics.
- Document the app opt-in, legacy-history behavior and protection points for the supported providers. Keep current authorized chat display, REST and WebSocket response shapes, and ordinary chat behavior. Existing protected one-shot completion and output handling must continue to work. JG's page editor, proposal persistence and approval stay app-owned.

### Existing capabilities and dependencies

[DCM-PRIV-4](DCM-PRIV-4.md) provides versioned profiles, trusted protected payloads, disclosure sessions, protected history receipts, display handling and the supported API providers. DCM already exposes scoped app hooks and the structured repair and one-shot completion paths. UCM already supports the protected response and error contract.

This WO supplies a published DCM artifact and documented contract for JG-AI-11 to adopt before it can pass T02. The app owns its staging enrollment, profile and detector readiness. MCP, new provider routes, new masking types, new UI contracts, historical data migration, and app rollout are outside scope.

### Design decision (operator delegated the choice, 2026-12-01; two implementer runs ended BLOCKED on the missing replay data model)

- **Opt-in.** New server hook `DCM_ASSISTANT_PROTECTED_INPUT` (callable `(chat, user, turn)`, resolved like the other `DCM_ASSISTANT_*` hooks) returns `None` for an ordinary chat or a frozen `ProtectedInputSpec(category, release_id, source_version)` (in `disclosure.py`). It is evaluated server-side on every turn of the chat. A raising hook, a wrong return type or an unknown category refuses the turn with `protected_content_unavailable`. A spec requires the `openai_api` or `anthropic_api` route; any other route refuses before dispatch.
- **Current message.** With a spec, `message` is wrapped as a `ProtectedPayload` and masked through the existing `DisclosureSession.prepare` (same release check, profile, cache and detector rules as context). The masked string replaces the raw message in the prompt data, in `provider_message`, and therefore in every structured repair follow-up; the raw text is never reinserted. Its name mapping joins the session names so `protected_names` and display keep working.
- **Stored provenance (schema).** New nullable `AssistantTurn.protected_input` JSON field (migration `0016`): `{"text": <masked text>, "release": <Release as dict>, "mac": <hex HMAC>}`. The MAC is HMAC-SHA256 under a key derived from `SECRET_KEY` with its own domain label (same derivation style as `protected_delivery._cipher`), over chat id, turn id, sequence, masked text and the release fields. It is written when the completed turn is finished, together with `protected_replay` (which also lists the input's release). `user_text` stays unchanged for app-side display and retention.
- **Replay.** For a chat whose hook returns a spec, history rows use `protected_input.text` for each included turn, only after the MAC verifies, the release is in that turn's `protected_replay`, and `DisclosureSession.recheck` passes for the stored release against current authorization and profile revision. Any included completed turn without a verifying `protected_input` (legacy turn, `protected_replay` of `None` or missing input, bad MAC) refuses the turn before dispatch with `protected_content_unavailable` plus a notice frame `protected_history_unverified` so the consumer can start a fresh chat. History trimming applies to verified rows only. Ordinary chats keep the current history builder.
- **Summaries.** In a chat with a spec, no summary is created, and an existing summary is treated as unverifiable: it refuses reuse with the same notice. The summary workload never receives protected input.
- **Dispatch recheck.** Revocation or profile change between attempts is caught by the existing `authorize`/`recheck` at provider dispatch, including repair rounds and tool continuation. A refusal before dispatch incurs no usage and no raw input in errors, logs or notices.
- **Version and docs.** Additive minor release `3.53.0` (migration added; `pyproject.toml`, `CHANGELOG.md`). Update `docs/design/assistant-masking.md` and `docs/design/assistant-chat.md` with the opt-in, the legacy behavior and the protection points per provider.

### Risks

Raw submitted text appears in more than one provider representation. Protecting only the final message argument leaves prompt, replay and repair paths exposed. Previously stored history and summaries may contain unclassified text, and a release can change between attempts. The app browser and provider histories are separate authorization surfaces.

### Required tests

- **DCM-INPUT-01.** Capture actual outgoing SDK request payloads with synthetic sensitive markers for both supported API providers. On the first turn, check submitted text with and without protected app context. Assert that covered values are absent, permitted operational dates remain usable, and ordinary chats retain their request behavior.
- **DCM-INPUT-02.** Capture a follow-up incorporating earlier protected text and a structured repair with a seeded raw marker in failed output or feedback. Verify that raw input cannot re-enter through history, prompt, repair or summary. Cover a valid masked replay and an existing turn or summary with missing or stale provenance.
- **DCM-INPUT-03.** Prove refusal with invalid or missing profile, required detector failure, denied or stale release, and unsupported route. Test revocation between attempts. Assert zero calls for the affected attempt and no raw input in diagnostic or error output. Preserve the protected one-shot completion and current chat display contracts.

## B. Implementation map

- Chat input, prompt and replay seams: `src/django_core_micha/assistant/turns.py`, `history.py`, `hooks.py`, `models.py` and `protected_delivery.py` in that package.
- Provider disclosure and masking: `src/django_core_micha/assistant/disclosure.py`, `drivers/`, `completion.py` and `src/django_core_micha/ai_policy/`.
- Shared contracts: `docs/design/assistant-masking.md` and `docs/design/assistant-chat.md`. Consumer acceptance T02: `jg-ferien/work-orders/JG-AI-11.md`.
- Existing evidence: `src/django_core_micha/assistant/tests/test_protected_turn_flow.py` and `test_protected_provider_disclosure.py` in that test package.
- Backend test runtime uses synthetic inputs, fake SDK transport and detector, and the real DCM turn and disclosure path.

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
> change uncommitted in the working tree for the orchestrator's independent review. WRITE the tests
> the `Required tests` section calls for AND **RUN the tests you just wrote** to confirm they execute
> and pass — that is the ONLY test run you do (NOT the app's affected/full suite, NOT any review).
> The orchestrator re-runs the authoritative set + does the independent review after you finish —
> those are the gate; your own run does not count as the gate.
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

Use the Tier 3 backend and independent security review flow. Check overlap with DCM-CHAT-27 before dispatch, especially in the assistant turn and history path. Run the affected assistant, disclosure and permission checks. Record the published DCM version and contract link for JG-AI-11.

## Gate record

Gate #1 approved by the operator 2026-12-01 (explicitly requested Gate #1 for DCM-PRIV-5 and the handover text in this chat).
Part A amended 2026-12-01 (Design decision section): the operator delegated the replay data-model choice to the Orchestrator after two BLOCKED implementer runs.
Operator amendment 2026-12-01 (test scope, WS-GOV-194): publish without waiting for the full backend suite. Source: operator chat in the Chat-Koordination session, relayed to this Orchestrator (local_7731dc06-6c7a-4459-a562-664302305c31): "Alles wartet auf DCM-PRIV-5 . ICh besteimme jetzt, dass wir publishen ohne die gesamte Testsuite abzuwarten. Bitte gemäss WS-GOV-194 umsetzen". The gate scope is the assistant test package (`src/django_core_micha/assistant/tests`, includes the new protected-input tests and the migration chain through 0016). Partial evidence only, not a gate: aborted full run tests-django-core-micha-20261201-215023 reached 632 of about 2450 tests, all green except one skip, no failures. The unrun remainder of the full backend suite is carried and runs after DCM-DX-27 (MD5 hashers). Original approval and the review rounds r1/r2 remain attributable and unchanged.

## Completion

**Result.** DCM 3.53.0: new hook `DCM_ASSISTANT_PROTECTED_INPUT` returning `ProtectedInputSpec`; submitted text masked via `DisclosureSession.prepare` for prompt, provider message and every repair; replay from `AssistantTurn.protected_input` (migration 0016, HMAC bound to chat, turn, sequence, text, release) with `recheck`; legacy, unverified or summarised history refused with `protected_history_unverified`. Contract: `docs/design/assistant-masking.md`, `docs/design/assistant-chat.md`.

**Tests.** Assistant package run (operator amendment, see Gate record): 389 tests, 0 failures, 1 skipped, run `tests-django-core-micha-20261201-232817`; `tests.py` marks it FAIL only for gate bookkeeping (no full run fixed the test list for this WO, tree changed by the DX-27 landing during the run). Full backend suite reused from DCM-DX-27 (`tests-django-core-micha-20261201-230708`, tree `bc3b35f+8ecbf204` including these uncommitted files): 2446 tests, 0 failures, 3 skipped; no source file changed after 23:07. Partial earlier run `...-215023` (632 of about 2450, green) is not evidence.

**Review.** Round 1: 1 blocker (hook returning None after a protected turn replayed raw text) and 5 defects, all accepted and fixed. Round 2: 3 test defects, accepted and fixed as test delta. Worst accepted: blocker. Lenses envelope, regression, duplication, tests, sec_review; implementer and fixes codex/gpt-6.1-terra.

**Carried.** None open from review. Hook canary unverified in the implementer sandbox. The PRIV-5 tree was not run as its own full scope under `--wo DCM-PRIV-5` (operator amendment); coverage by the DX-27 run.

Part B: accurate
