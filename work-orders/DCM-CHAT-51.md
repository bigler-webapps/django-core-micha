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
