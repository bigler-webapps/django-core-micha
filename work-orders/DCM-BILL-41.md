# DCM-BILL-41 — Each app declares whether its AI costs something

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Goal: whether people pay for AI is a decision of the app, not a side effect of the catalogue in BCO.
- Today: an app sells as soon as the served catalogue has an entry, and is free as soon as it is empty. The rest does not follow: with an empty catalogue a person of the group "user" in Maana pays nothing for AI, but has no feature, cannot write and cannot buy.
- Expected outcome:
  - **One declaration** in the settings of the app, `DCM_AI_PAID`, true or false, without a value false. It is the same in staging and production and is not an environment variable.
  - **Paid app**: a person of the group "user" pays every AI call with tokens and has the features of the subscription, team or trial. An empty catalogue changes nothing about that: a call without tokens is refused, never free.
  - **Free app**: everybody has all declared features and full access, AI runs up to the monthly limit of the group. The app offers nothing for sale and refuses a purchase and a trial, also when BCO holds a catalogue for it.
  - **Privileged people and operators** stay free in both cases, as today.
  - **A change from paid to free** loses nothing: a running subscription is still shown and can be cancelled, and its state is still read from BCO. Tokens stay on the account and are not used.
  - **Wrong setup is refused at the start**: a paid app without the billing app, or a value that is neither true nor false.
  - **Landing** without a new version. The changelog entry under "Unreleased" says in its first line that an app that sells has to declare it. The shared version follows with DCM-BILL-42; there Maana declares itself paid in the same commit that raises its pin.
- Existing capabilities: the guard's one question whether the app sells, `usage_state` with `pays_with_tokens` (read by Maana and the shared page), the free groups in `access_state` and `resolve_effective_billing`.

## Scope + non-goals
- In scope: the outcomes above in `django-core-micha`, their tests and documentation, the changelog entry.
- Explicit non-goals / do-not-touch: the version in `pyproject.toml`; `maana`; BCO (the catalogue, limits and models stay there); the shared interface; which functions an app gates; the pins of the other apps (they stay free without a change); any promotion.
- The open rows of `ai_guard.py` from DCM-BILL-27, 29, 37 and 40 stay open.
- Carried: none

## Tier · precondition / gate
- Tier: 3 (billing).
- Effort: 4/10.
- Precondition: DCM-PRIV-16 has landed (one writer at a time in this repo).

## Risks
- **An app that sells and forgets the declaration becomes free**, up to the monthly limit per person. Only Maana sells today; its declaration comes with the pin in DCM-BILL-42 and is checked on staging there.
- **Free must not mean unguarded**: limits, released models and masking stay in force.

## Required evidence
- DCM-BILL-41-T1: all four combinations of paid or free with an empty or a filled catalogue, for the groups user, privileged and operator: who pays, which features, which access, what is on offer, whether purchase and trial are refused.
- DCM-BILL-41-T2: a running subscription in an app that became free is shown, synchronised and can be cancelled; its tokens stay.
- DCM-BILL-41-T3: the checks at the start refuse a paid app without the billing app and an invalid value; the existing tests of guard and billing stay green.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- Where the catalogue decides today: `src/django_core_micha/ai_policy/app_config.py:143`, `:252` (`sells`); used in `ai_policy/ai_guard.py:112`, `:324`, `:333` and `ai_policy/checks.py:63`
- Free groups, features and access: `src/django_core_micha/billing/services.py:56`, `:75` (`access_state`); `src/django_core_micha/billing/effective.py` (`resolve_effective_billing`, `require_purchase_permission`)
- What is on offer: `src/django_core_micha/billing/purchase_catalogue.py:20` (`entries`), `billing/views.py:45`, `billing/trial.py:58`
- Reading of purchases: `src/django_core_micha/billing/purchase_sync.py`
- Tests: `tests/test_ai_guard.py`, `tests/test_ai_policy_only_install.py`, `src/django_core_micha/billing/tests/`; new test `src/django_core_micha/billing/tests/test_paid_declaration.py`
- Reader of the state in Maana (read only): `backend/maana_billing/views.py:35`, `backend/qda/coding_metering.py:74`
- Documentation: `docs/`, `CHANGELOG.md`

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Use the configured `implementation` entry and the dispatch procedure in `orchestrate-codex/references/phase-dispatch.md`; fallback follows its "Implementation fallback" section. Dispatch only through `run-worker.py --wo DCM-BILL-41 --repo django-core-micha`.

Launch evidence: <fill per the shared adapter>.

## Review routing

Tier 3: general lenses and `sec_review`, concurrently. No frontend in the diff.

## Verification

`tests.py --wo DCM-BILL-41 --select` once after the last fix; the shared core allows `--full shared-core`. Acceptance through `acceptance.py`.

## Register + commit

- Register through `wo.py`, status `in-review` until the shared release. `pyproject.toml` keeps its version: `publish.yml` uploads only a version higher than the one on PyPI. Push code, tests and changelog, only own files (`work-orders/flakes.jsonl` is foreign), and confirm in the run of `publish.yml` that the upload was skipped.
- No step in `maana`; it follows with DCM-BILL-42.

## Gate record

Gate #1 approved by the operator 2026-12-23 (chat of the BCO Expertenchat: "DCM-BILL-24 kannst du Core Expert übergeben"; the number is a slip, DCM-BILL-24 is done and DCM-BILL-41 was the order presented in the two messages before; up to Maana on staging).

Confirmed by the operator 2026-12-23 in the chat "Core Expert": "ja, DCM-BILL-41 war gemeint".

2026-12-23 · Operator · decision "releases erst nach Ende der Reihe" (chat "Core Expert"): code, tests and changelog land on `main` without a new version; one shared version, the pin in `maana` and the staging checks of DCM-CHAT-49, DCM-PRIV-16, DCM-BILL-41 and DCM-BILL-42 follow with DCM-BILL-42. Parts A to C were adapted to this by the coordinating chat before the start.

## Completion
