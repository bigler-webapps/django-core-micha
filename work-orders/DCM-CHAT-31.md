# DCM-CHAT-31 — OpenAI models accept tools with optional fields

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Ziel: an app can declare a chat tool with optional fields, and it works with OpenAI models as it does with Claude models.
- Expected outcome:
  1. A tool whose input schema meets OpenAI's rules for strict function schemas (every object lists all its properties as required and forbids additional ones, at every depth) is sent as strict, as today.
  2. Any other tool is sent as not strict, with its schema unchanged. The request is accepted, and the optional field stays optional.
  3. The decision is made per tool: one tool with optional fields does not change the others.
  4. The schema an app declares is not modified.
- Existing capabilities: none found; every tool is sent as strict today.

## Scope + non-goals
- In scope: the tool declaration of the OpenAI driver, tests, `docs/design/assistant-chat.md`, `CHANGELOG.md`, version bump (with the package).
- Carried: none
- Non-goals: rewriting schemas into a strict form, structured answers (`response_schema` stays strict), the Anthropic and subscription routes, removing maana's workaround (MAANA-CHAT-26).

## Tier · precondition / gate
- Tier: 2 (new logic, no Tier 3 surface). Effort: 2/10.
- Package: DCM-CHAT-31, DCM-CHAT-36 and DCM-CHAT-18 are one package: one session, one release.

## Risks
- Without strict mode the model can send arguments that do not match the schema. This already holds for the other routes; the tools of the apps check their arguments themselves.
- Rollback: the previous version.

## Required evidence
- T1, new file `src/django_core_micha/assistant/tests/test_openai_tool_schemas.py`: conforming schema, optional property at the top and in a nested object, objects inside a list, missing prohibition of additional properties, no properties at all, a mix of both kinds in one request; the declared schema is unchanged afterwards.
- T2: existing driver tests stay green (files in the protocol).

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- **Place:** `src/django_core_micha/assistant/drivers/openai_api.py:26-27`.
- **Tool declaration:** `assistant/drivers/base.py:363` (`tool_specs`), `assistant/hooks.py:22` (`input_schema`).
- **Example of a schema with optional properties (read only):** the tools in `maana/backend/assistant/`.
- **Documentation:** `docs/design/assistant-chat.md`.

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

Acceptance protocol `work-orders/DCM-CHAT-31.acceptance.json`. No CI run of its own beyond the release run.

## Register + commit

Per `AGENTS.md` → Finalize. The completion report names the published version.

## Gate record

Gate #1 approved by the operator 2026-12-31 (chat "AUTH-Aufgaben koordinieren", answer "Freigeben und starten" to the three packages): package DCM-CHAT-31, DCM-CHAT-36, DCM-CHAT-18, including its minor or patch release. It starts after the package of DCM-DX-28 has landed.

## Completion

