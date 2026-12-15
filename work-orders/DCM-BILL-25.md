# DCM-BILL-25 — Price token usage from the central BCO token prices

# A. Envelope

## Goal and expected outcome

- Goal: an app enrolled with BCO prices AI token usage with the central token prices the Owner sets in BCO (BCO-AI-15), so a provider price change takes effect within an hour instead of after a platform release. Models without a central price keep the built-in table.
- Expected outcome:
  - A management command `sync_ai_prices` imports the token tariffs of the app's cost policy over the existing enrollment endpoint (`/api/ai-policy/cost-policy/enrollment/`, the BCO-AI-3/-14 contract), with the revision and identity checks the consumer side uses elsewhere: a lower revision or an identity mismatch is refused, and any refusal or invalid content keeps the last imported snapshot. No secret or credential is logged.
  - A tariff entry carries `model`, `revision`, `currency` (USD only), `input_per_million`, `output_per_million` and optionally `cache_read_per_million` and `cache_write_per_million`; a missing cache rate falls back to the input rate as today. A tariff revision of a model never decreases, and a changed price needs a higher revision.
  - Token pricing (`price_usage` and the tariff pin of the metering flow) uses the imported central row for a model when present, without price tiers, and the built-in table otherwise. Settled usage records which basis applied, naming the policy revision and the tariff revision for a central price.
  - An app that is not enrolled, or has no imported snapshot, prices exactly as before. Duration-priced rows (DCM-BILL-23) and an app's own price table wrapper, such as Maana's speech tariffs, keep working.
  - Published as the next DCM minor release with its migration; the release is verified on PyPI with a clean install.
- Existing capabilities: `EnrollmentTransport` (`ai_policy/transport.py`), `sync_ai_policy` (`ai_policy/management/commands/sync_ai_policy.py`), `get_price_table` and `price_usage` (`ai_prices.py`), `pin_tariff` (`billing/metering_prices.py`); Maana's speech tariff import as a consumer example (`maana/backend/maana_billing/speech_tariffs.py`).

## Scope + non-goals

- Scope: `src/django_core_micha` (import command, snapshot storage with migration, price lookup), its tests and the changelog.
- Non-goals: the BCO side (BCO-AI-15); scheduling in apps (MAANA-AI-13 for Maana; other apps with their next pin update); price tiers or non-USD token prices from BCO; speech tariffs (Maana keeps its own import); changing the built-in default prices.
- Carried: none

## Tier and prerequisites

Tier 3 · Effort: 5/10 · shared core, money/billing, schema migration. No prerequisite: the contract fields are fixed in BCO-AI-15; runs in parallel with it.

## Risks

- A wrong central row would misprice every metered call of the app; refusal keeps the last safe snapshot, and a malformed entry never prices at 0.
- Composition with an app's own price table wrapper (Maana's speech tariffs) must not drop either source.

## Required evidence

- DCM-BILL-25-T1 (backend) — Import of a valid policy; lower revision, identity mismatch, non-USD entry, negative or missing price and a changed price without a higher tariff revision refused with the previous snapshot kept; central row used for a listed model including cache rates and recorded as basis; built-in table used for an unlisted model and when no snapshot exists; behaviour unchanged for a non-enrolled app; composition with a wrapping price table. New `src/django_core_micha/billing/tests/test_central_token_prices.py`.
- DCM-BILL-25-T2 (backend) — Existing metering and pricing tests stay green: `src/django_core_micha/billing/tests/test_metering_prices.py`, `src/django_core_micha/billing/tests/test_ai_metering_flow.py`.

## B. Implementation map

