# DCM-BILL-37 — Transcriptions are admitted, a refused payment names its reason, an app can limit the subscription route per chat

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Goal: three gaps of the 5.x billing core that the pilot MAANA-AI-23 found are closed: an app can transcribe, a user learns why an AI call was refused, and an app can keep chats about other people's data off the operator's Claude subscription.
- Expected outcome:
  - **Speech routes.** `ai_guard.reserve` with `max_audio_seconds` admits a speech route that has an audio price in the app configuration. Today it refuses every one with `model_not_released`, because the central configuration serves speech routes under `prices` only, never under `models`. The whole life of such a call works: reserve, settle with measured seconds, release, payment by cap, own tokens or team pool, and its cost record.
  - **Still refused.** A speech route without an audio price is refused as `unpriced_route`. A language model that is not released stays refused as `model_not_released`, also when it has a price or is asked for with `max_audio_seconds`. An app that is not served stays refused.
  - **Reason of a refusal.** When a protected completion or a protected chat turn fails because the call could not be admitted or paid, the caller gets that code: `not_served`, `model_not_released`, `monthly_cap_reached`, `insufficient_tokens`, `unpriced_route`, `accounting_unavailable`, `quota_exceeded`. Today they all arrive as `protected_content_unavailable`. This holds for the raised error, the stored turn and the turn frame.
  - **Protection unchanged.** Every other failure of a protected call stays `protected_content_unavailable`. No text, trace, provider detail or exception message leaves with the code, and a lost access is still reported as lost access.
  - **Subscription route per chat.** The optional setting `DCM_ASSISTANT_SUBSCRIPTION_ALLOWED` names a hook `(user, chat) -> bool`. It can only narrow: the route needs what it needs today (superuser, `operator_subscription`, own chat) and, where the hook is set, its `True` as well.
    - Refused by the hook, a claude-family model runs on the API route under the operator's cap, for the turn, its title and its summary alike. The chat stays usable and the refusal is no error.
    - The hook is asked again wherever the evidence of a running call is checked today. When its answer changes during a call, the call ends as it does today when the evidence lapses; the next turn uses the API route.
    - A hook that raises or returns something else than a bool counts as a refusal.
    - Without the hook everything behaves as with 5.1.0. Completions an app starts itself have no chat and stay the app's own decision.
  - **Release.** Published as the patch version 5.1.1.
- Existing capabilities: `subscription_route.check_subscription_evidence` and its guard, the hook mechanism of the assistant; `guard_pricing.worst_case` and `is_audio` already price speech routes; `AIUsageDenied.code` and `DriverError.code` already carry the reason up to the protected wrapping.

## Scope + non-goals
- In scope: the outcomes above with their tests, `docs/design/billing.md`, `docs/design/assistant-chat.md`, `docs/design/assistant-masking.md`, `CHANGELOG.md`, the version bump.
- Decided: the codes that pass are a closed list; a new code is hidden until it is added there. The core offers the hook and knows no project; which chats it allows is the app's rule (Maana: the operator's own projects, stated in MAANA-AI-23).
- Explicit non-goals / do-not-touch: the BCO contract; prices and caps; the masking, disclosure and access checks themselves; who may use the subscription route apart from the hook; the removed setting `DCM_ASSISTANT_SUBSCRIPTION_EVIDENCE` stays removed; ui-core-micha; migrations; every open carried row of the files in scope.
- Corrects: DCM-BILL-27
- Corrects: DCM-BILL-31
- Carried: none

