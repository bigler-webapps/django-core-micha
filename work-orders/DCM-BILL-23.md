# DCM-BILL-23 — Duration-priced AI workloads: reserve and settle by audio seconds

# A. Envelope

## Goal and expected outcome

- Goal: the shared AI metering prices, reserves and settles a workload measured in audio seconds, so that apps bill speech transcription through the same account, ledger and CHF accounting path as token workloads.
- Expected outcome:
  - A price table row can declare the unit `audio_second` with a price per audio second, a source currency (USD, EUR or CHF) and a version, next to the existing token rows. A row is either token-priced or duration-priced, never both.
  - An app reserves a duration workload with a reference, a purpose and the maximum audio seconds. The reservation pins the tariff version and FX exactly like a token reservation; a retry under the same reference keeps the pinned price.
  - Settlement takes the measured audio seconds once per reference, charges at most the reserved bound and releases the remainder. A duplicate settlement under the same reference is idempotent; a conflicting one is refused. Reversal unwinds the user charge once.
  - The settlement records the provider-reported duration as an observational control value when the app passes one. It never changes the charge.
  - A duration route without a valid row is refused as unpriced, never charged at zero. An app may still mark its own test provider free by declaring a zero price explicitly.
  - Sub-cent amounts accumulate like token charges, without a one-cent minimum. Team context, trial-first precedence, expiry and account deletion behave as for token reservations.
  - Cost reports and `AICostRecord` carry the duration workload under its purpose with the unit and seconds.
- Existing capabilities: `reserve_ai_cost`, `settle_ai_reservation`, `release_ai_reservation`, `reverse_ai_settlement`, `reconcile_ai_reservations` and `pin_tariff` in `billing/`; the price table in `ai_prices.py`.

## Scope + non-goals

- Scope: duration pricing, reservation, settlement, release, reversal and reporting in DCM billing; the billing design document and changelog; one DCM minor release to PyPI with artifact and clean-install verification.
- Deliberately keeps: every token path, its signatures and results unchanged; the team billing rules of DCM-BILL-21 and DCM-BILL-22.
- Non-goals: provider adapters or audio measurement (app-owned); BCO tariffs (BCO-AI-14); Maana changes (MAANA-AI-12); a major version; consumer pins.
- Carried: none

## Tier and prerequisites

Tier 3 · Effort: 5/10 · money/billing and a shared-core change. Prerequisites: DCM-BILL-21 and DCM-BILL-22 landed.

## Risks

- A duration row read by the token path, or a token row read as duration, would misprice silently; the two kinds must fail closed against each other.
- Additive migration only, if one is needed at all.

## Required evidence

- DCM-BILL-23-T1 (backend) — Reserve, settle below and at the bound, settle above the bound (charged at the bound), release, duplicate and conflicting settlement, reversal, retry with pinned price after a tariff change, unpriced route refused, explicit zero-price row, two sub-cent settlements accumulating, team context refusal, trial-first precedence, observational provider duration stored without effect on the charge, token row refused for a duration reservation and the reverse. New `src/django_core_micha/billing/tests/test_ai_metering_duration.py`; extend `src/django_core_micha/billing/tests/test_metering_prices.py`.
- DCM-BILL-23-T2 (backend) — Existing token metering unchanged: `test_ai_metering_flow.py`, `test_ai_metering_fx_and_tariffs.py`, `test_ai_metering_compatibility.py`.

## B. Implementation map

- Price table and tariff pinning: `src/django_core_micha/ai_prices.py:20`, `src/django_core_micha/billing/metering_prices.py:22`, `:71`, `:79`.
- Reservation, release and reconciliation: `src/django_core_micha/billing/metering.py:51`, `:63`, `:113`, `:129`.
- Settlement and reversal: `src/django_core_micha/billing/metering_settlement.py:13`, `:54`.
- Models and cost records: `src/django_core_micha/billing/models.py`.
- Documentation and release files: `docs/design/billing.md`, `CHANGELOG.md`, `pyproject.toml`.
- Evidence: the test files named under Required evidence, in `src/django_core_micha/billing/tests/`.
- Environment: DCM test interpreter and existing database fixtures; PostgreSQL for concurrency.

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

Run `work-orders/DCM-BILL-23.acceptance.json` (T rows through `tests.py --repo django-core-micha --scope backend --wo DCM-BILL-23`). Publish the DCM minor only after the WO's review and tests are green; verify the PyPI artifact and a clean install, and record version and workflow evidence in Completion for MAANA-AI-12.