- Price table and token pricing: `src/django_core_micha/ai_prices.py:7` (built-in table), `:20` (`get_price_table`), `:46` (`price_usage`).
- Metering tariff pin: `src/django_core_micha/billing/metering_prices.py:22` (`pin_tariff`); usage pricing in `src/django_core_micha/billing/services.py:187`, `:232`.
- Enrollment transport and policy sync pattern: `src/django_core_micha/ai_policy/transport.py:18`, `src/django_core_micha/ai_policy/management/commands/sync_ai_policy.py`, `src/django_core_micha/ai_policy/models.py:4`.
- Consumer example (read only): `maana/backend/maana_billing/speech_tariffs.py:57` (`sync`), `:110` (`SpeechPriceTable`).
- Contract (read only): `bigler-consult/docs/api-contract.md` cost policy section; `bigler-consult/work-orders/BCO-AI-15.md`.
- Evidence: `src/django_core_micha/billing/tests/test_central_token_prices.py`.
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

Use the configured `implementation` entry and the native or CLI adapter in `orchestrate-codex`.

## Verification

Run `work-orders/DCM-BILL-25.acceptance.json` (T rows through `tests.py --repo django-core-micha --scope backend --wo DCM-BILL-25`). Publish the DCM minor only after the WO's review and tests are green; verify the PyPI artifact and a clean install, and record version and workflow evidence in Completion for MAANA-AI-13.

## Gate record

2026-12-15 — Operator decisions in the BCO Expertenchat (BCO/Maana coordination): after MAANA-AI-12, metered transcription needs a speech tariff that BCO had no way to enter; the operator chose a tariff editor as a WO ("Tarif-Eingabe als WO") with a prototype drawn in the Expertenchat, and a scheduled Maana import (MAANA-AI-13). Trial and benefit transcription rights are decided before BCO-AI-9 ("Später, vor BCO-AI-9").
2026-12-15 — Operator revisions before Gate #1: speech prices are one central list under KI-Anbieter, per app only cost limits ("Ja, so umbauen"); revisions are counted up automatically, speech prices are entered per audio hour, routes come from code ("Revisionen werden automatisch hochgezählt", "Stunden wären besser", "Ein neuer Anbieter muss doch sowieso per Code kommen"); token prices are also set centrally in BCO and read by DCM, in one package with BCO-AI-15 ("Mach das bitte zusammen mit BCO-AI-15"): a model without a central price keeps the platform price, the prices sit in a tab "Preise", and the fields are input, output and cache without price tiers.
Package: BCO-AI-15 (bigler-consult) and DCM-BILL-25 (django-core-micha) in parallel, then MAANA-AI-13 (maana) on the published DCM release.
Gate #1 approved by the operator 2026-12-15 (chat reply "Freigeben" to "Gate #1 für BCO-AI-15, DCM-BILL-25 und MAANA-AI-13 freigeben?").

## Completion


