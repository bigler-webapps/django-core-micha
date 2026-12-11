# DCM-PRIV-8 Static text survives the protected-input pass over a protected context

## A. Envelope

**Target:** `django-core-micha` on `main`. **Tier 3**: a change inside shared-core to what reaches the PII detector and what reaches the provider unmasked. Patch release.

### Goal and outcome

DCM-PRIV-7 (3.66.0) added the field type `static_text`. In an assistant turn with a protected submitted message (`input_spec`) and a protected context, `turns.py` prepares the context once with its own categories, where `static_text` applies, and then runs a second `disclosure.prepare` over the JSON-serialised result under the input category. That second pass exists so that a context hook which incorporated the submitted message cannot leak it. Because it treats the whole serialised context as one plain protected string, the declared static text goes to the detector again, in chunks, and every protected field is detected twice. Found by the JG Expertenchat in the JG-AI-11 proof on 3.66.0: the first recorded detector input was the static instructions.

Expected outcome:
1. In a turn with an input spec and a protected context, a string at a path its own payload declared `static_text` reaches the provider unchanged and is never sent to the detector, in either pass.
2. Every other string of that context still passes the input category's masking, as today: plain (non-payload) parts and protected fields alike. A submitted message that a context hook embedded anywhere outside a `static_text` path stays masked.
3. A turn with an input spec and an unprotected context, and a turn without an input spec, behave exactly as today.

### Decision (Infra Expertenchat, 2026-12-11)

- Skipping the second pass whenever the context is protected was considered and rejected: a protected context can carry plain parts outside any payload, and a hook may embed the submitted message there. Only declared `static_text` paths are exempt.

### Scope

- `assistant/turns.py`: the second pass (`input_spec is not None and context_text`) exempts exactly the `static_text` paths of the payloads in a protected context and covers everything else, keeping the fail-closed behaviour (`protected_content_unavailable`).
- Whatever minimal support `assistant/disclosure.py` or `assistant/masking.py` needs to carry the exempt paths from the first pass to the second (for example the first pass returning or recording which output paths were static).
- `CHANGELOG.md` and a patch version bump to 3.66.2 (3.66.1 is taken by DCM-CHAT-37).

### Non-goals

- The masking rules, chunking, budgets, detector client and cache key semantics of DCM-PRIV-7, except where the exempt paths must be carried.
- The order of the two passes, the release checks and the replay verification.
- App code: jg-ferien keeps its JG-AI-11 addendum.

### Risks

- Exempting more than the declared paths would leak the submitted message. Tests pin that a message embedded in a plain part and in a protected field of a protected context stays masked.
- A path mapping error between the payload's own paths and the serialised context. Tests use nested payloads and array paths with `"*"`.

### Required tests to write

- A protected context with a `static_text` path plus an input spec: zero detector calls for the static string in both passes; the provider receives it unchanged.
- In the same turn, the submitted message embedded (a) in a plain part of the context and (b) inside a protected field is masked under the input category.
- An unprotected context with an input spec: unchanged behaviour (the existing second-pass test, or a new one if none exists).
- A failing detector call in the second pass still fails the turn closed with `protected_content_unavailable`.

## B. Implementation map

- Turn flow: `src/django_core_micha/assistant/turns.py:494-542` (protected context detection `:497`, input-spec pass on the message `:530-532`, context first pass `:533-536`, second pass `:537-542`).
- Disclosure: `src/django_core_micha/assistant/disclosure.py:27-37` (`ProtectedPayload`, `ProtectedCategory`), `:50-57` (`contains_protected`), `:131-175` (`prepare`, field types in the cache key, `mask_value` call, JSON round trip).
- Masking: `src/django_core_micha/assistant/masking.py` (`mask_value`, `walk`, `static_text` branch).
- Existing tests to read first: the protected input and turn-flow tests that exercise `protected_input_spec` and `contains_protected` (grep `tests/` for `protected_input_spec`), `tests/test_masking_static_text.py`.
- Docs and release: `docs/design/assistant-masking.md` (field types), `CHANGELOG.md`, `pyproject.toml` (3.66.1).
- Environment: PostgreSQL test database from `compose.test-db.yml`; the implementer does not start it. Tests use a fake detector.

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

- Execution, review routing and verification per `orchestrate-codex` for a Tier 3 shared-core change: all lenses including sec_review in round one; the dcm backend gate on the affected set (masking, disclosure, protected input and turn flow); patch release 3.66.2.
- After the release, tell the JG Expertenchat (`local_26edfcdf-5981-44a6-8b76-f5059ab61891`) directly: jg pins 3.66.2 and continues the JG-AI-11 addendum proof.
- Report back to: `local_1e5f212a-77db-4423-a507-983adf826bc4`.

## Gate record
Gate #1 approved by the operator 2026-12-11 (click in session local_1e5f212a-77db-4423-a507-983adf826bc4, "Freigeben, Übergabetext"); defect reported by the JG Expertenchat from the JG-AI-11 proof on 3.66.0.

## Completion

- Implementer: codex/gpt-6.1-terra effort high (raised from medium: Tier 3 shared-core). Part B: accurate.
- Diff: disclosure.prepare_context returns the concrete static_text paths of the first pass; new protected_context.mask_context swaps those strings for one-time tokens, masks the segments between them under the input category, restores the strings; fail closed as protected_content_unavailable. No static paths, unprotected context and no input spec behave as before.
- Tests: 16 affected tests green (backend scope). New test covers static path, plain-part and protected-field message masking, unprotected context and failing second pass.
- Review round 1: envelope, regression, duplication, tests, sec_review. 3 raised (one rejected: keys along a declared path are trusted by mask_value and never renamed); 2 test-strength findings accepted and fixed. Hook canary: not denied for the implementer, coverage unverified.
- Review round 2 (closing): regression, duplication, sec_review no findings; envelope and tests raised 2 test-strength defects (stub detector does not isolate second-pass masking of the protected field nor pin an email in a plain part vs static). Not blockers: carried in work-orders/carried.md.
- Pre-existing red: none seen.