## Gate record

2026-12-15 — Operator decisions in the BCO Expertenchat: transcription billing leaves MAANA-AI-8 and becomes its own package of DCM-BILL-23, BCO-AI-14 and MAANA-AI-12 ("Ja, herauslösen und als neue WO anlegen"); a transcription is billed by the measured audio duration, with the provider-reported duration as a control only ("Gemessene Audiodauer"); the first Maana activation (BCO-AI-9) waits for this package ("Nein, Aktivierung wartet"). Order: DCM-BILL-23 and BCO-AI-14 in parallel, then MAANA-AI-12.

Gate #1 approved by the operator 2026-12-15 (BCO Expertenchat: "Gate 1 gegeben", together with "Bitte selbstständig durchgehen"). It covers DCM-BILL-23, BCO-AI-14 and MAANA-AI-12 as committed. Handover order: DCM-BILL-23 and BCO-AI-14 now; MAANA-AI-12 after DCM-BILL-23 is published and MAANA-AI-8 has landed. Release, major version and promotion gates stay in effect.

## Completion


<!-- acceptance:begin -->
Acceptance (local-stack, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| DCM-BILL-23-T1 | T | pass | 2026-12-15 16:33 | .claude/scratch/acceptance-DCM-BILL-23 @4887cc2+da39a3ee; scope backend, 101 tests, batched x2; shared batch wall 24.74s; reported test time 21.14s; files/classes: src.django_core_micha.billing.tests.test_ai_metering_compatibility 0.34s, src.django_core_micha.billing.tests.test_ai_metering_duration 18.81s, src.django_core_micha.billing.tests.test_ai_metering_flow 1.33s, src.django_core_micha.billing.tests.test_ai_metering_fx_and_tariffs 0.50s, src.django_core_micha.billing.tests.test_metering_prices 0.16s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-BILL-23-T2 | T | pass | 2026-12-15 16:33 | .claude/scratch/acceptance-DCM-BILL-23 @4887cc2+da39a3ee; scope backend, 9 tests, batched x2; shared batch wall 24.74s; reported test time 21.14s; files/classes: src.django_core_micha.billing.tests.test_ai_metering_compatibility 0.34s, src.django_core_micha.billing.tests.test_ai_metering_duration 18.81s, src.django_core_micha.billing.tests.test_ai_metering_flow 1.33s, src.django_core_micha.billing.tests.test_ai_metering_fx_and_tariffs 0.50s, src.django_core_micha.billing.tests.test_metering_prices 0.16s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
<!-- acceptance:end -->
**Landing 1 (code), version 3.77.0, 2026-12-15.** Tier 3 · implementer codex/gpt-6.1-sol (L3, effort high) · two fix dispatches codex/gpt-6.1-sol (L2, effort medium).

Built as specified, with these shapes (the commit message and `docs/design/billing.md` "Duration-priced workloads" carry the integration detail):

- Price row `{"unit": "audio_second", "price_per_audio_second", "currency", "version"}`; `pin_duration_tariff` for duration rows, `pin_tariff` and `price_usage` refuse them (`unpriced_route` / `unit_mismatch`), the duration pin refuses token rows.
- `reserve_ai_duration(owner, reference=, purpose=, model=, max_audio_seconds=, ...)` and `settle_ai_duration(owner, reference, audio_seconds=, provider_audio_seconds=None)`. The token calls keep signatures and results; they share the reserve and settle cores. `settle_ai_reservation` on a duration reservation and the reverse raise `ai_unit_mismatch` before any ledger effect.
- Seconds are `int`, `Decimal` or numeric `str` (no float, bool, negative or NaN), canonicalised and bounded (at most 13 integer digits, 9 fractional digits after stripping trailing zeros, 30 significant digits) before any formatting. Idempotency fingerprint covers unit and measured seconds only; the provider duration is stored in `AISettlement.usage` as observation and never changes `actual_pico`/`charged_pico`.
- Additive migration `billing 0022_ai_cost_duration`: `AICostRecord.unit` (default `token`) and `AICostRecord.audio_seconds` (DecimalField 16/3). `record_ai_call(..., audio_seconds=)` records a duration workload (token counts 0, `settlement_status` not_required, USD micros only for an explicit USD duration row, `extra_cost_usd_micros` preserved).
- Reports (operator overview and cost report): additive `audio_seconds` totals and `by_purpose` (purpose, unit, calls, audio_seconds, cost). A `by_model` entry carries `audio_seconds` only when the group holds duration records and `unit` only when it holds nothing else, so token-only output keeps its key set. `reserve_team_cost` is untouched (non-goal).

Review (Tier 3, requirements, engineering, tests, sec_review, all codex/gpt-6.1-sol, fresh instances, no fallback):

- Round 1: 3 raised, 3 accepted (defects): reports lacked the purpose axis; duration `record_ai_call` dropped `extra_cost_usd_micros`; unbounded Decimal exponent in the seconds normaliser (memory). Fixed in one L2 dispatch.
- Round 2 (closing): 5 reported, 4 distinct (one field-overflow finding by two lenses), all accepted defects, no blocker: `audio_seconds` 11 integer digits against 13 accepted; `"1.0000000000"` refused while `1` accepted; two test gaps (sub-millisecond precision, mixed token/duration model group in reports). sec_review: no findings in either round. All fixed in one L2 dispatch after the closing pass, no further review (fixes of findings). Findings are deduplicated totals: 7 raised, 7 accepted, worst accepted: defect, carried 0.
- The full-scope run after round 2 also found one red existing test (`test_operator_endpoints.py`, exact `by_model` key set): the reports now omit duration keys for token-only groups; the test file is unchanged and green.

Tests (the repo's venv first on PATH, `tests.py --repo django-core-micha --scope backend --wo DCM-BILL-23 --full shared-core`, a justified whole-scope run for a shared-core and money change): 3898 tests, 0 failures, 0 errors, 3 skipped, exit 0, tree `3dbfb48+c00c2ed7`; includes T1 (`test_ai_metering_duration.py`, `test_metering_prices.py`) and T2 (the three existing token metering files, unmodified), and `test_billing_migrations.py`. The gate summary reads INCOMPLETE only because the first, mis-selected attempt wrote five artefact units named like `.py::src.django_core_micha.billing.tests.test_ai_metering_duration` into the gate file (no test with that name exists; the real node ids of those five files are all green in the same list). No hand edit of the gate file.

Part B: accurate (line anchors of `metering.py`/`metering_settlement.py` were as listed; the migration name is `0022_ai_cost_duration`).
pre-existing red: none found.

**Release evidence (for MAANA-AI-12):**

- Landing: code commit `ff4fbbbaa3cacfd5f8fa64a5b250403746b4f610`, register commit `4887cc25d5705d92b08f76faa1b3fd08c8edbfbe`, pushed to `main` (fast-forward).
- Published version: **django-core-micha 3.77.0** (a minor; no major, no consumer pin set). MAANA-AI-12 pins `django-core-micha==3.77.0` (the next-lower PyPI release was 3.76.0).
- Workflow: `publish.yml` run 49575296907 on `4887cc2`, success. Steps: decide-to-publish (version increased), install with extras, `pytest -q` in CI against PostgreSQL 18, build, publish to PyPI (all green).
- PyPI artifact check (JSON API, 2026-12-15): version 3.77.0, `django_core_micha-3.77.0-py3-none-any.whl` (1,223,544 bytes, sha256 `d452b6bbc6082c15ea8fec9aace90e6839bbd7da891963fe76c93011c26f0f7f`, uploaded 15:29:05Z) and `django_core_micha-3.77.0.tar.gz` (1,083,240 bytes, sha256 `9f1473f3da1e52c001754995e9763857b72caa034d78d04232d2484cb3e16f36`); `latest` = 3.77.0; requires Python >=3.10.
- Clean install: new empty venv, `pip install --no-cache-dir "django-core-micha[billing]==3.77.0"` from PyPI succeeded; `python -I` import check in that venv: dist version 3.77.0, `billing/migrations/0022_ai_cost_duration.py` present in the wheel, `normalize_audio_seconds("1.0000000000") == "1"`, `pin_duration_tariff` and `exact_duration_amount` work, `price_audio_usage("stt", "3600")` = 360000 USD micros for a price of 0.0001 per second. The Simple index lagged a few minutes behind the JSON API right after publishing (known), the first `pip` attempt in that window missed 3.77.0.
- Consumers: apply the additive migration through billing 0022 (`dcm_billing`). Open follow-ups for the package: none; `reserve_team_cost` does not yet carry duration workloads (non-goal here, add a WO if a team-billed transcription appears).
- Acceptance: `acceptance.py` T1 and T2 pass at `4887cc2`.
