# DCM-PRIV-7 Declared static text and detector-sized calls for long protected strings

## A. Envelope

**Target:** `django-core-micha` on `main`. **Tier 3**: a change inside shared-core to what reaches the PII detector and what leaves masking unchanged.

### Goal and outcome

The central PII detector (WM-INF-189/190) runs one CPU-only model process. Within the default 5 s client timeout it handles about 1000-1500 characters per request. On staging, 2000 characters time out and 2825 characters fail. DCM sends every protected string in one request. A protected payload that carries a long string therefore always fails closed with `protected_content_unavailable`. The reference case is the jg-ferien page assistant: a 2825-character static instructions string, plus event page blocks longer than 1500 characters (JG-AI-11). The operator decided on 2026-12-11 that this becomes a DCM capability for all apps: no detector expansion and no app-only workaround.

Expected outcome:
1. **Declared static text.** An app can declare a field path of a protected category as static text without personal data. DCM passes it on unchanged, without detector call or pattern masking.
2. **Detector-sized calls.** DCM splits a protected string longer than a configured size into overlapping chunks at whitespace. It calls the detector once per chunk, maps the spans back to the original offsets and masks the union. Every entity up to the overlap length is detected as in one call. The masked result is identical in form to today's.

### Scope

- A new semantic field type `static_text` for `ProtectedCategory.fields`, next to the operational types (`booking_date`, `value_date`, `amount`, `currency`).
  - It applies only to an exact declared path (with `"*"` for array positions, as today), and the value there must be a string. Any other value is `invalid_masking_input`.
  - The string is returned unchanged: no detector call, no pattern spans, no name placeholder.
  - Browser input and provider output never set it. Only the app's settings declare it, as for every other field type.
- Chunking of the detector step for strings longer than `DCM_ASSISTANT_MASKING_DETECTOR_CHUNK_CHARS`.
  - The setting defaults to 1200 and must lie between 200 and 4000; any other value is `masking_unavailable`.
  - The overlap between neighbouring chunks is fixed at 100 characters (about 16 words, the same overlap the detector uses between its own windows). Cuts fall on whitespace; a chunk without whitespace inside its limit is cut hard at the limit.
  - Chunks are sent one after another, each under the existing per-request timeout and bounds.
  - Spans are validated per chunk with the existing rules, shifted to the original offsets and merged with the pattern spans by the existing merge, so over-masking at an overlap is allowed.
  - Any chunk failure, malformed response or exhausted total budget fails the whole string closed with `masking_unavailable`; no partial result is used.
- A total budget per string, `DCM_ASSISTANT_MASKING_DETECTOR_TOTAL_TIMEOUT`, defaulting to 30 s and bounded to 1-120 s. Before each chunk it checks the remaining budget, and a chunk never runs past it.
- A string at or below the chunk size produces exactly today's single request: same body, same timeout.
- The existing upper bounds stay: 16384 characters and 65536 UTF-8 bytes per string.
- Docs (`docs/design/assistant-masking.md`: field types, configuration, detector API), `CHANGELOG.md`, minor version bump.

### Non-goals

- The detector service, its limits, model or deployment (webapp-management), and WM-INF-252.
- Parallel chunk requests: the detector serves one inference at a time.
- Changes to profiles, policy enrolment, name restoration, the release check, the disclosure cache or the rotation challenge.
- App settings or app code: jg-ferien declares its static path in its own pin bump.
- Raising the 16384-character or byte bounds.

### Existing capabilities

- Path-typed fields and operational pass-through: `assistant/masking.py` `mask_value`/`walk`.
- Span validation and merge: `_validate_spans`; the merge loop in `walk`.
- Detector client with timeout bounds: `assistant/masking_detector.py`.
- Category registration: `assistant/disclosure.py` `ProtectedCategory`, `DCM_ASSISTANT_PROTECTED_CATEGORIES`.

### Risks

- An app can declare personal text as static and bypass masking. The declaration is reviewed app code, like the operational types. The docs state that `static_text` is only for text the app itself authors.
- A wrong offset shift would mask the wrong characters or leak a span. Tests cover offsets, Unicode and both chunk edges.
- An entity longer than the 100-character overlap that straddles a cut may be split across two chunks, and each part is masked on its own. That over-masks or masks only partially. The docs state the overlap as the guaranteed entity length.
- Total latency grows with the number of chunks. The total budget bounds it, and the disclosure cache prevents repeats for the same content.

### Required tests to write

- `static_text`: a declared string is returned unchanged with no detector call and no pattern masking, even if it contains an email address. Non-string values and undeclared paths are unaffected; array paths with `"*"` work.
- Chunking with a fake detector:
  - a string at the chunk size makes one call with today's body;
  - a 2825-character string makes the expected number of calls, with cuts on whitespace and the 100-character overlap;
  - spans map back to the correct original offsets, including non-ASCII text;
  - an entity straddling a cut is masked completely through the overlap;
  - overlapping duplicate spans merge;
  - a failure, timeout or malformed response in any chunk raises `masking_unavailable`, and no partial value is returned;
  - an exhausted total budget stops before the next call.
