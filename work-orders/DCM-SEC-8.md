# DCM-SEC-8 — Shared spreadsheet-safe values for CSV and XLSX exports

Prepared: 2026-12-05. Target repository: `django-core-micha` (`main`). Origin: webapp-management SECURITY_FINDINGS.md S234, S317, S334, S347, S373 (CWE-1236, formula injection in exports). Consumers adopt it in SVA-SEC-1 (survey_app), RMB-SEC-4 (reimbursements), SPX-SEC-35 (spesix) and SCA-SEC-1 (survey_contact_app).

# A. Envelope — addressed to everyone

## Goal & expected outcome

- Goal: one shared, tested way for every app to write user- or model-supplied text into CSV and XLSX exports so that a spreadsheet program never evaluates it as a formula.
- Expected outcome: a public module `django_core_micha.spreadsheet_safety` with two functions, whose import path and names are fixed here because four app work orders depend on them:
  - `csv_safe_value(value)`: returns `""` for `None`; returns numbers (`int`, `float`, `Decimal`, `bool`) and dates unchanged; returns a string unchanged unless its first character is one of `=`, `+`, `-`, `@`, TAB or CR, in which case it returns the string with a leading `'`. A string that is a plain number (for example `-5`, `+3.2`, `.5`) stays unchanged.
  - `write_safe_xlsx_cell(cell, value)`: writes `value` into an openpyxl cell so that numbers, dates and `None` keep their type, and every string is stored as a literal text cell (never a formula), with its text unchanged.
  Both work without importing openpyxl at module import time, so the module is usable on every install of the package. The change ships as a minor release with a CHANGELOG entry. The entry in `webapp-management`'s `SHARED_CAPABILITIES.md` is not part of this WO; the Security chat records it.
- Existing capabilities: survey_app already has this behaviour app-locally (`backend/surveys/services/results_csv_safety.py` `safe_text`, and the text-cell writer in `results_xlsx.py`), proven by SVA-RES-3; spesix has a narrower `_csv_safe` in `backend/claims/exports.py`. They are the behavioural reference; nothing shared exists in either core.

## Why

Five findings in four apps share one defect: exports write strings that start with `=`, `+`, `-` or `@` unchanged. openpyxl stores such a string as a real formula, and Excel or LibreOffice evaluates a CSV cell that starts with them. An anonymous respondent, a project member or a document read by the AI can plant `=HYPERLINK(...)` and exfiltrate neighbouring cells (IBANs, contact data of minors) from the machine of whoever opens the export. A shared helper fixes the class once and lets each app adopt it with a small change.

## Scope + non-goals

- In scope: the new module, its tests, version bump and CHANGELOG.
- Non-goals: no change to any existing dcm export, reader or upload path; no app changes (they are the four consumer WOs); no new dependency; no handling of intentional formulas (callers that write formulas on purpose keep writing them directly); no process-wide patching of `csv` or openpyxl.

## Tier · precondition / gate

- Tier 3: a change inside shared core. Effort 2/10.
- Precondition: none.

## Risks

- Over-escaping would corrupt legitimate data (negative numbers, phone numbers starting with `+` stored as numbers); the plain-number rule and type preservation must hold.
- Under-escaping leaves the class open; the leading-character set above is the minimum.
- A hard openpyxl import would break installs without the `reimbursements` extra; `test_declared_dependencies` must stay green.

## Required evidence

- Scoped tests whose names contain `spreadsheet_safe`, covering: each trigger character on a string is prefixed; plain-number strings, numbers, `Decimal`, dates and `None` are handled as specified; an openpyxl workbook written with `write_safe_xlsx_cell` and read back holds a text cell (data type `s`) with the unchanged text for a `=HYPERLINK(...)` string, and keeps numbers and dates typed.
- The module imports without openpyxl installed (or with openpyxl import blocked in the test).
- `tests/test_declared_dependencies.py` stays green; CHANGELOG entry and version bump present.

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- New module location: `src/django_core_micha/` (top-level package; sibling modules such as `validators/`, `logging_filters.py`).
- Behavioural reference (read only, other repo): `survey_app/backend/surveys/services/results_csv_safety.py` (`safe_text`, `_NUMBER`), `survey_app/backend/surveys/services/results_xlsx.py` (~lines 14-19, text-cell write).
- Dependency declaration and its test: `pyproject.toml` (openpyxl only in the `reimbursements` extra, ~line 48), `tests/test_declared_dependencies.py`.
- Release metadata: `pyproject.toml` (version), `CHANGELOG.md`.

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

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Shared-core lane: configured implementer, writable root `django-core-micha` only. Release follows the normal dcm minor flow (publish from `main`). After landing, report the released version to the Security chat; it hands over the four consumer WOs with that version as their pin floor.

## Review routing

Tier 3 shared core: the configured review lenses concurrently plus `sec_reviewer`, one closing re-run.

## Verification

Per Required evidence, through `tests.py` and `acceptance.py` (`work-orders/DCM-SEC-8.acceptance.json`, criterion DCM-SHEET-01 selects `-k spreadsheet_safe`).

## Register + commit

Register row via `wo.py`; landing SHAs and the released version in Completion.

## Gate record

Gate #1 approved by the operator 2026-12-05 (Security chat, button "Orchestrator starten").

## Completion

Tier 3 · tests: new `spreadsheet_safe` tests plus full dcm backend scope. Implementer codex/gpt-6.1-terra (medium); Orchestrator read the diff against Part A: matches, no scope creep, nothing missing.

- Delivered: `django_core_micha.spreadsheet_safety` with `csv_safe_value` and `write_safe_xlsx_cell` (no openpyxl import at module level), `tests/test_spreadsheet_safety.py` (20 tests), version 3.59.0, CHANGELOG entry. Released version: 3.59.0 (minor).
- Orchestrator edit before review: moved the module-level `openpyxl` import in the test file into the XLSX test via `pytest.importorskip`, so the CSV and no-openpyxl tests also run on installs without the extra.
- Tests: full `backend` scope GREEN (2612 listed, 2612 green, 3 skipped, tree 805bf5c+78975e56); `test_declared_dependencies` included. Acceptance DCM-SHEET-01 (T): pass. Note: the dcm `backend` scope needs `.venv-test/Scripts` first on PATH, otherwise the host site-packages dcm is imported (exit 2/4 BLOCKED).
- pre-existing red: open, `test-management-disposal-proof` scope fails (`test_real_disposal_preserves_other_instance`); it needs the DCM-DX-19 proof-handles file and is unrelated to this diff; not part of the WO's test set.
- Review round 1 (envelope, regression, duplication, tests, sec_review; terra for four lenses, luna for duplication): 2 raised, 0 accepted. Rejected: (1) envelope, openpyxl truncates strings over 32,767 characters and reads an empty string back as `None` -- both are Excel/openpyxl format properties, not fixable by the helper; (2) sec_review, leading line feed not in the trigger set -- the set is the fixed contract of Part A (four consumer WOs and their tests depend on it), no formula evaluation of a LF-led cell is evidenced; flagged to the Security chat as a possible later minor addition. No code change after the review, so no second round was needed.
- Part B: accurate.

<!-- acceptance:begin -->
Acceptance (local-stack, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| DCM-SHEET-01 | T | pass | 2026-12-05 16:45 | .claude/scratch/acceptance-DCM-SEC-8 @805bf5c+78975e56; scope backend, 20 tests; wall 4.40s; reported test time 0.28s; files/classes: tests.test_spreadsheet_safety 0.28s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
<!-- acceptance:end -->