# DCM-PRIV-10 One batched detector pass for structured protected values; MCP results masked as structure

## A. Envelope

**Target:** `django-core-micha` on `main`. **Tier 3**: a change inside shared-core to what reaches the PII detector, how MCP output is masked, and a new app-declared pass-through path for MCP results.

### Goal and outcome

The central PII detector runs one CPU model process. On staging-hram (dcm 3.66.0, 2026-12-12), a real MCP tool result needs about 6.6 s per 1200-character chunk. Every non-trivial MCP result therefore fails closed with `protected_content_unavailable`, which blocks the hram AI-9 live check and every app that offers MCP with a detector profile.

Measurements by the HRAM Expertenchat on staging-hram, read-only, without detector calls for the counts:
- MCP output reaches `_mask_egress` as a JSON string. `discovery` has 4470 characters: 732 in keys, 2412 in 67 UUID values, and only 244 in 35 string values that contain letters.
- Planning actions look alike, e.g. 1385 characters total, 148 in text values.
- `search_manual` and `search_decisions_log` carry 7000-8400 characters of app-authored documentation.
- One detector request costs at least about 0.6 s, even for a short string.

Today `mask_value` sends every string leaf, and every untrusted key, to the detector separately. Parsing the JSON alone would therefore make MCP slower, not faster.

Expected outcome:
1. **One batched detector pass per structured value.**
   - `mask_value` collects every string that needs the detector (values and untrusted keys) and sends them through one detector pass under the existing chunking and total budget.
   - It maps the spans back to each string and masks each string as today.
   - A value with a single string behaves exactly as today.
2. **No detector call for pure identifiers.** A string that is entirely one canonical UUID is not sent to the detector. Pattern masking still applies to it.
3. **MCP results masked as structure.**
   - `_mask_egress` parses a tool result that is a JSON object or array, masks the parsed structure, and returns it serialised as JSON.
   - Any other string is masked as a string, as today.
   - Masking a parse failure stays the same as masking a string.
4. **Static text for MCP results.**
   - An app can declare, on its tool registration, exact paths inside that tool's result as `static_text`, with the existing semantics: an exact path, a string value, returned unchanged.
   - The declaration applies only to that tool's MCP egress.
   - The reference case is hram's manual and decision-log search results.

For `discovery` the batched text is about 244 characters, one detector request instead of four sequential chunks plus key calls. This is derived from the counts, not measured.

### Scope

- `assistant/masking.py`:
  - batched collection and span mapping for structured values;
  - the UUID exclusion;
  - the chunking and the total budget of DCM-PRIV-7 apply to the batched text.
- Separators between batched strings: no span may cross from one string into another. A span that touches a separator is clipped to its string, and over-masking within a string is allowed.
- `assistant/mcp_service.py` `_mask_egress`: JSON-structure masking of tool results, and the tool's declared `static_text` paths merged into the category fields for that call.
- `assistant/hooks.py` `ToolSpec`: an optional, additive declaration of `static_text` result paths. It defaults to none. It is validated at registration like the other `ToolSpec` fields, and invalid paths are `invalid_tool_registry`.
- Docs (`docs/design/assistant-masking.md`: batching, UUID exclusion, MCP structure masking, the tool-level `static_text` declaration), `CHANGELOG.md`, minor version bump (3.68.0).

### Non-goals

- The detector service, its capacity, model, threads or deployment (webapp-management).
- Raising the per-request timeout, the total budget default or the chunk-size default.
- Parallel detector requests.
- The design of `_mask_egress` that applies every protected category to all MCP output. Restricting the detector to some categories or tools is out of scope.
- Changes to profiles, enrolment, name restoration, the disclosure cache key semantics, `contains_protected`, or the release check.
- App settings or app code: hram declares its `static_text` result paths in its own pin bump.
- The 16384-character and 65536-byte bounds. They apply to each string and to the batched text.

### Existing capabilities

- Structured walk, field types and the `static_text` pass-through: `assistant/masking.py` `mask_value`/`walk` (DCM-PRIV-7).
- Chunked detection with overlap and total budget: `assistant/masking.py` `_detect_spans` (DCM-PRIV-7).
- Span validation and merge: `_validate_spans` and the merge loop in `walk`.
- Tool registration and validation: `assistant/hooks.py` `ToolSpec`, `_validate_tool_registry`.

### Risks