- Settings: chunk size and total timeout outside their bounds are refused as `masking_unavailable`. Defaults apply when unset.

## B. Implementation map

- Masking walk, field types and merge: `src/django_core_micha/assistant/masking.py:8-24` (types), `:72-157` (`mask_value`, detector step `:122-131`, merge `:132-148`).
- Detector client and timeout bounds: `src/django_core_micha/assistant/masking_detector.py:28-80`.
- Category registration and caller: `src/django_core_micha/assistant/disclosure.py:33-37` (`ProtectedCategory`), `:154-163` (field types in the cache key, `mask_value` call); second caller `src/django_core_micha/assistant/mcp_service.py:65`.
- Existing tests: `tests/test_assistant_masking.py`, `tests/test_policy_independent_masking.py`. New tests go into `tests/test_masking_chunked_detection.py` (chunking, budget, settings) and `tests/test_masking_static_text.py` (field type).
- Docs and release: `docs/design/assistant-masking.md` (field types ~14 and ~28, configuration ~24, detector API ~32-48), `CHANGELOG.md`, `pyproject.toml` (3.65.0).
- Detector behaviour, read only: `webapp-management/ansible/roles/pii_detector/files/detector_model.py` (128-word windows), `webapp-management/docs/pii-detector-staging.md`.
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

- Execution, review routing and verification per `orchestrate-codex` for a Tier 3 shared-core change: all lenses including sec_review in round one; the dcm backend gate; minor release (3.66.0).
- Acceptance: `work-orders/DCM-PRIV-7.acceptance.json` (T1 and T2).
- After the release, tell the JG Expertenchat (`local_26edfcdf-5981-44a6-8b76-f5059ab61891`): jg pins the release, declares its instructions path as `static_text`, and runs the JG-AI-11/12 staging proof.
- Report back to: `local_1e5f212a-77db-4423-a507-983adf826bc4`.

## Gate record

Direction decided by the operator 2026-12-11 (chat reply "dcm-Fähigkeit (b)" to the JG Expertenchat, recorded in jg-ferien JG-AI-11 Gate record a64cecdc).
Gate #1 approved by the operator 2026-12-11 (click in session local_1e5f212a-77db-4423-a507-983adf826bc4, "Freigeben, Übergabetext"), after the operator's change of the chunk overlap from 200 to 100 characters.

## Completion

Implemented by codex/gpt-6.1-terra (high); one fix dispatch (codex, fix_defect) for round-1 findings. Orchestrator pass: diff does what Part A asked, nothing beyond it; only `masking.py` changed in source (the detector client is untouched).

Review: round 1 and closing round 2, lenses envelope, regression, duplication, tests, sec_review. Round 1: 6 distinct raised; fixed: overlap duplicate spans (name placeholder lost), whitespace-cut test too weak, total-timeout test too weak. Round 2 (closing): no blocker. Carried (work-orders/carried.md): total-budget cancellation leaves the client worker thread to run to its per-request timeout; partial plus full name span from adjacent chunks merges to `[MASKED]` (over-masking); single-request test does not pin the HTTP body. Rejected as by design: first-100-character whitespace is ignored when choosing a cut (needed for the fixed overlap and progress); entities longer than the 100-character overlap may be split (named residual risk in Part A, stated in the docs).

Tests: affected set 42 green (new and neighbouring masking tests) plus 134 green in the seven caller test files (disclosure, protected input/turn flow, MCP). Note for operators: `tests.py` must run with the repo `.venv-test` Scripts first on PATH (POSIX form), otherwise the global pytest imports the installed 3.65.0 package.

Part B: accurate. Pre-existing red: none seen.


<!-- acceptance:begin -->
Acceptance (local-stack, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| DCM-PRIV-7-T1 | T | pass | 2026-12-11 15:30 | .claude/scratch/acceptance-DCM-PRIV-7 @11444e0+3b85dd1b; scope backend, 17 tests, batched x2; shared batch wall 41.61s; reported test time 34.56s; files/classes: tests.test_assistant_masking 0.94s, tests.test_masking_chunked_detection 1.21s, tests.test_masking_static_text 0.05s, tests.test_policy_independent_masking 32.36s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-PRIV-7-T2 | T | pass | 2026-12-11 15:30 | .claude/scratch/acceptance-DCM-PRIV-7 @11444e0+3b85dd1b; scope backend, 22 tests, batched x2; shared batch wall 41.61s; reported test time 34.56s; files/classes: tests.test_assistant_masking 0.94s, tests.test_masking_chunked_detection 1.21s, tests.test_masking_static_text 0.05s, tests.test_policy_independent_masking 32.36s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
<!-- acceptance:end -->