## Tier · precondition / gate
- Tier: 3 (billing, what a protected call reveals, and which route carries a chat's data).
- Effort: 3/10.
- Precondition, met on 2026-12-22: DCM-BILL-36 is on `main` and dcm 5.1.0 is released.
- Follow-up: MAANA-AI-23 pins 5.1.1 and sets the hook to its own rule.

## Risks
- **Opened too far.** Admitting by price alone would let an unreleased language model through. Only a route whose price is an audio price is admitted that way.
- **Leak through the reason.** Passing codes by a pattern instead of the closed list could expose provider or content details on protected calls.
- **A forgotten path.** A title or summary that ignores the hook would send the content of a refused chat to the subscription although the chat itself does not.

## Required evidence
- DCM-BILL-37-T1: the guard and assistant tests with one test per outcome: a speech route in `prices` only is reserved, settled and released for a free group, own tokens and a team pool; an unpriced speech route and an unreleased language model with a price are refused; each listed code survives a protected completion and a protected turn including the stored turn and the frame; an unlisted code, a provider error with content in its message and a lost access behave as before. For the hook: refused, the turn, the title and the summary of a chat make no call on the subscription route and run on the API route under the cap; allowed, they run as today; an answer that changes during a call ends it; a raising hook and a wrong return type refuse; the hook cannot open the route for a user who is not a superuser or with the switch off. The configuration fixtures have the shape BCO serves: speech routes under `prices` only.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- Admission: `src/django_core_micha/ai_policy/ai_guard.py:47` (`reserve`, the check on `config.model`), `:202` (family of the cost record), `:246` and `:252` (price cards)
- Pricing: `src/django_core_micha/ai_policy/guard_pricing.py:33` (`is_audio`), `:41` (`worst_case`), `:58` (`cost`)
- Configuration shape: `src/django_core_micha/ai_policy/app_config.py:86`-`:102`; the serving side for reference `bigler-consult/backend/ai_providers/app_config_prices.py:97`
- Protected completion: the two handlers at the end of `acomplete` in `src/django_core_micha/assistant/completion.py`
- Protected turn: the last `except Exception` handler of the turn in `src/django_core_micha/assistant/turns.py`
- Where the codes arise: `open_call` in `src/django_core_micha/assistant/drivers/base.py`; the documented list in `docs/design/assistant-chat.md` ("Allowed error codes")
- Subscription route: `src/django_core_micha/assistant/subscription_route.py` (`route_open`, `check_subscription_evidence`, `SubscriptionGuard`), `model_choice.py:42`-`:85`; callers `turns.py:87`-`:115`, the summary in `turns.py`, `title.py` (`_route`), `completion.py` (`acomplete`), `views.py:63`-`:147`; hooks `hooks.py:40`
- Docs: `docs/design/assistant-masking.md` ("Claude subscription route"), `docs/design/assistant-chat.md` ("App hooks and settings")
- Tests: `tests/test_ai_guard.py`; `src/django_core_micha/assistant/tests/test_subscription_route_rule.py`, `test_subscription_chat_protection.py`, `test_generated_title.py`; `src/django_core_micha/assistant/tests/test_subscription_completion_protection.py`, `test_protected_turn_flow.py`, `test_protected_provider_disclosure.py`
- Environment: PostgreSQL for the lock tests.

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Use the configured `implementation` entry and the dispatch procedure in `orchestrate-codex/references/phase-dispatch.md`; fallback follows its "Implementation fallback" section. Dispatch only through `run-worker.py --wo DCM-BILL-37 --repo django-core-micha`.

Launch evidence: <fill per the shared adapter>.

## Review routing

Tier 3: general lenses and `sec_review`, concurrently. No frontend.

## Verification

`tests.py --wo DCM-BILL-37 --select` once after the last fix; acceptance through `acceptance.py`.

## Register + commit

Register through `wo.py`. The version bump to 5.1.1 lands with this WO and the push to `main` publishes it (patch release, normal flow). Confirm the release on PyPI, then report to the BCO Expertenchat and to the MAANA-AI-23 session (`local_7774886d-846e-4930-b990-c29b4b71f1fe`). The foreign change in `work-orders/flakes.jsonl` stays untouched.

## Gate record

Gate #1 approved by the operator 2026-12-22 (BCO Expertenchat, answer "Freigeben"; includes the publication of 5.1.1)

Operator amendment 2026-12-22 (Operator): the subscription route per chat is added; source: BCO Expertenchat, answer "Nur eigene Projekte" to the question in which Maana projects the operator's chat may run over the Claude subscription; corrected the same day by "Ungeteilt ist eine falsche Annahme": own projects, not only unshared ones.

## Completion
