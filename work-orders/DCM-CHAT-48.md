# DCM-CHAT-48 — OpenAI calls of the core are not stored at the provider

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Goal: no request the core sends to OpenAI is kept there as a stored response. Today every one is: the Responses API stores by default, and neither core driver switches it off.
- Expected outcome:
  - **Both drivers.** Every Responses request of the assistant (chat turns, their tool rounds, titles, summaries, completions) and of the document and receipt extraction asks OpenAI not to store it.
  - **Fixed, not a setting.** No app setting, workload or caller option can switch storage on. A caller that tries it through the extraction passthrough is refused like for the other normalized fields.
  - **The calls stay otherwise unchanged.** Tool rounds, structured output, streaming, usage figures and costs stay as they are. The core already resends the whole input in every round and never refers to a stored response.
  - **Reset date of the monthly cap.** `usage_state` (the function and the field of the billing `me/` answer) also carries `resets_on`: the first day of the next month as a plain calendar date (`YYYY-MM-DD`), in the same time zone as the month of the cap ledger. It is always present, also without a configuration. Today an app can say that the cap is reached but not from when it is free again; the adopted Maana prototype shows that date. All other keys stay as they are.
  - **Documented.** `docs/design/assistant-chat.md` and `docs/design/structured-extraction.md` state it, including what it does not cover: OpenAI keeps abuse-monitoring logs of up to 30 days regardless. `docs/design/billing.md` lists the new key.
  - **Release.** Published as the patch version 5.1.3.
- Existing capabilities: `merge_passthrough` already refuses a passthrough that replaces a normalized field.

## Scope + non-goals
- In scope: the two OpenAI drivers and `usage_state` with their tests, the three design documents, `CHANGELOG.md`, the version bump.
- Decided: Maana builds no replacement of its own; its direct calls with this option go with MAANA-AI-23, and this WO keeps what MAANA-SEC-5 (S391) had achieved.
- Decided: the reset date comes from the core, because the core decides when the month ends; no app calculates it.
- Explicit non-goals / do-not-touch: caps, the ledger and the admission of calls, with the open carried rows of `ai_guard.py` (07e8763f, 3aaa7624, 08123c06, f0f77db4, a7badfd1, 2e60b752); ui-core-micha, whose subscription page keeps its own date for now; the Anthropic and subscription routes; Zero Data Retention agreements with a provider; prompt caching; reasoning items in tool rounds (not sent today either); responses already stored; migrations; `work-orders/flakes.jsonl`.
- Carried: none

## Tier · precondition / gate
- Tier: 3 (what of the users' content stays at a third party).
- Effort: 2/10.
- Precondition: none.
- Follow-up: MAANA-AI-23 and JG-AI-15 pin 5.1.3. MAANA-AI-23 cannot land before it: two of its tests require the option, and its notice about a reached cap shows the date.

## Risks
- **A forgotten call.** A third place that calls the provider would keep storing. The two drivers are the only places in `src` that call OpenAI (searched on `main` dc77f89).

## Required evidence
- DCM-CHAT-48-T1: the driver tests assert the option on the request actually sent: a plain turn, every round of a turn with a tool call, a structured completion, and an extraction; an extraction passthrough that sets it is refused. Extend existing driver tests; no new fixtures.
- DCM-CHAT-48-T1 also covers `resets_on`: in December it is the first of January of the next year, and close to midnight at the end of a month it follows the server's time zone, not UTC.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- Assistant driver: `src/django_core_micha/assistant/drivers/openai_api.py:50`-`:57` (the request)
- Extraction driver: `src/django_core_micha/extraction/drivers/openai_driver.py:84`-`:107`; `merge_passthrough` in `src/django_core_micha/extraction/drivers/_common.py:45`
- Tests: `src/django_core_micha/assistant/tests/test_core.py:176` (tool round), `src/django_core_micha/assistant/tests/test_completion_structured.py:233`, `tests/test_extraction.py` (`_openai_client`)
- Reset date: `src/django_core_micha/ai_policy/ai_guard.py:260` (`usage_state`), `src/django_core_micha/ai_policy/cap_ledger.py:17` (`month_start`), `src/django_core_micha/billing/views.py:49`; tests `tests/test_ai_guard.py:136` and `:246` compare the whole answer
- Docs: `docs/design/assistant-chat.md:56`, `docs/design/structured-extraction.md:9`, `docs/design/billing.md:66`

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

Gate #1 approved by the operator 2026-12-22 (BCO Expertenchat, answer "Freigeben, starten" to the version with both outcomes, 88724db; includes the publication of 5.1.3)

## Completion
