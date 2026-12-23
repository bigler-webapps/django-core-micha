# DCM-CHAT-49 — AI calls without tools reach the provider again

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Goal: a chat answer, a completion or a chat title that offers no tools works on the API routes again, and a refused protected call can be diagnosed from the log.
- Cause (found in JG-AI-15 on staging 2026-12-23; confirmed in the code and offline with both SDKs): the two API drivers pass `tools` as `None` when there is no tool, and both SDKs then send `"tools": null`. Anthropic answers 400 "tools: Input should be a valid list". Introduced by DCM-CHAT-47 (269bdb7).
- Who is hit: jg-ferien's assistant (it offers no tools), and every completion, because `acomplete` always passes an empty list. That includes Maana's coding rounds on the API route and all generated chat titles. OpenAI's answer to the empty field was not tested; the field goes away there too.
- Expected outcome:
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
- Effort: 2/10.
- Precondition: none.

## Risks
- **Fakes that accept everything.** The driver tests use fake clients that never build a request, so the fault stayed unseen. The new test looks at the request body the real SDK produces, without network.
- **Protected text in the log.** The provider's message can quote the input; it must not be logged. A test proves it.

## Required evidence
- DCM-CHAT-49-T1: with the real SDK client on a fake transport, a call without tools has no `tools` field, for both providers, from a chat turn's driver call and from a completion with an answer schema; a call with a tool still carries it.
- DCM-CHAT-49-T2: a refused protected call logs driver, status and exception class, and neither the provider's message nor any input; the caller still gets `protected_content_unavailable`. The existing logging tests stay green.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- Anthropic: `src/django_core_micha/assistant/drivers/anthropic_api.py:43` (request), `:105` (protected log line)
- OpenAI: `src/django_core_micha/assistant/drivers/openai_api.py:51` (request), `:114` (protected log line)
- Logging of unprotected calls: `src/django_core_micha/assistant/drivers/base.py:16`; refusal codes `:52`-`:61`
- Callers without tools: `src/django_core_micha/assistant/completion.py:105`, `assistant/title.py:51`, `assistant/turns.py:256`
- Tests: `src/django_core_micha/assistant/tests/test_driver_logging.py`, `test_completion_structured.py`, `test_protected_provider_disclosure.py`
- Environment: the installed Anthropic SDK takes an `httpx2` client, OpenAI may take `httpx`; both accept a mock transport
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
- Maana afterwards, on `develop`: raise the pin, check first that no other session writes there (`work-orders/MAANA-TRN-7.md` is foreign). Then read staging: health 200 and `pip show`. No promotion.

## Gate record

## Completion