- A span mapped to the wrong string or offset would leak or mis-mask text. Tests cover multi-string mapping, Unicode, keys, separators and chunk edges of the batched text.
- The detector sees neighbouring strings as context, so results can differ slightly from per-string calls. Over-masking is acceptable. Under-detection of an entity that a per-string call would find is a defect that the tests probe with synthetic names in adjacent short values.
- An app can declare personal text as `static_text` on a tool result and bypass masking. The declaration is reviewed app code, and the docs state the restriction as in DCM-PRIV-7.
- JSON round-tripping changes whitespace and key order of the result text, but not its content.
- One failure in the batched pass fails the whole value closed, as one failed string does today.

### Required tests to write

- Batching, with a fake detector:
  - a dict with several detector-requiring values and an untrusted key makes exactly one detector pass;
  - spans land in the right string at the right offsets, including non-ASCII text;
  - no masked range crosses a separator;
  - a batched text above the chunk size uses the DCM-PRIV-7 chunking and budget;
  - any failure fails the whole value with `masking_unavailable` and returns no partial value;
  - a value with a single string sends exactly today's request.
- UUID exclusion: a canonical UUID value causes no detector input, while a UUID embedded in other text is still sent.
- MCP egress:
  - a JSON-object tool result is masked as structure and returned as JSON with the same content apart from masked spans;
  - a non-JSON string is masked as today;
  - a declared `static_text` result path passes unchanged without detector input while a sibling value is masked;
  - the declaration does not apply to another tool;
  - invalid declarations are refused at registration.
- Existing masking, static-text and MCP disclosure tests stay green.

### Required evidence

- The tests above, run in the dcm backend gate.

## B. Implementation map

- Masking walk, detector step, chunking and merge: `src/django_core_micha/assistant/masking.py:76-164` (`mask_value`, `walk`; detector step `:131-143`), `:167-200` (`_detect_spans`).
- Detector client: `src/django_core_micha/assistant/masking_detector.py:28-80`.
- MCP egress: `src/django_core_micha/assistant/mcp_service.py:55-70` (`_mask_egress`), caller `:98-118` (content and sources, serialisation).
- Tool registration: `src/django_core_micha/assistant/hooks.py:7-21` (`ToolSpec`, `ToolResult`), `:40-56` (registry validation).
- Category fields and profile lookup: `src/django_core_micha/assistant/disclosure.py:74` (`_profile`), `:186` (`static_text` in disclosure).
- Existing tests: `tests/test_assistant_masking.py`, `tests/test_masking_chunked_detection.py`, `tests/test_masking_static_text.py`, `tests/test_policy_independent_masking.py`, `src/django_core_micha/assistant/tests/test_mcp_disclosure.py`. New tests: `tests/test_masking_batched_detection.py` (batching, mapping, UUID) and `tests/test_mcp_egress_structure_masking.py` (MCP structure, tool-level static text).
- Docs and release: `docs/design/assistant-masking.md` (~30 static text, ~50 chunking), `CHANGELOG.md`, `pyproject.toml` (3.67.0).
- Environment: PostgreSQL test database from `compose.test-db.yml`; the implementer does not start it. No network access; tests use a fake detector.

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

- Execution, review routing and verification per `orchestrate-codex` for a Tier 3 shared-core change: all lenses including sec_review in round one; the dcm backend gate; minor release (3.68.0).
- Acceptance: `work-orders/DCM-PRIV-10.acceptance.json` (T1 and T2).
- After the release, tell the HRAM Expertenchat (`local_f233ca05-2742-4702-9926-b441d2845065`): hram pins the release, declares the `static_text` result paths of `search_manual` and `search_decisions_log`, and repeats the staging MCP probes (discovery, planning actions, methodology) before the AI-9 live check. Tell the Maana Expertenchat that the release changes MCP egress masking.
- Report back to: `local_1e5f212a-77db-4423-a507-983adf826bc4`.

## Gate record

Finding and measurements by the HRAM Expertenchat 2026-12-12 (staging-hram MCP "Action unavailable.", probes read-only). Direction proposed by the Infra Expertenchat (masking owner): batched leaf detection, UUID exclusion, structure masking of MCP results, tool-level `static_text`; rejected: restricting the detector to some categories, raising timeouts only.
Direction approved by the operator 2026-12-12 (chat reply "dcm-WO wie oben beschrieben schreiben -> kannst du schreiben" in session local_1e5f212a-77db-4423-a507-983adf826bc4).
Gate #1 approved by the operator 2026-12-12 (click in session local_1e5f212a-77db-4423-a507-983adf826bc4, "Freigeben, Übergabetext ausgeben").

