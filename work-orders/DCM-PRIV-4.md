# DCM-PRIV-4 — Mask released personal data before provider requests

## A. Envelope

**Tier 3.** Shared-core change at the disclosure boundary.

### Goal and outcome

An enrolled app can attach a server-owned data category and an existing release to a protected payload. DCM resolves the category's centrally defined profile, masks locally and enforces the result at each covered OpenAI and Anthropic API request. Applications reuse the same contract for structured data and existing plain text.

### Scope and exclusions

- Define the versioned profile and worker client contracts for BCO-UI-25 and WM-INF-189. Two profiles are available. **Baseline** removes typed birth dates, IBANs, bank account and card numbers and applies deterministic rules for recognisable formats or labelled matches. **Context** includes Baseline and calls the local detector for contextual sensitive values and configured person names and addresses. Run expensive analysis only when the selected profile requires it.
- A trusted schema's explicit field type takes precedence. Common aliases such as `birthday`, `birthday_date`, `dateOfBirth`, `Geburtstag` and `Geburtsdatum` share one semantic type. Match complete normalised field names, including in nested records. Mask the whole typed value regardless of its formatting. Generic keys such as `date` take their meaning from the server-owned category schema. Keep typed booking dates and amounts available to the workload.
- Before disclosure, check the authority and source version of protected inputs. Cover initial requests and any included replay, tool continuation, repair or summary input on the supported API drivers. A server-owned category cannot be weakened by a client or a provider response. Keep the current release checks.
- Cache masked variants only within the authorised scope and source/profile revision. Recheck permission before reuse. A missing valid profile, lost release, unsupported protected route or required worker failure prevents raw dispatch. Use the last valid central profile during a transport interruption. An unenrolled deployment is unaffected.
- When supported by the versioned policy transport, acknowledge the exact masking profile revision only after validating and applying it locally. The existing model routing acknowledgement remains compatible. A general model policy acknowledgement alone is not evidence that masking profiles were applied.
- If the profile permits restoration, use exact known name placeholders for the authorised user-facing response only. Bind the mapping to the release and recheck the current permission on live and reloaded delivery. Keep the mapping and any restored text out of provider history and diagnostics. Expired or revoked releases leave the displayed names masked. Bank identifiers and birth dates have no restoration mapping.
- Plain-text detection can miss values. The guarantees are complete removal of mapped structured values and refusal when required processing fails. Excluded are OCR, raw-file dispatch under the masking contract, legacy transcript changes and new provider routes. MAANA-AI-2 is the first application integration.

### Repository field inventory

Use verified field names as contract examples. A business model or public API declaration does not establish that a field reaches an AI provider. An adopter checks the actual outbound payload and supplies trusted context only where a shared alias cannot decide.

