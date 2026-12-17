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

**Landing 1 (code), version 3.79.0, 2026-12-17.** Tier 3 · tests: backend (T1..T3) · implementer `native/claude-sonnet-5-5` (native writer, last resort).

- Writer route: Codex credits exhausted (reset 02:38Z), Claude subscription at its weekly limit (until 09:00Z), Claude API disabled; `run-worker.py` ended in exit 7. The native writer proof was missing, so I ran `writer-proof.py --route native` (prepare, probe subagent, verify: PROVEN) and then the native writer with the task brief. Import: `RAN: native/claude-sonnet-5-5`. The writer had no shell; tests were run by me.
- Delivered: `ai_policy/transport.py` (`CostPolicyMissing(RuntimeError)`; `_request` raises it only for HTTP 404 with a JSON object body whose `code` is exactly `cost_policy_missing`, error body read bounded at 4096 bytes, fixed message, `from None`, error response closed; every other HTTPError keeps `RuntimeError("policy_transport_error")`), `billing/management/commands/sync_ai_prices.py` (catches it, prints `No central AI cost policy is published for this app yet.`, exit 0), `pyproject.toml` 3.79.0, `CHANGELOG.md`. `central_token_prices.sync()` unchanged: the exception is raised before any write and propagates.
- Tests: `test_central_transport.py` (T1: dedicated exception, 15 non-matching cases incl. 404 other code/no code/non-JSON/oversized, 409, 500, 302, read failure, 4096/4097 boundary, no credential or URL in any message, body closed) and `test_central_token_prices.py` (T2: command exits 0 with the line and snapshot unchanged, no snapshot created, generic failure still `CommandError`). Full backend scope with the repo venv first on PATH, `--full shared-core`: 3952 tests, 0 failures, 0 errors, 3 skipped, exit 0, tree `0084798+aee55e29` (DCM-BILL-25: 3933; +19 new tests). After the review nits the two test files were rerun: 62 tests, 0 failures, tree `0084798+814d73ed`. The gate summary reads INCOMPLETE only because my first, mis-selected attempt (repo venv not on PATH, global site-packages copy imported) wrote two phantom units `.py::src.django_core_micha.billing.tests.test_central_transport` and `...test_central_token_prices` into the gate file; no real test has that name and every real node id is green. No hand edit of the gate file.
- Review: round 1 requirements, engineering, tests, sec_review (agy/gemini-4-hydrogen medium/high; no Codex or Claude route was available): 3 raised, all nits in the tests lens, 2 accepted and fixed by me (error body closed on the generic path, 4096/4097 boundary test), 1 rejected (mocking `_request` follows the file's existing style, the real HTTPError path is covered in the transport tests). Self-check of the two test-only edits: mechanical, no product code, no behaviour added, affected tests rerun green. No second round (nits only).
- Part B: accurate.
- pre-existing red: none seen (full scope green).
- Published version: **django-core-micha 3.79.0** (a minor; no major). Code `2f1726f70e04ba210c0763317bd48a85eb0e268a`, register `de794649da799a808e02606f2fbeba5e9ba2cbef` on main; `publish.yml` run 49951064941 success.
- PyPI artifact check (JSON API, 2026-12-17): `django_core_micha-3.79.0-py3-none-any.whl` (1,234,112 bytes, sha256 `d9177b44b8fb2b56227e4c69eec0f6910d6245a3b1fd89d4086f2422fd378046`, uploaded 01:34:06Z) and `django_core_micha-3.79.0.tar.gz` (1,091,885 bytes, sha256 `57416b1e9053d3dbcf786ea568ba5007378a45f8613057cc5864c43721bfdc19`). Pip's Simple index lagged the JSON API right after the upload (known, see DCM-BILL-25); a later `pip download --no-deps django-core-micha==3.79.0` succeeded and the wheel's `transport.py` and `sync_ai_prices.py` carry the change. The BCO Expertenchat independently verified the PyPI hashes.
- Follow-up for consumers: MAANA-AI-14 pins `django-core-micha==3.79.0`. Foreign path left open: `.tmp_codex_logs/` (untracked Codex review logs of earlier DCM-AUTH-2/3 rounds, owner unknown): propose adding to `.gitignore` or deleting on the operator's yes.
