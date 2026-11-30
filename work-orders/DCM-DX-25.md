# DCM-DX-25 — Close single-use test-management instances pending disposal

## A. Envelope

Tier 3. Target: django-core-micha on main. Shared test-management slice of BCO-ING-2, approved for the single-use isolated acceptance instances required by ING2-F1 through ING2-F3.

A synthetic browser Owner must retain its real app-level ownership of protected receipt originals until the browser proof finishes. The verified, single-use run then closes to a non-reusable state with its credentials and access revoked. Protected data may remain in the isolated store until the existing official disposal removes the whole instance. The system must distinguish pending disposal from verified full removal.

- Permit the distinct mode only for an explicitly enabled, verified disposable local instance and an authorized application adapter and run. Bind it to server-verified instance and run identity and reject unsupported modes, mismatched ownership, concurrent starts, and a second run or reset. No request flag alone may establish eligibility.
- Invoke the application adapter's one-shot revocation through a bounded contract. The dedicated Owner, its persisted sessions and management access handles must cease to be usable before reporting successful close. Represent retained records and revoked handles accurately. A failed or interrupted close must remain recoverable for safe closure or disposal and must never allow reuse.
- Keep the ordinary adapter contract, normal run/account deletion, reset and recovery unchanged for existing clients. Preserve central acceptance gate files, normal authentication and product permissions. Product rows and the BCO fixture implementation are outside the shared slice.
- Use the existing official disposal path and its verified instance-bound completion evidence. Pending, failed, mismatched or unverifiable disposal is not full cleanup. If a separate central gate change is required to bind evidence, return that scope; no central gate-file changes are authorized by this order. Use a backward-compatible additive schema change if needed. Deploy the shared contract before opt-in; existing consumers keep ordinary mode.

Existing capabilities: DCM has verified activation, isolated test-management services with adapter hooks, recovery state and full instance disposal with resource identity and a completion marker. The BCO test adapter currently closes by deleting run-owned browser users; protected receipt references prevent that on persistent synthetic rows.

Required tests: mode unavailable outside verified isolated runtime; instance/run scope and adapter opt-in; no cross-run or concurrent second run, reset, recovery or handle access; app-session revocation seam and accurate pending state; close retry, failure and interruption without reuse or false proof; no regression in ordinary close/reset/recovery; verified official disposal and interrupted/failed disposal evidence for the same identity. Add no live mail, provider traffic or real credentials.

## B. Implementation map

- `src/django_core_micha/test_management/activation.py`: verified isolated runtime and instance identity.
- `src/django_core_micha/test_management/{services,models,protocol,views}.py`: run lifecycle, adapter surface and truthful management state.
- `src/django_core_micha/scripts/test_management_disposal.py` and `docs/design/test-management.md`: existing isolated instance disposal, completion proof and contract.
- `tests/test_test_management.py`, `tests/test_test_management_safety.py`, `tests/test_test_management_disposal_proof.py`: existing lifecycle, boundary and proof tests.
- `bigler-consult/work-orders/BCO-ING-2.md` at `42c67b9`: parent, required evidence and application ownership contract, read-only.
- Environment: disposable local runtime and normal DCM backend/security scopes. Central workspace scripts and app repositories are outside writable scope.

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

## C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

Follow the configured Tier 3 implementation, independent review, affected backend/security tests and normal compatible DCM release process. Report the exact lifecycle/adapter contract and the successful release before the BCO acceptance adapter adopts it. Record verified official disposal evidence separately from the close response. Work on CHAT-27 belongs to its own scope and is excluded from staging, review and landing here.

## Gate record

Gate #1 approved by the operator 2026-11-30 ("Einmal-Abschlussmodus freigeben" for the verified instance-only closure, revocation, non-reuse and official disposal evidence), recorded in BCO-ING-2 at `42c67b9`. This order is the required shared-contract slice of that approval.

## Completion

- Part B: accurate. First implementation attempt returned blocked without changes; retry `codex/gpt-6.1-terra` high was explicitly requested for the transactional single-use lifecycle and disposal evidence binding. Two test-fix dispatches used `codex/gpt-6.1-terra` medium.
- Independent review rounds 1 and 2 used configured OpenAI envelope, regression, duplication, tests and security lenses. The operator released round 3 on 2026-11-30: the round 2 review was not an explicit patch selection, so the post-closing delta was refused and the corrected snapshot could not be verified. Round 3 uses the explicit own-WO patch.
- The BCO client returns discovery `instance_id` and the run `handle`, accepts create payloads and closes with an empty object. The acceptance runner passes its project handle to specs, retains Playwright reports, and calls official disposal in teardown; invoke one criterion per fresh instance. Record the run/instance association before browser proof and verify the matching project journal and completion marker separately. Cleanup failure is an infrastructure finding, not proof of disposal. Real BCO adapter revocation and official disposal remain to be established by BCO acceptance.
- The first full backend run was invalidated by concurrent test database use and tree changes. The subsequent serial run executed 2,388 tests with zero failures and three skips, but its assembled gate remains incomplete because a previously recorded foreign CHAT-27 test is no longer present. No full cleanup or release is claimed by this evidence.
- Round 3: envelope, regression, duplication and security found nothing; tests found one evidence gap, fixed by `codex/gpt-5.6-terra` medium. The explicit-patch delta's regression and security lenses found nothing. The seven affected tests passed on PostgreSQL via `tests.py`; its assembled backend gate still reports INCOMPLETE (2,389 green, one missing), since the foreign `test_summary_remains_available_for_opt_out_and_is_skipped_for_override` was renamed in CHAT-27 after the initial inventory. No gate-state or foreign-file edits were made.
- Landing and 3.52.0 publication remain blocked until the test-gate inventory can be reconciled through an authorized mechanism and the reviewed patch can be landed. The release is a candidate only.
- Follow-up 2026-11-30: `tests.py --repo django-core-micha --scope backend --select src/django_core_micha/assistant/tests/test_operator_dispatch.py::test_summary_remains_available_for_opt_out_and_override --wo DCM-DX-25` ran the renamed test successfully (1 passed), but the script still returned `RESULT: FAIL`: assembled inventory 2,389 green, one missing old node. `tests.py` exposes no inventory reconciliation option; `test_gate.py` preserves missing nodes on a full rerun. No stored gate result was edited. Landing and release remain blocked pending a sanctioned inventory reconciliation mechanism or restoration of the missing node by its owner.
- Operator approved “Inventar archivieren und vollständig neu prüfen” on 2026-11-30. The one local backend inventory was moved unchanged to `.claude/scratch/test-gate/django-core-micha/DCM-DX-25/backend-archive-20261130-dx25.json`; SHA-256 before and after: `cd4149ebeb20fbc16b286bee996c6da6abb61d87abfb8227bc6bb59013b105cd`. The sanctioned full `tests.py --repo django-core-micha --scope backend --wo DCM-DX-25` then returned PASS: 2,401 listed and green, zero red or missing, three skipped; log `.claude/scratch/tests-django-core-micha-20261130-211245/backend.log`. The former inventory blocker is resolved.