| Classification | Observed names and rule | Source |
|---|---|---|
| IBAN and bank account number | `iban` and `bank_iban` are IBAN aliases, including on organisation records. `bank_account_number` is a bank account number. Remove the entire value under Baseline. | [BCO reimbursement fields](../../bigler-consult/backend/expenses/reimbursement_models.py#L20), [Reimbursements payee serializer](../../reimbursements/backend/masterdata/serializers.py#L45), [Spesix profile serializer](../../spesix/backend/users/serializers.py#L19), [JG-Ferien user profile](../../jg-ferien/backend/users/models.py#L58) |
| Birth date and card number | The agreed birth-date aliases and typed `card_number` remain supported contract cases. No concrete app declaration for these was confirmed in this pass. Exercise synthetic values. | Shared profile contract |
| Person name | `first_name`, `last_name`, `display_name` and `full_name` in a person record. `beneficiary_name` and `bank_account_holder` can designate a person or organisation and require an explicit schema type. `username` is a separate identifier. HRAM already has a chat-specific scrub for selected user attributes. | [HRAM assistant tool](../../hram/backend/application/assistant/tools.py#L32), [HRAM assistant scrub](../../hram/backend/application/assistant/scrub.py#L23), [BCO payee fields](../../bigler-consult/backend/expenses/reimbursement_models.py#L12) |
| Personal contact details | `address`, `zip_code`, `city` and `phone` in a personal profile, `beneficiary_address` in a typed personal payee record, and `email` or `recipient_email` where the context is an individual contact. Apply only when the active profile covers the semantic type. | [Spesix profile serializer](../../spesix/backend/users/serializers.py#L19), [Reimbursements payee serializer](../../reimbursements/backend/masterdata/serializers.py#L37), [Survey App invitation](../../survey_app/backend/surveys/models.py#L201) |
| Context-dependent or operational | `metadata.name` in a Maana interview can be a source title. `bank_name` and `bank_address` describe a bank. Generic `date`, `account`, `tax_identifier` and IDs require schema context before any sensitive classification. A typed `booking_date`, `value_date`, `amount` or `currency` remains usable. | [Maana assistant projection](../../maana/backend/assistant/projection.py#L247), [BCO payee fields](../../bigler-consult/backend/expenses/reimbursement_models.py#L16), [BCO statement schema](../../bigler-consult/backend/expenses/statement_extract.py#L192), [JG-Ferien redaction configuration](../../jg-ferien/backend/users/audit_config.py#L10) |

### Existing capabilities and prerequisites

The DCM managed AI policy persists revisions locally. The existing provider request boundaries and app-owned release checks are the integration points. DCM-CHAT-26 restores lookup-time authorization in ordinary chat. This work order owns disclosure enforcement for opted-in masked content at the provider boundary and does not depend on DCM-CHAT-26 providing a general send-time check. Reuse existing user and usage attribution. Agree the versioned worker/profile contracts with WM-INF-189 and BCO-UI-25 before implementing their clients; DCM can test with fakes.

### Required tests to write

- Alias variants, nested typed values and explicit field assignments remove exact sensitive values and preserve booking dates and amounts. Distinguish formatted and ambiguous free-text cases. Baseline makes no model call.
- Exercise the observed banking keys and distinguish a personal payee from an organisation with the same field names. Verify that broad substring matches do not classify operational dates, bank names, titles or IDs by themselves. Verify that an explicitly typed birth date is protected even when its field is named `date`.
- Capture actual fake OpenAI and Anthropic request bodies for initial and repeated calls. Prove masking across tool continuation and replay, profile revision changes, unavailable worker, malformed results, and withdrawn authorization. Assert protected raw input never reaches covered requests or diagnostics on these paths.
- Verify restoration of allowed name placeholders only, including split streamed tokens, refresh, second user and revoked/expired releases. Provider history retains the masked form. Preserve existing unmanaged paths and usage accounting.
- Acknowledge a profile only after validated local application. Verify the previous profile stays authoritative after a malformed update or interrupted delivery and that a legacy acknowledgement cannot report the newer profile as applied.

## B. Implementation map

- Policy and persistence boundaries: `src/django_core_micha/ai_policy/`, including policy refresh, profile validation and enrollment transport.
- Provider and authorization seams: `src/django_core_micha/assistant/` hooks, turns, history, completion and API/CLI drivers. Masking, detector and disclosure modules live beside the chat core.
- Response delivery: assistant turn storage, protected delivery serializer, REST views and WebSocket consumer.
- Contracts and release: `docs/design/assistant-chat.md`, `docs/design/assistant-masking.md`, `pyproject.toml` and `CHANGELOG.md`.
- Evidence: affected `assistant/tests/`, `tests/test_assistant_masking.py` and `tests/test_masking_profiles.py` in the backend scope.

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

- Reconcile the DCM-CHAT-26 overlap before dispatch. Keep fake payload capture in the affected test gate and verify the published package before MAANA-AI-2 pins it.
- Run Tier-3 independent reviews including security. Coordinate the versioned profile and detector contracts with the BCO and infrastructure work orders. Record backward compatibility and refusal evidence.

## Completion

- The [protected disclosure contract](../docs/design/assistant-masking.md) was agreed in the shared workspace with BCO-UI-25, UCM-CHAT-24 and WM-INF-189. The DCM-CHAT-26 lookup-time authorization baseline is `8fc87a1`. The masking boundary adds send-time checks on the supported API routes.
- Both API SDK fakes captured initial, tool-continuation, replay and repair bodies. The affected tests cover typed field removal, worker refusal, changed profile and release authority, masked history, per-recipient display, rollback without acknowledgement, and ordinary tool and completion compatibility. Protected chat repair uses fixed feedback. Automatic summaries exclude protected transcript ranges. Protected after-turn frames are withheld, with display text derived from the masked answer.
- `tests.py --repo django-core-micha --scope backend --wo DCM-PRIV-4` established the backend gate. Affected assistant, policy, masking and red billing tests ran on the corrected implementation. The final `--select src/django_core_micha/assistant/tests/test_protected_turn_flow.py` passed all six tests and completed the assembled gate at 2,315 green, zero red and zero missing. The ordinary execution fixture was aligned with the new history result. The billing test uses the CLI end-of-options marker for generated references.
- Configured `codex/gpt-6.1-terra` implemented the chunks and applied the first review fixes. The Orchestrator completed the provider-boundary and verification work after partial worker results. Two independent rounds ran the envelope, regression, duplication, tests and security lenses through OpenAI `gpt-6.1-terra` and `gpt-6-luna`. The protected repair blocker was fixed. The closing pass reported zero blockers and no security findings. The additional closing checks address split stream tokens, typed payees, ordinary prompt validation, exact provider/worker capture and one-shot repair. Tool-only activation is verified at the SDK boundary, with separate tests of protected turn persistence and display.
- The version-only review hunk included the existing package-author metadata in both OpenAI review payloads. Review output was not used as scope-gate evidence. Foreign `.claude/` scratch files for notification, billing and chat work remain with their owning sessions.
- Part B: errors: the original map omitted completion, protected replay storage and the detector/delivery modules, identified and corrected by the Orchestrator.

## Gate record

Gate #1 approved by the operator 2026-11-30 (approved the complete masking work-order package in the BCO Expert chat).
