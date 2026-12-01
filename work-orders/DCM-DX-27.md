# DCM-DX-27 Fast password hashing in the test settings

## A. Envelope

**Target:** `django-core-micha` on `main`. **Tier 1** (test configuration only, no product code; the operator approved treating it as Tier 1 on 2026-12-01).

### Goal and outcome

The dcm backend test suite stops spending most of its run time on password hashing. Django 6.1.3 hashes with PBKDF2 at 1,500,000 iterations; a local measurement on 2026-12-01 gave about 1.8 s per hash against 0.025 ms for MD5. The dcm suite creates users or sets passwords in about 260 places across 120 test files, many of them in per-test fixtures. A full backend run took well over 30 minutes on 2026-12-01.

The expected outcome is a markedly shorter full backend run with unchanged test results.

### Scope

- Set `PASSWORD_HASHERS` in `tests/settings.py` to the MD5 hasher only, matching `webapp-template/backend/backend/test_settings.py` and every app derived from it.
- The setting applies to the test settings module only. Package code, the shipped settings helpers and any app's production or development settings stay unchanged.

### Non-goals

- No parallel test execution (`pytest-xdist`), no PostgreSQL tuning in `compose.test-db.yml`, no `--reuse-db`. The operator deferred these until this change has been measured, because they carry database risks that also affect the app suites.
- No change to `tests.py`, `project.yaml` test commands or any gate file.
- No change to tests other than one that the new hasher demonstrably breaks.

### Existing capabilities

The template and the apps already use `PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]` in their test settings. No dcm test refers to a specific hasher, `pbkdf2` or `PASSWORD_HASHERS` (search on 2026-12-01).

### Risks

A test could depend on the hash format of stored passwords. None was found; the full backend scope settles it.

### Required tests to write

None. The change is configuration; the existing full backend scope is the evidence that behaviour is unchanged.

## B. Implementation map

- Affected file: `tests/settings.py` (test settings module named by `DJANGO_SETTINGS_MODULE` in `pyproject.toml` under `[tool.pytest.ini_options]`).
- Reference value: `webapp-template/backend/backend/test_settings.py:27`.
- Environment: PostgreSQL test database from `compose.test-db.yml` (port 55432); the implementer does not start it.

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

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Luna implements (operator standing rule), dispatched per `orchestrate-codex`. Tier 1: no independent review; the Orchestrator reads the diff.

## Coordination with DCM-PRIV-5

DCM-PRIV-5 has uncommitted changes in the same checkout and its full backend gate was running on the shared test database on 2026-12-01. Before running this WO's gate, confirm that no other dcm backend run is active (two runs collide on `test_dcm_test`). Before committing, coordinate with the DCM-PRIV-5 Orchestrator session (`local_9f20ab9b-bea4-4cfc-a84d-f32784409b56`) and stage only this WO's paths.

## Verification

Full backend scope through `tests.py --repo django-core-micha --scope backend --wo DCM-DX-27`, run from an environment where `pytest` resolves to `django-core-micha\.venv-test` (the global interpreter loads an installed copy of `django_core_micha`). Record the wall-clock duration and compare it with the DCM-PRIV-5 gate run `tests-django-core-micha-20261201-215023` (started 21:50) as the baseline. Report both durations.

## Register + commit

Register row, completion with the measured durations, single-line commit, push to `main`.

## Gate record

Gate #1 approved by the operator 2026-12-01 (chat: "Ja, nach PRIV-5" on implementing the test hasher, then "Aber wichtig: Zuerst die Test-Beschleunigung").
## Completion

- Change: `PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]` in `tests/settings.py` (one line). Implemented by codex/gpt-6.1-terra effort medium (configured level-medium chain; the operator's stated preference was Luna).
- Gate: `tests.py --repo django-core-micha --scope backend --wo DCM-DX-27`, run with `.venv-test\Scripts` first on PATH: 2446 tests, 0 failures, 0 errors, 3 skipped, wall-clock 1258 s (about 21 min), tree bc3b35f+8ecbf204 (includes the uncommitted DCM-PRIV-5 files, which changed during the run).
- Baseline `tests-django-core-micha-20261201-215023` (PRIV-5, PBKDF2): started 21:50, ended 22:58 without a result (results null, log cut at about 23% of the tests), so it never completed. Over 68 min covered about a quarter of the suite; a full run extrapolates to roughly 4 h or more. Measured gain: about 68 min for 23% before, 21 min for 100% after.
- Remaining cost is not hashing: the suite still takes about 21 min (database setup and per-test fixtures). xdist, Postgres tuning and reuse-db stay deferred as the WO's non-goals.
- Environment note: `tests.py` resolves `pytest` from PATH. In Git Bash the venv is selected with a POSIX-form prefix, `PATH="/c/Users/.../django-core-micha/.venv-test/Scripts:$PATH"`; the mixed form `C:/...:$PATH` did not take effect and the run was BLOCKED with the global copy (conftest ImportError, same as run 214752).
- Tier 1 self-check: diff does what Part A asks (one line, test settings only); nothing beyond scope; nothing required missing (no tests to write). No test depended on the hash format.
- pre-existing red: none. Part B: accurate.
