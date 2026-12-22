# DCM-CHAT-48 — OpenAI calls of the core are not stored at the provider

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Goal: no request the core sends to OpenAI is kept there as a stored response. Today every one is: the Responses API stores by default, and neither core driver switches it off.
- Expected outcome:
  - **Both drivers.** Every Responses request of the assistant (chat turns, their tool rounds, titles, summaries, completions) and of the document and receipt extraction asks OpenAI not to store it.
  - **Fixed, not a setting.** No app setting, workload or caller option can switch storage on. A caller that tries it through the extraction passthrough is refused like for the other normalized fields.
  - **Nothing else changes.** Tool rounds, structured output, streaming, usage figures and costs stay as they are. The core already resends the whole input in every round and never refers to a stored response.
  - **Documented.** `docs/design/assistant-chat.md` and `docs/design/structured-extraction.md` state it, including what it does not cover: OpenAI keeps abuse-monitoring logs of up to 30 days regardless.
  - **Release.** Published as the patch version 5.1.3.
- Existing capabilities: `merge_passthrough` already refuses a passthrough that replaces a normalized field.

## Scope + non-goals
- In scope: the two OpenAI drivers with their tests, the two design documents, `CHANGELOG.md`, the version bump.
- Decided: Maana builds no replacement of its own; its direct calls with this option go with MAANA-AI-23, and this WO keeps what MAANA-SEC-5 (S391) had achieved.
- Explicit non-goals / do-not-touch: the Anthropic and subscription routes; Zero Data Retention agreements with a provider; prompt caching; reasoning items in tool rounds (not sent today either); responses already stored; migrations; `work-orders/flakes.jsonl`.
- Carried: none

## Tier · precondition / gate
- Tier: 3 (what of the users' content stays at a third party).
- Effort: 1/10.
- Precondition: none.
- Follow-up: MAANA-AI-23 and JG-AI-15 pin 5.1.3. MAANA-AI-23 cannot land before it: two of its tests require the option.

## Risks
- **A forgotten call.** A third place that calls the provider would keep storing. The two drivers are the only places in `src` that call OpenAI (searched on `main` dc77f89).

## Required evidence
- DCM-CHAT-48-T1: the driver tests assert the option on the request actually sent: a plain turn, every round of a turn with a tool call, a structured completion, and an extraction; an extraction passthrough that sets it is refused. Extend existing driver tests; no new fixtures.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- Assistant driver: `src/django_core_micha/assistant/drivers/openai_api.py:50`-`:57` (the request)
- Extraction driver: `src/django_core_micha/extraction/drivers/openai_driver.py:84`-`:107`; `merge_passthrough` in `src/django_core_micha/extraction/drivers/_common.py:45`
- Tests: `src/django_core_micha/assistant/tests/test_core.py:176` (tool round), `src/django_core_micha/assistant/tests/test_completion_structured.py:233`, `tests/test_extraction.py` (`_openai_client`)
- Docs: `docs/design/assistant-chat.md:56`, `docs/design/structured-extraction.md:9`

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Use the configured `implementation` entry and the dispatch procedure in `orchestrate-codex/references/phase-dispatch.md`; fallback follows its "Implementation fallback" section. Dispatch only through `run-worker.py --wo DCM-CHAT-48 --repo django-core-micha`.

Launch evidence: <fill per the shared adapter>.

## Review routing

Tier 3: general lenses and `sec_review`, concurrently. No frontend.

## Verification

`tests.py --wo DCM-CHAT-48 --select` once after the last fix; acceptance through `acceptance.py`.

## Register + commit

Register through `wo.py`. The version bump to 5.1.3 lands with this WO and the push to `main` publishes it (patch release, normal flow). Confirm the release on PyPI, then report to the BCO Expertenchat and to the MAANA-AI-23 session (`local_7774886d-846e-4930-b990-c29b4b71f1fe`). The foreign change in `work-orders/flakes.jsonl` stays untouched.

## Gate record

## Completion
