# DCM-CHAT-49 — AI calls without tools reach the provider again, and the first answer does not wait for the import

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Goal: a chat answer, a completion or a chat title that offers no tools works on the API routes again, and a refused protected call can be diagnosed from the log.
- Cause (found in JG-AI-15 on staging 2026-12-23; confirmed in the code and offline with both SDKs): the two API drivers pass `tools` as `None` when there is no tool, and both SDKs then send `"tools": null`. Anthropic answers 400 "tools: Input should be a valid list". Introduced by DCM-CHAT-47 (269bdb7).
- Who is hit: jg-ferien's assistant (it offers no tools), and every completion, because `acomplete` always passes an empty list. That includes Maana's coding rounds on the API route and all generated chat titles. OpenAI's answer to the empty field was not tested; the field goes away there too.
- Second fault, measured on staging 2026-12-23: the first AI call of every server process waits 8 to 10 seconds while the Anthropic package is imported (3836 files, no bytecode in the images), because the import happens inside the call. With two processes per app this hits two people after every deploy. In Maana 10.9 of 13 seconds, in jg-ferien 13.9 seconds passed before the request left.
- Expected outcome:
  - **First answer**: a server process loads the packages of the provider routes the app can use in the background after its start, so that a chat answer does not wait for them. The start of the server, its health check and other requests do not wait for the loading either. Management commands, migrations and tests do not load them. A package that is missing or fails to load changes nothing: the call reports it as today.
  - **Without tools** the request to Anthropic and to OpenAI has no `tools` field at all. With tools it is unchanged.
  - **Diagnosis**: when a provider refuses a protected call, the log line names the driver, the HTTP status and the class of the exception, and nothing the provider or the person wrote. What the caller and the person get to see stays as it is.
  - **Release** as the next free patch version (5.3.2 at the time of writing) with a changelog entry; Maana on `develop` is pinned to it.
- Existing capabilities: `log_provider_error` for unprotected calls; the driver tests with fake clients.

## Scope + non-goals
- In scope: the outcomes above, their tests, the release, the pin in `maana`.
- Explicit non-goals / do-not-touch: the masking and its rules; the closed list of refusal codes (`REFUSAL_CODES`); the subscription route (`claude_cli`); the text the chat shows for a failed protected answer; the pin of jg-ferien (its own chat raises it); any promotion.
- The open rows 6e63980b (DCM-CHAT-47) and 71ae6d8e (DCM-CHAT-46) touch neighbouring files and stay open.
- Corrects: DCM-CHAT-47
- Carried: none

## Tier · precondition / gate
- Tier: 2 (repairs a provider request; no permission, no billing rule, no provider text in the log).
- Effort: 3/10.
- Precondition: none.

## Risks
- **Fakes that accept everything.** The driver tests use fake clients that never build a request, so the fault stayed unseen. The new test looks at the request body the real SDK produces, without network.
- **Loading while a request runs.** The import must not hold up the event loop or the first requests; a call that arrives during the loading waits only for the rest of it.
- **Protected text in the log.** The provider's message can quote the input; it must not be logged. A test proves it.

## Required evidence
- DCM-CHAT-49-T1: with the real SDK client on a fake transport, a call without tools has no `tools` field, for both providers, from a chat turn's driver call and from a completion with an answer schema; a call with a tool still carries it.
- DCM-CHAT-49-T2: a refused protected call logs driver, status and exception class, and neither the provider's message nor any input; the caller still gets `protected_content_unavailable`. The existing logging tests stay green.
- DCM-CHAT-49-T3: a server start triggers the loading once, outside the event loop; a management command does not; a failing import leaves the app usable and the call's own error unchanged.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- Anthropic: `src/django_core_micha/assistant/drivers/anthropic_api.py:43` (request), `:105` (protected log line)
- OpenAI: `src/django_core_micha/assistant/drivers/openai_api.py:51` (request), `:114` (protected log line)
- Logging of unprotected calls: `src/django_core_micha/assistant/drivers/base.py:16`; refusal codes `:52`-`:61`
- Callers without tools: `src/django_core_micha/assistant/completion.py:105`, `assistant/title.py:51`, `assistant/turns.py:256`
- Tests: `src/django_core_micha/assistant/tests/test_driver_logging.py`, `test_completion_structured.py`, `test_protected_provider_disclosure.py`
- Environment: the installed Anthropic SDK takes an `httpx2` client, OpenAI may take `httpx`; both accept a mock transport
- Start of a process: `src/django_core_micha/assistant/apps.py`; apps run `gunicorn -k uvicorn.workers.UvicornWorker --workers 2 backend.asgi:application`, some run daphne
- Where the packages are imported today: `_make_driver` in `src/django_core_micha/assistant/turns.py`; new test `src/django_core_micha/assistant/tests/test_provider_warmup.py`
- Release: `pyproject.toml`, `CHANGELOG.md`

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Use the configured `implementation` entry and the dispatch procedure in `orchestrate-codex/references/phase-dispatch.md`; fallback follows its "Implementation fallback" section. Dispatch only through `run-worker.py --wo DCM-CHAT-49 --repo django-core-micha`.

