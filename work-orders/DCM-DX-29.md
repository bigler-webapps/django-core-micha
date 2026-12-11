# DCM-DX-29 — sync-secrets keeps the delivery result line that now names the rendered commit

# A. Envelope — addressed to everyone

## Goal & expected outcome
- Ziel: `sync-secrets` reports the per-target result line of an ops delivery again after WM-INF-215.
- Expected outcome: `ops_delivery.py` accepts the label `deliver <app>/<env> -> <host> commit=<12 hex>: <result>` (the `commit=` part optional, so the old form still parses) and the result line reaches the user. The failed form `... commit=<12 hex>: FAILED (<code>)` parses the same way.
- Source of the finding: Infra Expertenchat decision 2026-12-11 (see Completion at webapp-management@21162c79): `deliver_secrets.py` now prints `deliver <app>/<env> -> <host> commit=<sha12>: <result>`; `_RESULT_LINE` in `ops_delivery.py` expects `-> <host>: ` and drops the line.

## Scope + non-goals
- In scope: `_RESULT_LINE` in `src/django_core_micha/scripts/ops_delivery.py` accepts an optional ` commit=[0-9a-f]{12}` between the host and the colon; a test in `tests/test_sync_secrets_ops_delivery.py` for the new form (success and FAILED) and for the unchanged old form; CHANGELOG entry and a minor version bump.
- Non-goals: any other parsing, the CLI in webapp-management, delivery behaviour, other scripts.
- Carried: none.

## Tier · precondition / gate
- Tier 3: shared-core lane (`django-core-micha`), minor release (additive). Effort: 1/10.
- Precondition: WM-INF-215 landed (webapp-management@f2b32b60).

## Risks
- A looser pattern could let an unintended line through to the terminal. The new part is a fixed word plus exactly 12 lowercase hex characters; no other character class widens.

## Required evidence
- New tests: the success line and the FAILED line with `commit=` are kept; a line with a wrong commit shape (11 or 13 hex, upper case, other characters) is still dropped; the old form without `commit=` is kept.
- The existing tests in `tests/test_sync_secrets_ops_delivery.py` stay green.

# B. Implementation map — addressed to the implementer

## B. Implementation map

- `src/django_core_micha/scripts/ops_delivery.py:31-33` `_RESULT_LINE`: the pattern; used at line 124 to keep result lines.
- `tests/test_sync_secrets_ops_delivery.py`: the existing tests for the filter; extend there.
- `pyproject.toml:7` version `3.64.0` becomes `3.65.0`; `CHANGELOG.md` top: add a `## 3.65.0` entry above `3.63.0` style (additive, no migration).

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

Use the configured implementation route per `orchestrate-codex`. Push to `main` needs SLOT from the Infra Expertenchat. After the release: update the global dcm install on the laptop and tell the operator (who updates the desktop and reruns `sync-secrets --staging` for survey_app). Report back to: local_1e5f212a-77db-4423-a507-983adf826bc4.

## Review routing

Tier 3 shared-core: envelope, regression, duplication and tests lenses; the security lens is optional for this output-filter change (line must stay value-free).

## Verification

`tests.py --repo django-core-micha --scope backend --wo DCM-DX-29 --select tests/test_sync_secrets_ops_delivery.py`; acceptance `work-orders/DCM-DX-29.acceptance.json` (T1).

## Register + commit

Register via `wo.py`; landing via `land.py`; minor release 3.65.0 recorded in Completion.

## Gate record

Gate #1: operator hand-over 2026-12-11 (pasted instruction quoting the Infra Expertenchat decision, session local_1e5f212a; in scope of WM-INF-215).

## Completion

- Implemented by codex/gpt-6.1-terra (medium); tests could not run in its sandbox (test PostgreSQL unreachable), run by the Orchestrator. Release 3.65.0 (additive, no migration). Part B: accurate.
- Tests: `tests.py --scope backend --select tests/test_sync_secrets_ops_delivery.py` with the repo venv first on PATH (without it the scope used the older global dcm install and went red): 31 passed, 0 failed (affected set, not scope evidence). T1 pass.
- Review: codex/gpt-6.1-terra (envelope, regression, tests, sec_review) and codex/gpt-6-luna (duplication), 2 rounds. Round 1: 1 raised (tests: no valid commit-bearing unchanged line), accepted, fixed. Round 2 (closing): 1 raised (tests: one single commit identifier for all valid lines), accepted, fixed directly with a second identifier; the fix got no further review (small test-only edit, test rerun green). 2 raised, 2 accepted, worst accepted: defect, carried 0.
- Pre-existing red: none seen. Hook canary unverified (command not found in the implementer sandbox).
- Follow-up after release: update the global dcm install on the laptop; the operator updates the desktop and reruns `sync-secrets --staging` for survey_app.
