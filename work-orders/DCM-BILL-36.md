# DCM-BILL-36 — The team pool pays chat turns, completions and extraction in a bound project

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Goal: every model call the core makes for an app can be paid by the team pool of the project it runs in. In 5.0.0 only calls the app reserves itself can; chat turns, completions and document extraction always charge the user's own tokens. Found by MAANA-AI-23, the pilot of the billing package.
- Expected outcome:
  - **Completions.** `complete` and `acomplete` take an optional `team` (the app's project reference, a string or `None`) and every provider request of the call, repair rounds included, reserves with it.
  - **Extraction.** `extract_document` takes the same optional `team`.
  - **Chat.** The optional setting `DCM_ASSISTANT_BILLING_PROJECT` names a hook `(user, chat) -> str | None` that returns the project reference of a chat. Every provider request of a turn, of its title and of its summary reserves with it, on all three drivers. The reference comes from the app's server side, never from the client.
  - **Failing hook.** When the hook raises or returns something else than a string or `None`, the provider is not called and the request ends with `accounting_unavailable`. It never falls back to the user's own tokens silently. A title or summary that cannot be paid is skipped as today.
  - **Visible fallback.** The app can tell the user that own tokens paid because the pool could not cover the call: the turn JSON, the completion result and the extraction result carry the boolean `pool_fallback` (true when at least one of their requests was paid that way).
  - **Paying source.** A public function of the billing app returns who pays for a user in a project and the balance of that source, with the same answer as `GET team/sources/`. Apps no longer repeat that logic.
  - **Unchanged without use.** An app that passes no `team` and sets no hook behaves exactly as with 5.0.0.
  - **Release.** Published as the minor version 5.1.0.
- Existing capabilities: `ai_guard.reserve(team=...)` with the pool, the fallback and the `pool_fallback` mark on the reservation; `billing.team_service.paying_source`; the hook mechanism of the assistant.

## Scope + non-goals
- In scope: the outcomes above with their tests, `docs/design/billing.md`, `docs/design/assistant-chat.md`, `CHANGELOG.md`, the version bump to 5.1.0.
- Decided: the parameter is named `team` as on `ai_guard.reserve`; the fallback flag is additive in every answer.
- Explicit non-goals / do-not-touch: the rules of who pays (`ai_guard`, `team_service`); receipts (`read_receipts`); ui-core-micha; migrations; the masking and tool authorization of the assistant; every open carried row of the files in scope.
- Corrects: DCM-BILL-29
- Carried: none

## Tier · precondition / gate
- Tier: 3 (billing).
- Effort: 3/10.
- Precondition: django-core-micha 5.0.0 is published (met).
- Follow-up: MAANA-AI-23 pins 5.1.0 and closes its team pool criterion with it.

## Risks
- **A missed call path.** One request without the reference charges the member instead of the team. The guard is a test per path (turn with tool round and repair, title, summary, completion with repair, extraction) on each driver.
- **Wrong payer.** A reference taken from the client would let a member charge a pool for foreign work. The core passes on only what the app's server code returns; membership and binding are still checked by the guard.

## Required evidence
- DCM-BILL-36-T1: the assistant, extraction and billing guard tests with one test per outcome: each call path reserves with the project reference and the pool pays; the pool cannot cover the call, own tokens pay and `pool_fallback` is true in the turn JSON, the completion result and the extraction result; a user outside the team pays with own tokens and `pool_fallback` is false; a raising hook and a hook returning a wrong type make no provider call; without `team` and hook the reservation equals the one of 5.0.0; the public paying source answers like `GET team/sources/`.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- Guard contract (use, do not change): `src/django_core_micha/ai_policy/ai_guard.py:47` (`reserve`), `:114` (`_reserve_for_project`), `src/django_core_micha/ai_policy/models_guard.py:75` (`pool_fallback`)
- Request reservation of the drivers: `src/django_core_micha/assistant/drivers/base.py:84` (`pop_billing`), `:156` (`open_call`); callers `drivers/openai_api.py:20`, `drivers/anthropic_api.py:21`, `drivers/claude_cli.py:124`
- Completions: `src/django_core_micha/assistant/completion.py:19` (`CompletionResult`), `:27`, `:70`-`:104`, `:186`
- Chat: `src/django_core_micha/assistant/turns.py:249` (summary), `:540`-`:548` (turn), `:799` (`turn_payload`); `src/django_core_micha/assistant/title.py:50`; hooks in `src/django_core_micha/assistant/hooks.py:40`
- Extraction: `src/django_core_micha/extraction/service.py:49`, `:90`, and its result type
- Paying source: `src/django_core_micha/billing/team_service.py` (`paying_source`), `src/django_core_micha/billing/team_views.py` (`_source`)
- Tests: `src/django_core_micha/assistant/tests/test_turn_guard_bracketing.py`, `test_completion.py`, `test_completion_structured.py`, `test_generated_title.py`; `tests/test_extraction_guard.py`, `tests/test_ai_guard.py`; `src/django_core_micha/billing/tests/test_team_api.py`
- Docs: `docs/design/billing.md` ("Which tokens pay"), `docs/design/assistant-chat.md` ("App hooks and settings", "Model choice and usage accounting")
- Environment: PostgreSQL for the lock tests.

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Use the configured `implementation` entry and the dispatch procedure in `orchestrate-codex/references/phase-dispatch.md`; fallback follows its "Implementation fallback" section. Dispatch only through `run-worker.py --wo DCM-BILL-36 --repo django-core-micha`.

Launch evidence: <fill per the shared adapter>.

## Review routing

Tier 3: general lenses and `sec_review`, concurrently. No frontend.

## Verification

`tests.py --wo DCM-BILL-36 --select` once after the last fix; acceptance through `acceptance.py`.

## Register + commit

Register through `wo.py`. The version bump to 5.1.0 lands with this WO and the push to `main` publishes it (minor release, normal flow). Confirm the release on PyPI, then report to the BCO Expertenchat and to the MAANA-AI-23 session (`local_7774886d-846e-4930-b990-c29b4b71f1fe`). The foreign change in `work-orders/flakes.jsonl` stays untouched.

## Gate record

Gate #1 approved by the operator 2026-12-22 (BCO Expertenchat, answer "Beide starten"; includes the publication of 5.1.0)

## Completion