Launch evidence: <fill per the shared adapter>.

## Review routing

Tier 2: general lenses, concurrently. No frontend in the diff.

## Verification

`tests.py --wo DCM-CHAT-49 --select` once after the last fix; the shared core allows `--full shared-core`. Acceptance through `acceptance.py`.

## Register + commit

- Register through `wo.py`. A push of `pyproject.toml` or `src/**` to `main` publishes at once: push fix, version and changelog together, only own files (`work-orders/flakes.jsonl` is foreign), and confirm the release on PyPI. Patch release, normal flow.
- Report the published version to the BCO Expertenchat at once, before the Maana step: jg-ferien waits for it.
- Maana afterwards, on `develop`: raise the pin, check first that no other session writes there (`work-orders/MAANA-TRN-7.md` is foreign). Then read staging: health 200, `pip show`, and the memory of the backend before and after. No promotion.

## Gate record

Gate #1 approved by the operator 2026-12-23 (coordination chat "Koordination Umsetzung Aufträge": the operator pasted the table of DCM-CHAT-49, UCM-CHAT-38, UCM-BILL-20 and DCM-PRIV-16 with their start order and asked to coordinate the implementation)

2026-12-23 · Operator · decision «releases erst nach Ende der Reihe» (source: chat "Core Expert", relayed to the Orchestrator by that session; not typed into the Orchestrator chat): code, tests and changelog land on `main` without a new version; the release (version), the pin in `maana` and the staging read follow collected at the end of the series (after DCM-BILL-42). These outcomes stay open, none is dropped.

## Completion

Landed without a new version (Gate record 2026-12-23): `pyproject.toml` stays at 5.3.1, the changelog entry is under «Unreleased», `publish.yml` skips the upload. The status is `in-review`.

Open until the end of the series: the release (next free version, changelog heading), the pin in `maana` on `develop`, and the staging read (health 200, `pip show`, backend memory before and after). At that read, also prove on the real server that the loading ran at the start: the worker detection was checked against the gunicorn source (25.3.0: `UvicornWorker` loads the app inside `gunicorn.workers.base.load_wsgi`) and simulated in a test, not run under gunicorn; `maana` runs gunicorn 26.2.0.

Authors: implementation and two fix passes `claude/sonnet` over `claude_api` (the first Codex route failed for credits); three review nits fixed by the Orchestrator in tests. After the closing review only the version bump was taken back and the changelog heading renamed (self-check, no code change).

Behaviour beyond the Envelope wording: the protected-failure line is now logged by `assistant.drivers.base`, not by the per-driver logger; `runserver` is a management command and does not preload; a configured credential source without `driver` preloads both packages.

Findings not accepted, reasons: the missing `maana` pin and release are the held step above; the per-route retry during the loading happens off the event loop and only in the first seconds; the duplicate fork hook cannot start a second thread (`ready()` runs once, `_start` is guarded); the frame walk and missing lock are covered by the single-threaded start; the remaining test remarks do not weaken T1 to T3.

