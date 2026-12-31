# DCM-CHAT-36 — A failed action of an external assistant can be traced in the log

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Ziel: when an external assistant (Claude or ChatGPT connected over MCP) calls an action and gets "Action unavailable.", the server log says which action failed and why.
- Expected outcome:
  1. Every failed `tools/call` writes exactly one warning with the name of the action and the internal error code.
  2. The line holds nothing else: no arguments, no answer, no text of the exception, no person, no token. An action name that is not a plain identifier is logged as `<invalid>`, as for the existing log lines.
  3. The refusal for masking placeholders (`proposal_placeholder_refused`) is logged in the same way.
  4. The answer to the client does not change in any case.
- Existing capabilities: the safe name filter and the log line for failed protocol requests in the same file.

## Scope + non-goals
- In scope: logging of failed `tools/call` requests, tests, `CHANGELOG.md`, version bump (with the package).
- Carried: none
- Non-goals: telling the client the reason, alerting, counting, changes to who may call what.

## Tier · precondition / gate
- Tier: 3 (raised by the operator, see Gate record; the change itself has no Tier 3 surface: no decision and no exposed
  data changes). Effort: 2/10.
- Package: DCM-CHAT-31, DCM-CHAT-36 and DCM-CHAT-18 are one package: one session, one release.

## Risks
- Personal content in the log. Outcome 2 and T1 cover this with a marked argument that must not appear.
- Rollback: the previous version.

## Required evidence
- T1, new file `src/django_core_micha/assistant/tests/test_mcp_failure_logging.py`: one failure of each kind (action error, protocol error of the service, placeholder refusal) gives one line with name and code; a marked argument and the exception text do not appear; an odd name becomes `<invalid>`; a successful call writes no such line; the answers are unchanged.
- T2: existing MCP tests stay green (files in the protocol).

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- **Place:** `src/django_core_micha/assistant/mcp_protocol.py:156-187` (`tools/call`), `:22-27` (logger, `_log_name`), the existing log line for failed requests in the same file.
- **Error codes:** `assistant/drivers/base.py` (`DriverError.code`), `assistant/mcp_oauth.py` (`MCPError`), raised in `assistant/mcp_service.py` and `assistant/mcp_actions.py`.
- **Logging rules of the chat:** `assistant/tests/test_driver_logging.py`; test helpers in `assistant/tests/mcp_test_support.py`.

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Follow `orchestrate-codex` and its `references/phase-dispatch.md`.

## Review routing

Tier 2 without frontend: requirements, engineering and tests, one round over the diff of the whole package.

## Verification

Acceptance protocol `work-orders/DCM-CHAT-36.acceptance.json`. No CI run of its own beyond the release run.

## Register + commit

Per `AGENTS.md` → Finalize. The completion report names the published version.

## Gate record

Gate #1 approved by the operator 2026-12-31 (chat "AUTH-Aufgaben koordinieren", answer "Freigeben und starten" to the three packages): package DCM-CHAT-31, DCM-CHAT-36, DCM-CHAT-18, including its minor or patch release. It starts after the package of DCM-DX-28 has landed.

2026-12-31, Operator: the package is raised to Tier 3 (answer "Auf Stufe 3 heben" in the Orchestrator chat), because
the register entry says 3; review lenses are requirements, engineering, tests and sec_review.

## Completion



<!-- acceptance:begin -->
Acceptance (tests, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| DCM-CHAT-36-T1 | T | pass | 2026-12-31 23:10 | .claude/scratch/acceptance-DCM-CHAT-36 @142c206+63d94acc; scope backend, 11 tests, batched x2; shared batch wall 33.72s; reported test time 31.57s; files/classes: src.django_core_micha.assistant.tests.test_mcp_actions 5.26s, src.django_core_micha.assistant.tests.test_mcp_failure_logging 9.81s, src.django_core_micha.assistant.tests.test_mcp_request_tolerance 0.85s, src.django_core_micha.assistant.tests.test_mcp_transport_contract 3.94s, src.django_core_micha.assistant.tests.test_propose_placeholders 11.72s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-CHAT-36-T2 | T | pass | 2026-12-31 23:10 | .claude/scratch/acceptance-DCM-CHAT-36 @142c206+63d94acc; scope backend, 76 tests, batched x2; shared batch wall 33.72s; reported test time 31.57s; files/classes: src.django_core_micha.assistant.tests.test_mcp_actions 5.26s, src.django_core_micha.assistant.tests.test_mcp_failure_logging 9.81s, src.django_core_micha.assistant.tests.test_mcp_request_tolerance 0.85s, src.django_core_micha.assistant.tests.test_mcp_transport_contract 3.94s, src.django_core_micha.assistant.tests.test_propose_placeholders 11.72s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
<!-- acceptance:end -->

- Release 5.19.1. Implementation: claude/sonnet; documentation and release: Orchestrator.
- Review: package round 1 and delta, recorded in `work-orders/DCM-CHAT-31.md` (agy/gemini-helium-medium and -high,
  requirements, engineering, tests, sec_review); for this WO: 2 test gaps raised and fixed.
- Tests: gate affected set green, 138 tests; acceptance T1 and T2 pass.
- Built beside the outcomes: the existing request-error line of a `tools/call` also names the action; the logged code
  is the one where the failure started.
- Part B: accurate