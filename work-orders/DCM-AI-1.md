# DCM-AI-1 · Support opt-in cacheable prefixes for structured extraction

# A. Envelope

## Goal and expected outcome

- Goal · Allow callers to reuse a stable authorized prefix across structured extraction calls while preserving a distinct per-request target.
- Expected outcome · Existing extraction calls behave as before. Opt-in requests preserve full model context and structured output across supported hits, misses and fallback. Usage reports actual cache accounting when the provider returns it.
- Existing capabilities · Core extraction already has normalized requests and usage, OpenAI and Anthropic drivers, structured validation, cost guard and pricing. Some providers can report cache-read/write usage; current request types expose no reusable-prefix field.

## Scope

- Extend the public normalized extraction request with an optional stable text prefix distinct from the existing dynamic user input. Define unambiguous ordered rendering, eligible text request routes, validation and behavior with modalities. Keep existing request fields and default behavior compatible. The caller ensures project scope and authorization before constructing the request.
- Use provider-supported prefix caching mechanisms on configured eligible routes only, with documented current API constraints. Unsupported modes use complete uncached context or an explicit documented validation error for incompatible inputs. Cache eligibility or a miss never strips the prefix, changes the structured schema, or retries a completed chargeable request. Use the existing provider routing and cost guard.
- Use provider-reported usage to populate normalized cache read/write fields without double-counting input. Track zero/unknown cache evidence conservatively and keep pricing correct. Do not store raw prefix content or application-generated caches in the core; do not request longer-than-authorized provider retention. Avoid logging prefix, credentials or sensitive identity. Use a bounded synthetic comparison only under approved provider routing and budget.
- Document prefix usage, unsupported-route behavior, accounting and compatibility in the public extraction documentation and release notes. Publish a compatible non-major release under the repo's normal flow as the prerequisite for Maana QDA-65. Maana uses authorized full transcripts, but the API must remain domain-neutral.

Excluded · Maana code, application grant/permission decisions, persisted provider caches, larger retention programs, a principal pricing model change or a major release.

## Tier and dependencies

- Repository · `django-core-micha`
- Tier 3 · shared-core extraction and accounting
- Implementation effort · 5/10
- Dependencies · Independent of Maana implementation; the released contract gates MAANA-QDA-65. Current extraction behavior without a prefix remains the default.

## Risks

Unintended extended retention, unsafe routing metadata or dropped context can expose research or alter results. Incorrect provider token accounting can double-count or understate costs.

## API contract

Public contract: add an optional text prefix to `ExtractionRequest`, with stable context placed ahead of dynamic user input. `TokenUsage.cache_read_tokens` and `cache_write_tokens` reflect reported usage and follow existing billable input semantics. The released extraction documentation names the field, supported variants and accounting; Maana QDA-65 pins that version.

## Required evidence

- **DCM-AI-1-T1** · Backend `tests/test_extraction.py` — Request compatibility; supported prefix serialization, unsupported-route complete context, structured output, limits and fallbacks.
- **DCM-AI-1-T2** · Backend `tests/test_extraction.py` — Mock provider hit/miss usage, read/write normalization, pricing and no duplicate charge or replay after a completed response.

# B. Implementation map

## B. Implementation map

- `src/django_core_micha/extraction/types.py`
- `src/django_core_micha/extraction/service.py`
- `src/django_core_micha/extraction/drivers/openai_driver.py`
- `src/django_core_micha/extraction/drivers/anthropic_driver.py`
- `src/django_core_micha/extraction/drivers/_common.py`
- `src/django_core_micha/extraction/cost_guard.py`
- `src/django_core_micha/ai_prices.py`
- `tests/test_extraction.py`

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

Use the configured implementation route and review lenses per `orchestrate-codex`. Record actual routing and any fallback per the playbook.

## Review routing

Apply the configured Tier 3 envelope, regression, duplication and test lenses. Include the security lens for changed authorization, privacy and exposure boundaries and the UI lens for the frontend diff.

## Verification

Run the acceptance protocol and affected regression and permission tests through the designated scripts. Record the affected data, model and policy checks. Verify the final snapshot after any accepted correction.

## Register + commit

Land each reviewed scope on the allowed trunk. Record the named review lenses, scoped evidence, dependencies and landing SHA in the work-order register. Record the implementation handover in this gate record when requested by the operator.

## Gate record

Gate #1 approved by the operator 2026-12-07 (operator request in this Codex chat to record Gate #1 for all nine work orders and provide an ordered handover to one Orchestrator).

## Completion


<!-- acceptance:begin -->
Acceptance (local-stack, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| DCM-AI-1-T1 | T | pass | 2026-12-08 00:14 | .claude/scratch/acceptance-DCM-AI-1 @07b2343+17a9df90; scope backend, 98 tests; wall 6.55s; reported test time 0.88s; files/classes: tests.test_extraction 0.88s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-AI-1-T2 | T | pass | 2026-12-08 00:14 | .claude/scratch/acceptance-DCM-AI-1 @07b2343+17a9df90; scope backend, 98 tests; wall 6.55s; reported test time 0.88s; files/classes: tests.test_extraction 0.88s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
<!-- acceptance:end -->
Application acceptance: approved by the operator on 2026-12-09 in this chat. Technical review and test gates remain independently tracked.

Operator decision 2026-12-09: application accepted; remaining independent reviews waived and the incomplete test gate accepted for landing, as explicitly stated in this chat. The gate contains a stale collection-error entry; acceptance T1 and T2 passed.

Catch-up 2026-12-09 (landed 4c9c81a, release 3.61.0): the waived reviews and the incomplete test gate were run through the ordinary procedures. Test gate: `tests.py --repo django-core-micha --scope backend --wo DCM-AI-1` GREEN, 2743 listed, 0 red; the first run was BLOCKED by the host interpreter (repo `.venv-test` first on PATH fixes it). Review round 1 on the landed diff (base 3a0d24a): codex/gpt-6.1-terra envelope, regression, tests, sec_review; codex/gpt-6-luna duplication. Raised 2 (envelope: no test for a prefix request across the OpenAI upload-purpose fallback; tests: settlement cases too small, the one-cent floor hid a missing `provider_cache_rates`), both accepted as defects and fixed in test files only (`test_openai_prefix_survives_upload_purpose_fallback`; two 100000-token cache cases at 4 and 38 cents). Affected files rerun green. Own pass: the guard's cents table prices Anthropic cache writes only for `claude-sonnet-5`, other models fall back to the input rate (guard under-estimate by up to 1.25x on cache writes, billing table unaffected, reservation buffer covers it); the model name is hard-coded in `cost_guard.py` and `ai_prices.py`. Carried, not fixed.

Part B: accurate. The 3.60.1 changelog and pypdf dependency update were retained when fast-forwarding to the current main.