## Completion

Part B: accurate (one addition: `action["tool"]` in `invoke_mcp_action` is the `ToolSpec`).

Implemented by codex/gpt-6.1-terra (medium) plus two fix dispatches (fix_defect, medium). Landed as dcm 3.68.0.

Orchestrator pass against Part A: (1) done: one batched pass per structured value with spans clipped per string, canonical-UUID exclusion, MCP JSON results masked as structure, `ToolSpec.static_text` result paths scoped to the invoked tool, invalid declarations refused at registration, docs, CHANGELOG, version. (2) beyond Part A: JSON text with duplicate object keys is masked as a string, never parsed (content would be lost); a category-declared path keeps its configured type over a tool `static_text` (config wins), both documented. (3) not done: no change to detector, timeouts or chunk defaults, as scoped.

Review: round 1 and closing round 2, all five lenses (envelope, regression, duplication, tests, sec_review) on hosted OpenAI routes; sec_review found nothing in both rounds. 8 raised (deduplicated), 6 accepted and fixed (duplicate-key loss, invoke-path test, UUID pattern test, aggregate-bound tests, adjacent-name under-detection probe, UTF-8 boundary test), worst accepted: defect. Rejected: the aggregate 16384/65536 bound on the batched text (fixed by Part A, regression lens raised it in both rounds), config-over-tool precedence (deliberate, documented). Carried (work-orders/carried.md): aggregate-bound regression risk (defect), config-over-tool precedence (nit). Fixes after round 1 and 2 got no further review (round limit). The UTF-8 byte bound coincides with the character bound (4 bytes per code point at most) and is not separately reachable.

Tests: affected set run through tests.py with the repo venv (117 + 207 passed, 0 failed in the last two full runs of the set; acceptance T1 42 tests, T2 21 tests, pass). The tests.py gate file lists two stale units (`.py::tests.test_mcp_egress_structure_masking`, `.py::tests.test_policy_independent_masking`) created by two early runs that used the global pytest (collection error, AppRegistryNotReady); they cannot turn green and keep the gate line RED. Every real test of the set is green. The scratch gate file could not be reset (deletion refused by the auto-mode classifier); infrastructure artifact, not a product failure.

Pre-existing red: the PyPI publish run 48970566989 (head 3f8f4fef, also 3.67.0 run 48965008300) failed in the full suite: `tests/test_test_management_mail_capture.py` (3 tests) and, as follow-on, `tests/test_test_management_safety.py` (3 tests). Cause: DCM-SEC-9 moved the reset mail into a worker thread (`mixins._reset_mail_executor`); the tests asserted in the test transaction right after the request and left late threads behind. Fixed by an autouse fixture that delivers inline in that test file plus a test that pins the deferred production path (test-only, no review round, fix worker). Local: 43 passed (mail capture, safety, abuse bounds). Earlier "none seen" referred to my affected-set runs, which did not include the test_management files. Hook canary: not denied for either implementer run (unverified hook coverage, reported).


<!-- acceptance:begin -->
Acceptance (local-stack, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| DCM-PRIV-10-T1 | T | pass | 2026-12-12 12:45 | .claude/scratch/acceptance-DCM-PRIV-10 @2dfba22+b67e3408; scope backend, 42 tests, batched x2; shared batch wall 67.20s; reported test time 55.57s; files/classes: src.django_core_micha.assistant.tests.test_mcp_disclosure 53.21s, tests.test_assistant_masking 0.18s, tests.test_masking_batched_detection 0.14s, tests.test_masking_chunked_detection 1.19s, tests.test_masking_static_text 0.06s, tests.test_mcp_egress_structure_masking 0.79s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-PRIV-10-T2 | T | pass | 2026-12-12 12:45 | .claude/scratch/acceptance-DCM-PRIV-10 @2dfba22+b67e3408; scope backend, 21 tests, batched x2; shared batch wall 67.20s; reported test time 55.57s; files/classes: src.django_core_micha.assistant.tests.test_mcp_disclosure 53.21s, tests.test_assistant_masking 0.18s, tests.test_masking_batched_detection 0.14s, tests.test_masking_chunked_detection 1.19s, tests.test_masking_static_text 0.06s, tests.test_mcp_egress_structure_masking 0.79s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
<!-- acceptance:end -->