<!-- acceptance:begin -->
Acceptance (tests, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| DCM-CHAT-49-T1 | T | pass | 2026-12-23 10:15 | .claude/scratch/acceptance-DCM-CHAT-49 @6c098c4+082e7b5f; scope backend, 35 tests, batched x3; shared batch wall 18.83s; reported test time 12.63s; files/classes: src.django_core_micha.assistant.tests.test_completion_structured 0.82s, src.django_core_micha.assistant.tests.test_driver_logging 8.41s, src.django_core_micha.assistant.tests.test_protected_provider_disclosure 3.11s, src.django_core_micha.assistant.tests.test_provider_warmup 0.29s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-CHAT-49-T2 | T | pass | 2026-12-23 10:15 | .claude/scratch/acceptance-DCM-CHAT-49 @6c098c4+082e7b5f; scope backend, 31 tests, batched x3; shared batch wall 18.83s; reported test time 12.63s; files/classes: src.django_core_micha.assistant.tests.test_completion_structured 0.82s, src.django_core_micha.assistant.tests.test_driver_logging 8.41s, src.django_core_micha.assistant.tests.test_protected_provider_disclosure 3.11s, src.django_core_micha.assistant.tests.test_provider_warmup 0.29s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-CHAT-49-T3 | T | pass | 2026-12-23 10:15 | .claude/scratch/acceptance-DCM-CHAT-49 @6c098c4+082e7b5f; scope backend, 17 tests, batched x3; shared batch wall 18.83s; reported test time 12.63s; files/classes: src.django_core_micha.assistant.tests.test_completion_structured 0.82s, src.django_core_micha.assistant.tests.test_driver_logging 8.41s, src.django_core_micha.assistant.tests.test_protected_provider_disclosure 3.11s, src.django_core_micha.assistant.tests.test_provider_warmup 0.29s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
<!-- acceptance:end -->

<!-- closeout:begin -->
Close-out (generated by closeout_render.py from records; edit only outside these markers)

- Tier: 2
- Tests: gate backend: GREEN listed 3859 green 3851 red 0 flaky-known 0 (source: .claude/scratch/test-gate/django-core-micha/DCM-CHAT-49/backend.json)
- Acceptance: 3 pass, 0 fail, 0 unclear (source: django-core-micha/work-orders/DCM-CHAT-49.md, acceptance block)
- Review: agy/gemini-helium-medium · lenses: requirements, engineering, tests · 31 raised · 16 accepted · worst accepted: defect (source: .claude/scratch/review-quality/ledger.jsonl, .claude/scratch/review-DCM-CHAT-49-r1/collected.json, .claude/scratch/review-DCM-CHAT-49-r2/collected.json)
- Findings not accepted: 2229d2c6 none-for-rejected already_handled; caaaf993 none-for-rejected by_design; 336ffa9c none-for-rejected incorrect; 8f1234d3 none-for-rejected by_design; 9fb47543 none-for-rejected incorrect; e3202a32 none-for-rejected already_handled; a3b01365 none-for-rejected by_design; 2d51f9f5 none-for-rejected by_design; 34c93a30 none-for-rejected incorrect; 4b2113ee none-for-rejected incorrect; 042c94d4 none-for-rejected by_design; 7dcfac72 none-for-rejected by_design; adcc49b0 none-for-rejected by_design; 2e2408cc none-for-rejected other; e99ef270 none-for-rejected by_design [Judgement: add per-finding reason text]
- Carried: opened 7b03acc3, 5a236999, 96a0a132, ee837de1; resolved none (source: django-core-micha/work-orders/carried.md)
- Runtime/model: agy/gemini-helium-medium
- Part B: accurate
- Lessons learned: name every file Part B lists as a caller in the writer's `--own-path` (`completion.py` was missing and cost a second pass); check the acceptance `select` paths before a worker creates a new test file; the core's tests need `.venv-test/Scripts` first on `PATH`.
<!-- closeout:end -->

Staging read in Maana, 2026-12-23 (closes the open points above):
- Release 5.4.0, then 5.4.1; Maana pins 5.4.1 (`a2bfb12`), `pip show` 5.4.1, `/api/healthz` 200 with `a2bfb12`, database, cache, migrations and config ok.
- The loading at the start runs under gunicorn 27.0.1: both workers have `jiter` (used by both SDKs) mapped about 17 to 23 s after the start without any AI call; with 5.3.1 it was not mapped at all.
- Memory of the backend container: 288.6 MiB with 5.3.1, 358.2 MiB right after the start of 5.4.0, 455 to 461 MiB with 5.4.1. Per worker 156 to 161 MB, 190 MB, 249 MB. A separate process on staging measured +31 MB for openai and +51 MB for anthropic, and both routes are configured. 249 MB fits both packages, 190 MB fits openai alone. That 5.4.0 had only loaded one of them is inferred, not proven; the core change between the two versions is the detector wait alone.
- Staging host at that time: 6.1 GB of 15.6 GB available.
