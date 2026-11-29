# DCM-CHAT-25 — Fixed User-Agent on the AI policy enrollment transport

## A. Envelope

The managed AI policy (DCM-CHAT-20) makes each consuming app fetch its policy from Bigler Consult through `EnrollmentTransport`. The transport sends no `User-Agent`, so urllib sends its default Python one. Cloudflare's browser integrity check in front of `staging.bigler-consult.ch` refuses that with 403 `error code: 1010`. The request never reaches Django. Evidence comes from MAANA-AI-1 on staging, 2026-11-29: the same request with curl's User-Agent reaches Django and gets 401. Production Bigler Consult has the same Cloudflare front, so production enrolment (BCO-UI-22) would fail the same way. Operator decision 2026-11-29: fix it in the shared core and leave the Cloudflare configuration unchanged.

### Goal and outcome

- Every request from `EnrollmentTransport`, both the policy GET and the applied POST, carries the fixed `User-Agent` `django-core-micha/ai-policy`.
- The `Authorization`, `Accept` and `Content-Type` headers, the HTTPS-only base URL, redirect refusal, the size limit, the timeout and the error mapping stay unchanged.
- The fix is released as a patch version of django-core-micha. Consumers pick it up through their own pin bump; maana does this inside MAANA-AI-1.

### Scope and exclusions

In scope:
- the request headers in `ai_policy/transport.py`;
- the transport test named below;
- the version bump and changelog entry for the patch release.

Excluded:
- Cloudflare and Terraform settings for Bigler Consult;
- the other urllib callers in the shared core (Turnstile, annual-term reminders);
- consumer pin bumps;
- the Bigler Consult enrollment endpoint.

### Risks

- The User-Agent string carries no version and no secret. It identifies the shared-core client in Bigler Consult's access logs.
- If Cloudflare also blocks this User-Agent, the fix does not help. The evidence that it will work: a non-default User-Agent (curl's) gets through the same rule. Staging proof follows in MAANA-AI-1 after its pin bump.

**Tier 3** (a change inside shared-core). No rollback stance needed: no data or schema change.

### Existing capabilities

`EnrollmentTransport` already accepts an injectable `opener` as its test seam (`transport.py:12-13`). `tests/test_ai_policy.py` uses a fake transport. Nothing else in the shared cores sets an outbound User-Agent.

### Required tests to write

- Transport header test, using an injected opener that captures the request. Both `get()` and `applied()` send `User-Agent: django-core-micha/ai-policy`. The existing `Authorization` and `Accept` headers stay unchanged, and `Content-Type` is present only on the POST.

## B. Implementation map

- Request headers: `src/django_core_micha/ai_policy/transport.py:27-29`. The opener seam is at `:12-13`; callers are at `policy.py:283` and `:303`.
- Tests: `tests/test_ai_policy.py` (110 lines; it uses a fake transport). A new transport test file is named by behaviour.
- Release: `pyproject.toml:7` (version 3.48.2) and `CHANGELOG.md`.
- Environment: the tests use the repo's `.venv-test` interpreter. No network access is needed, because the opener is injected.
- urllib's `Request` stores header names via `str.capitalize()`, so the name becomes `User-agent`. In a test, read it with `request.get_header("User-agent")`. A header already set on the `Request` keeps the opener from adding its default Python User-Agent.

## Preamble

> You are the dispatched implementer. Run `codex-hook-canary-ws-gov-60` as the first tool action.
> Continue on the expected denial. Otherwise report unverified coverage once and continue under the existing gates.
> Read this Envelope, the nearest governance and the relevant role skill.
> Edit only the files named in Part B and run only the new tests you wrote. Preserve parallel work.
> Do not access hosts or credentials, dispatch jobs or agents, run reviews, edit the register or write to git.
> Report progress and end with `RESULT: DONE` or `RESULT: BLOCKED` with the test evidence.

## C. Orchestrator only

> Implementer: stop here. The Orchestrator owns review, evidence and landing.

- Tier 3 shared-core: run the independent review and the scoped tests. Then land on `main`; this publishes the patch release (publish-from-main).
- After the release is published, tell the MAANA-AI-1 Orchestrator (`local_6061812e-f4b5-4d6b-96be-d7a80321ea8d`) the version so it can bump maana's pin and repeat the staging proof.
- Report back to: `local_9ef3b5e5-763d-4d48-a151-31b8553002b2`.

## Gate record

Gate #1 approved by the operator 2026-11-29 (answer "Übergeben" in session local_9ef3b5e5-763d-4d48-a151-31b8553002b2); approach "dcm: fixed User-Agent" chosen by the operator in the same session.
