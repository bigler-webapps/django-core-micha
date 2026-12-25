# DCM-CHAT-51 — Subscription route over the chat WebSocket: the lazy user

WO-Format: 2

# A. Envelope

## Goal & expected outcome
- Goal: the Claude subscription route works, and decides on the stored account, when the chat WebSocket hands over its lazy user.
- Expected outcome: with the user object that channels `AuthMiddlewareStack` puts into `scope["user"]`, a chat turn of an active superuser completes on `claude_cli`; after a lost superuser flag or a deactivation the same held object is refused.
- Existing capabilities: the one route rule in `assistant/subscription_route.py`; the test support `assistant/tests/subscription_support.py`.

## Scope + non-goals
- In scope: the two places in `subscription_route.py` that read the account through the class of the given object (`_current_user`, `check_subscription_evidence`); tests with the lazy object; patch version 5.12.1 with its changelog entry.
- Non-goals: who may use the route stays as it is; no new setting; `invitations/mixins.py` is left out (checked: its one use of the pattern receives a just created account object, not a request or socket user).
- Carried: none.
- Corrects: DCM-PRIV-14
- Corrects: DCM-CHAT-47

## Tier · precondition / gate
- Tier: 3, an authorization decision changes.
- Precondition: the core write slot from the AUTH coordination (given 2026-12-25); the patch goes on top of 5.12.0.

## Risks
The fix must not open the route further: an anonymous lazy user, a removed account, a demoted or deactivated one stay refused. Every app with a subscription chat takes the change with its next core bump.

## Required evidence
Tests with a lazy user around a stored account, in a new file `assistant/tests/test_subscription_route_lazy_user.py`:
- allowed for an active superuser, for chat and completion;
- refused on the same held object after the superuser flag is removed, after deactivation and after the account is deleted;
- refused for a lazy anonymous user;
- one whole turn on `claude_cli` through the chat consumer behind `AuthMiddlewareStack` completes.

---

# B. Implementation map — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- **Affected:** `src/django_core_micha/assistant/subscription_route.py` (`_current_user`, `check_subscription_evidence`).
- **Caller that passes the lazy object:** `src/django_core_micha/assistant/consumers.py` (`scope["user"]`).
- **Tests:** new `src/django_core_micha/assistant/tests/test_subscription_route_lazy_user.py`; siblings `test_subscription_route_rule.py`, `test_subscription_chat_rule.py`; helpers `subscription_support.py`, `release_support.py`.
- **Release files:** `pyproject.toml` (version), `CHANGELOG.md`.

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.**

## Execution directive
Dispatch through `run-worker.py --wo DCM-CHAT-51 --repo django-core-micha`.

## Review routing
General lenses and `sec_review`, one round.

## Verification
The new test file and the existing subscription and consumer tests; the whole core suite before landing.

## Register + commit
Register row DCM-CHAT-51; landing with `land.py` on `main`.

## Gate record
Gate #1 approved by the operator 2026-12-25 (answer "Core plus neue Version", typed in the HRAM-AI-11 Orchestrator chat on the question how hram gets the fix of the subscription check; the scope described there: change of the authorization check in django-core-micha with independent review, a new patch version on main, hram moved to it on develop, which deploys to staging).

## Completion

**Fault.** `subscription_route.py` read the account through `type(user)`. For the `UserLazyObject` of the chat WebSocket that is the wrapper class, so every chat turn on `claude_cli` ended in `protected_content_unavailable` in an app with a masking declaration. Present since 3.71.0 (the evidence check, DCM-PRIV-14) and in the route rule of DCM-CHAT-47.

**Change.** Both places use `user.__class__`; version 5.12.1. Who may use the route is unchanged.

**Proof against the old code.** With the two lines set back, five of the six new tests failed, the whole turn among them; the sixth refuses an anonymous user in both states. After the review the tests were extended (chat refusal for a deleted and an anonymous account, `AuthMiddlewareStack`, the turn asserts that the guard saw the lazy user); the whole suite then passed with 4650 tests, 7 skipped.

**After the review (self-check).** Those extensions are test-only and within the accepted findings. `pyproject.toml` changes the version number only.


<!-- acceptance:begin -->
Acceptance (tests, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| DCM-CHAT-51-T1 | T | pass | 2026-12-25 15:30 | .claude/scratch/acceptance-DCM-CHAT-51 @05f78e1+e8ace25d; scope backend, 63 tests; wall 8.86s; reported test time 6.69s; files/classes: src.django_core_micha.assistant.tests.test_subscription_route_lazy_user 6.69s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup; wall 17.38s; reported test time 6.73s; files/classes: src.django_core_micha.assistant.tests.test_subscription_route_rule 6.73s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup; wall 32.09s; reported test time 7.14s; files/classes: src.django_core_micha.assistant.tests.test_subscription_chat_rule 7.14s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup; wall 40.06s; reported test time 6.13s; files/classes: src.django_core_micha.assistant.tests.test_subscription_capability 6.13s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
<!-- acceptance:end -->
<!-- closeout:begin -->
Close-out (generated by closeout_render.py from records; edit only outside these markers)

- Tier: 3
- Tests: gate backend: GREEN listed 4651 green 4643 red 0 flaky-known 0 removed 1, removed while red: .py::src.django_core_micha.assistant.tests.test_subscription_route_lazy_user (source: .claude/scratch/test-gate/django-core-micha/DCM-CHAT-51/backend.json)
- Acceptance: 1 pass, 0 fail, 0 unclear (source: django-core-micha/work-orders/DCM-CHAT-51.md, acceptance block)
- Review: agy/gemini-helium-medium, agy/gemini-helium-high · lenses: requirements, engineering, tests, sec_review · 9 raised · 5 accepted · worst accepted: defect (source: .claude/scratch/review-quality/ledger.jsonl, .claude/scratch/review-DCM-CHAT-51-r1/collected.json)
- Findings not accepted: ee411d3e (version not raised: `pyproject.toml` was not among the reviewed paths, it carries 5.12.1); 9f257fe6 (reading through the class of the given account is kept as before, so a proxy account model keeps its own manager); 1cb65edc (cleanup only on a failing connect in one test); 25b81eae (no overall time limit on the test's frame loop, each receive is limited)
- Carried: opened none; resolved none (source: django-core-micha/work-orders/carried.md)
- Runtime/model: agy/gemini-helium-medium, agy/gemini-helium-high
- Part B: accurate
- Lessons learned: the lazy user of channels reports the account class only through `__class__`, so `type(user)` fails on a socket while every test with a plain account passes; a check of a socket path has to use the object the middleware hands over.
<!-- closeout:end -->