<!-- acceptance:begin -->
Acceptance (local-stack, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| DCM-BILL-25-T1 | T | pass | 2026-12-15 20:55 | .claude/scratch/acceptance-DCM-BILL-25 @5dfb8ba+7eed27a8; scope backend, 35 tests, batched x2; shared batch wall 14.16s; reported test time 11.59s; files/classes: src.django_core_micha.billing.tests.test_ai_metering_flow 0.86s, src.django_core_micha.billing.tests.test_central_token_prices 10.59s, src.django_core_micha.billing.tests.test_metering_prices 0.15s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-BILL-25-T2 | T | pass | 2026-12-15 20:55 | .claude/scratch/acceptance-DCM-BILL-25 @5dfb8ba+7eed27a8; scope backend, 65 tests, batched x2; shared batch wall 14.16s; reported test time 11.59s; files/classes: src.django_core_micha.billing.tests.test_ai_metering_flow 0.86s, src.django_core_micha.billing.tests.test_central_token_prices 10.59s, src.django_core_micha.billing.tests.test_metering_prices 0.15s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
<!-- acceptance:end -->
**Landing 1 (code), version 3.78.0, 2026-12-15.** Tier 3 · implementer codex/gpt-6.1-sol (L3, effort high) · one fix dispatch codex/gpt-6.1-sol (L2, effort medium, four round-1 findings).

- Delivered: `billing/central_token_prices.py` (validated snapshot import, `price_row`, request-local `snapshot_scope`), management command `sync_ai_prices`, migration `0023_central_token_prices` (`CentralTokenPricePolicy` singleton with tariff history; `AICostRecord.price_basis`), `ai_prices.get_price_row` / `price_usage_with_basis`, pin in `pin_tariff` (`rates.price_basis`, `tariff_version` = `central:<policy rev>:<tariff rev>:<identity prefix>`), changelog 3.78.0, billing design section.
- Behaviour: import refuses a lower policy revision, identity mismatch, wrong app, non-USD, negative/missing/non-numeric price, price tiers, duplicates and a changed price without a higher tariff revision (history kept for removed models); any refusal keeps the previous snapshot and the command prints no transport detail. Central rows beat the table for a listed model, built-in table otherwise; a wrapping table (Maana speech) keeps its audio routes. Non-enrolled apps do no database read. Settled usage keeps the amount and basis of its `AICostRecord`.
- Tests (repo venv first on PATH, `tests.py --repo django-core-micha --scope backend --wo DCM-BILL-25 --full shared-core`, justified whole-scope run for shared core, money and migration): 3933 tests, 0 failures, 0 errors, 3 skipped, exit 0, tree `5dfb8ba+d73039c1`; includes T1 (`test_central_token_prices.py`) and T2 (`test_metering_prices.py`, `test_ai_metering_flow.py`, unmodified). The gate summary reads INCOMPLETE only because my first, mis-selected attempt wrote one artefact unit `.py::src.django_core_micha.billing.tests.test_central_token_prices` into the gate file (no test has that name; every real node id of the file is green). No hand edit of the gate file. The first attempt also ran without the repo venv on PATH (global site-packages copy imported), which is why it was red.
- Review: round 1 requirements, engineering, tests, sec_review (codex/gpt-6.1-sol): 4 raised after deduplication, 4 accepted, worst defect, all fixed (settlement repricing from a newer snapshot, replay after refresh, per-call snapshot reads, missing `settle_ai_usage` test). Closing round 2 on the corrected diff: requirements no findings, sec_review one finding (same as engineering); 2 raised after deduplication, 2 accepted, none a blocker, both carried (`work-orders/carried.md`): replay tolerance ignores a changed execution surcharge after a refresh, and replay tolerance needs both bases central.
- Part B: accurate (the endpoint path in the contract is `/api/ai-policy/cost-policy/enrollment/`; `transport.get()` points to a different route, so the command uses `_request` as Maana's import does).
- Published version: **django-core-micha 3.78.0** (a minor; no major, no consumer pin set). MAANA-AI-13 pins `django-core-micha==3.78.0` (the next-lower PyPI release was 3.77.0). Code landed as `af85280` (register `77e5a00`) on main.
- Workflow evidence: `publish.yml` run 49633162455 (push of `77e5a00`), conclusion success (pytest on CI, build, PyPI publish).
- PyPI artifact check (JSON API, 2026-12-15): version 3.78.0, `django_core_micha-3.78.0-py3-none-any.whl` (1,232,532 bytes, sha256 `e0c6c2da7e133bf5fdfb1b23af50e476a67477cfa8dd4f2f0f1ec4c0ded1b84b`, uploaded 19:59:46Z) and `django_core_micha-3.78.0.tar.gz` (1,090,279 bytes, sha256 `b5ebe92f9cc36ef4eebdcaef5671313f26b4c66c3079e71e8764a82d0db9dae5`); `latest` = 3.78.0; requires Python >=3.10.
- Clean install: new empty venv, `pip install --no-cache-dir "django-core-micha[billing]==3.78.0"` from PyPI succeeded (the first attempt in the first minute missed the version, the known Simple-index lag); `python -I` check in that venv: dist version 3.78.0, `billing/migrations/0023_central_token_prices.py` and `billing/management/commands/sync_ai_prices.py` present in the wheel, `central_token_prices.py` parses.
- Follow-up for consumers: schedule `sync_ai_prices` at least hourly in the app (MAANA-AI-13 for Maana); apply billing migration 0023 before the first import; set `DCM_AI_POLICY_APP_ID` or `DCM_BILLING_APP`.
