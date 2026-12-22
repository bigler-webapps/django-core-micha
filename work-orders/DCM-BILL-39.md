# DCM-BILL-39 — Payment requests to BCO name their client

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Goal: an app can buy, cancel, resume and read purchases through BCO again.
- Today every payment request of the core goes out with Python's default client name. The Cloudflare zone in front of BCO refuses that name with 403 (error 1010) before the request reaches BCO. Observed 2026-12-22 on staging and production: `GET /api/finance/v1/purchases/` without credentials answers 403 with `Python-urllib/3.12` and 401, BCO's own answer, with a named client. The AI policy transport names itself and is not affected.
- Expected outcome:
  - Every request of the payment transport carries the client name `django-core-micha/billing`, for all four calls (checkout, purchases, cancel, resume).
  - Everything else about the requests stays as it is: credential, app and environment headers, TLS rule, redirect refusal, timeout and error mapping.
  - Published as patch version 5.1.4 with a changelog entry.
- Existing capabilities: `ai_policy/transport.py` names its client in the same way; `billing/tests/test_central_transport.py` has a local HTTP server that records what arrives.

## Scope + non-goals
- In scope: the payment transport, its test, `CHANGELOG.md`, the version.
- Explicit non-goals / do-not-touch: the AI policy transport; the settings `BCO_PAYMENTS_URL` and `BCO_PAYMENTS_ENVIRONMENT` and their check; the mapping of refusals; everything under `notifications/`, `emails/`, `invitations/` and `auth/` (DCM-NOTIF-36 works there); the Cloudflare configuration.
- Left out on purpose: carried rows 20209a3c and ed5af3f1 (DCM-BILL-19, mapping of refusals).
- Carried: none
- Corrects: DCM-BILL-19

## Tier · precondition / gate
- Tier: 3 (the path that carries payments).
- Effort: 1/10.
- Precondition: none. The apps pick the version up afterwards by their own pin change (Maana, jg-ferien).

## Risks
- The name must arrive on the wire. A test that only looks at a dictionary would have passed with the defect as well.
- The name contains no app, version, host or account data.

## Required evidence
- T1, in `billing/tests/test_central_transport.py`: the local server receives the client name for a POST (checkout) and for a GET (purchases), together with the unchanged credential. The existing tests of the file stay green.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- Transport: `src/django_core_micha/billing/central_payments.py:28` (`_http_transport`), `:69` (`_call`, builds the headers), `:90-104` (the four calls).
- Same purpose elsewhere: `src/django_core_micha/ai_policy/transport.py:40-44`.
- Test: `src/django_core_micha/billing/tests/test_central_transport.py:10-31` (local server, handles POST and records path and credential), `:54` (test with the real transport on loopback).
- Release: `CHANGELOG.md` (top entry 5.1.3 as the pattern), `pyproject.toml:7`.
- Environment: no database or network needed; plain HTTP is accepted only for loopback in `local` and `test`.

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Follow `orchestrate-codex` and its `references/phase-dispatch.md`.

## Review routing

Tier 3: requirements, engineering, tests and `sec_review`, on a diff of a few lines.

## Verification

- Affected set of the billing transport; acceptance protocol `work-orders/DCM-BILL-39.acceptance.json`.
- Before the push, once with the real transport and a made-up credential: `list_purchases` against `https://staging.bigler-consult.ch/api/finance` is refused with status 401 (BCO's answer) and no longer with 403. Read-only, no real credential.

## Register + commit

- Row DCM-BILL-39. The push to `main` publishes 5.1.4 (patch release, normal flow). Confirm the release on PyPI.
- DCM-NOTIF-36 (session `local_ac717566-0fb8-41bb-8e4c-9f94eae19cf9`) works in the same checkout and was asked to leave `CHANGELOG.md` and `pyproject.toml` alone until 5.1.4 is on `origin/main`. Its files are foreign paths: never stage, revert or stash them. Tell it when 5.1.4 is out.
- The foreign change in `work-orders/flakes.jsonl` stays untouched.

## Gate record

Gate #1 approved by the operator 2026-12-22 (message "Freigeben, starten" in the BCO Expertenchat, in answer to the question whether to fix the core defect, publish dcm 5.1.4 and build it into Maana and jg-ferien up to staging).

## Completion
