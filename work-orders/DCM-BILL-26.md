# DCM-BILL-26 — Treat "no cost policy yet" as a normal state in the price import

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Ziel: The shared enrollment transport recognises BCO's distinct "no cost policy yet" answer, and `sync_ai_prices` ends successfully in that state, so an app whose Owner has not yet created a cost policy no longer fails its scheduled price import.
- Expected outcome:
  - `django_core_micha.ai_policy.transport` exposes an importable exception `CostPolicyMissing`, a subclass of `RuntimeError`. `EnrollmentTransport._request` raises it only when BCO answers HTTP 404 with a JSON body whose `code` is exactly `cost_policy_missing` (BCO-AI-16). The body read stays bounded; the exception message carries no URL, credential or response body.
  - Every other HTTP error, redirect, timeout or malformed answer keeps raising `RuntimeError("policy_transport_error")` as today, including a 404 without that exact code.
  - `central_token_prices.sync()` lets `CostPolicyMissing` propagate and leaves the stored `CentralTokenPricePolicy` snapshot untouched.
  - `manage.py sync_ai_prices` in that state exits 0 and writes one line: `No central AI cost policy is published for this app yet.` All other failures still end in `CommandError("Central AI token prices could not be imported.")`.
  - A new minor release (3.79.0) of `django-core-micha` with this change is published on PyPI, with its changelog entry.
- Existing capabilities (1-3 lines): `EnrollmentTransport` (`ai_policy/transport.py`), `central_token_prices.sync` and `sync_ai_prices` (DCM-BILL-25); the release procedure used for 3.78.0.

## Scope + non-goals
- In scope: the 404 recognition in the shared transport, the propagation in `central_token_prices.sync`, the success path of `sync_ai_prices`, focused tests, version bump, changelog and release.
- Explicit non-goals / do-not-touch: price validation, snapshot semantics and `price_row`; the AI policy enrollment `get()`/`applied()` flows apart from sharing the transport; `billing/services.py` and its replay check (the carried DCM-BILL-25 rows stay open); any consumer app.
- Carried: none

## Tier · precondition / gate
- Tier: 3 — shared core used by every app's billing, a change in the credentialed transport and a PyPI release. Effort: 3/10.
- Precondition: none for implementation (the contract is fixed in BCO-AI-16: HTTP 404, body `{"code": "cost_policy_missing"}`). MAANA-AI-14 waits for the PyPI release.

## Risks
- Treating any 404 as "no policy" would hide a missing route or a wrong base URL; only the exact body code qualifies.
- Reading an error body must not leak the credential, the URL or unbounded content into logs or exceptions.
- Existing callers that catch `RuntimeError` must keep failing closed; the subclass keeps that true.

## Required evidence
- DCM-BILL-26-T1 (backend) — Transport: 404 with body code `cost_policy_missing` raises `CostPolicyMissing`; 404 with another or no code, 409, 500 and an oversized error body raise `RuntimeError("policy_transport_error")` and not `CostPolicyMissing`; no exception text contains the credential or URL. Extend `src/django_core_micha/billing/tests/test_central_transport.py`.
- DCM-BILL-26-T2 (backend) — `sync_ai_prices` with a transport raising `CostPolicyMissing` exits 0 with the documented line and leaves an existing snapshot unchanged; a generic transport failure still raises `CommandError`. Extend `src/django_core_micha/billing/tests/test_central_token_prices.py`.
- DCM-BILL-26-T3 (backend) — The existing central price tests stay green: `src/django_core_micha/billing/tests/test_central_token_prices.py`, `src/django_core_micha/billing/tests/test_central_transport.py`.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- Shared transport and its HTTP error handling: `src/django_core_micha/ai_policy/transport.py:29` (`EnrollmentTransport._request`, the `except` at `:47`).
- Price import: `src/django_core_micha/billing/central_token_prices.py:76` (`sync`).
- Command: `src/django_core_micha/billing/management/commands/sync_ai_prices.py`.
- Tests: `src/django_core_micha/billing/tests/test_central_transport.py`, `src/django_core_micha/billing/tests/test_central_token_prices.py`.
- Version and changelog: `pyproject.toml:7` (currently 3.78.0) and the repo changelog used for 3.78.0.
- Contract partner: `bigler-consult` BCO-AI-16 (`AppCostView.get`), read only.
- Environment: package test settings as for DCM-BILL-25; no network in tests (injectable opener).

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Use the configured `implementation` entry and the dispatch procedure in `orchestrate-codex/references/phase-dispatch.md`; fallback follows its "Implementation fallback" section. Dispatch only through `run-worker.py --wo DCM-BILL-26 --repo django-core-micha --area backend`.

Launch evidence: <fill per the shared adapter's record>.

## Review routing

Tier 3 per `AGENTS.md` → Reviews, independent review before landing.

## Verification

`tests.py` for DCM-BILL-26-T1..T3 via `acceptance.py`. Publish 3.79.0 on PyPI with the same release procedure as 3.78.0 (DCM-BILL-25) and record the PyPI version in Completion.

## Register + commit

Land with `land.py`; register row with landing SHA, review line and PyPI version. Report SHA and PyPI version to the Expertenchat; MAANA-AI-14 pins this release.

## Gate record

Gate #1 approved by the operator 2026-12-17 (BCO Expertenchat on biglmi: "Ja, drei WOs" for the fix-forward of the Maana staging incident, then "bitte ohne Rückfragen implementieren und bei Bedarf auch die anderen WO im Fahrplan übergeben").

## Completion
