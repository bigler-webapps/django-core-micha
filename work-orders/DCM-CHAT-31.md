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
- Tier: 3 (raised by the operator, see Gate record; the change itself has no Tier 3 surface). Effort: 2/10.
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

2026-12-31, Operator: the package is raised to Tier 3 (answer "Auf Stufe 3 heben" in the Orchestrator chat), because
the register entry says 3; review lenses are requirements, engineering, tests and sec_review.

## Completion


<!-- acceptance:begin -->
Acceptance (tests, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| DCM-CHAT-31-T1 | T | pass | 2026-12-31 23:10 | .claude/scratch/acceptance-DCM-CHAT-31 @142c206+d90f66ec; scope backend, 30 tests, batched x2; shared batch wall 16.64s; reported test time 14.12s; files/classes: src.django_core_micha.assistant.tests.test_completion_structured 4.81s, src.django_core_micha.assistant.tests.test_core 7.94s, src.django_core_micha.assistant.tests.test_openai_tool_schemas 0.38s, src.django_core_micha.assistant.tests.test_tools_for_chat 0.99s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-CHAT-31-T2 | T | pass | 2026-12-31 23:10 | .claude/scratch/acceptance-DCM-CHAT-31 @142c206+d90f66ec; scope backend, 85 tests, batched x2; shared batch wall 16.64s; reported test time 14.12s; files/classes: src.django_core_micha.assistant.tests.test_completion_structured 4.81s, src.django_core_micha.assistant.tests.test_core 7.94s, src.django_core_micha.assistant.tests.test_openai_tool_schemas 0.38s, src.django_core_micha.assistant.tests.test_tools_for_chat 0.99s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
<!-- acceptance:end -->

<!-- closeout:begin -->
Close-out (generated by closeout_render.py from records; edit only outside these markers)

- Tier: 3
- Tests: gate backend: affected set GREEN listed 115 green 114 red 0 flaky-known 0 (source: .claude/scratch/test-gate/django-core-micha/DCM-CHAT-31/backend.json)
- Acceptance: 2 pass, 0 fail, 0 unclear (source: django-core-micha/work-orders/DCM-CHAT-31.md, acceptance block)
- Review: agy/gemini-helium-medium, agy/gemini-helium-high · lenses: requirements, engineering, tests, sec_review · 8 raised · 7 accepted · worst accepted: defect (source: .claude/scratch/review-quality/ledger.jsonl, .claude/scratch/review-DCM-CHAT-31-r1/collected.json, .claude/scratch/review-DCM-CHAT-31-r1-patch-delta/collected.json)
- Findings not accepted: 87e48a80 defect by_design [87e48a80: a first message equal to the default title lets the next turn name the chat, which is Expected outcome 5 of DCM-CHAT-18.]
- Carried: opened none; resolved none (source: django-core-micha/work-orders/carried.md)
- Runtime/model: agy/gemini-helium-medium, agy/gemini-helium-high
- Part B: accurate
- Lessons learned: register tier and Part A tier have to agree before handover, the review runner refuses otherwise; after "invalid worker lifecycle receipt" wait for the lens processes to end and collect, a second call while they run fails on the open output files.
<!-- closeout:end -->
### Package scope of review round 1
One round covers the whole package. Beside Part A above, these approved outcomes apply (quoted from the other Part A):

DCM-CHAT-36 (a failed action of an external assistant can be traced in the log): (1) Every failed `tools/call` writes
exactly one warning with the name of the action and the internal error code. (2) The line holds nothing else: no
arguments, no answer, no text of the exception, no person, no token. An action name that is not a plain identifier is
logged as `<invalid>`, as for the existing log lines. (3) The refusal for masking placeholders
(`proposal_placeholder_refused`) is logged in the same way. (4) The answer to the client does not change in any case.
Non-goals: telling the client the reason, alerting, counting, changes to who may call what.

DCM-CHAT-18 (a chat gets its title also when the first answer failed): (1) The first turn that completes gives the chat
its automatic title, whatever its number is. (2) The title is made from this first completed turn, in the same way as
today (short form at once, generated title afterwards). (3) Later completed turns do not change it. A title the person
has chosen is never replaced. (4) Turns with protected content get no generated title, as today. (5) Existing chats that
still carry the default title get one with their next completed turn. Non-goals: titling old chats without a new message,
any migration, the wording of titles, the title call itself.

The behaviour of DCM-CHAT-32 (withdrawn excerpt releases) in `turns.py` stays. Package: one release (minor or patch)
with one `CHANGELOG.md` entry; version 5.19.1 and the entry are part of the reviewed diff.

Orchestrator notes on the diff: the request-error line of a `tools/call` that ends in a JSON-RPC error also names the
action, so that every failed call has exactly one line with a name; the logged code is the one where the failure started
(`invoke_mcp_action` still raises `access_lost` for every `MCPError`); the strict check is new in
`drivers/openai_strict.py` and treats unknown keywords as not strict.

### Result
Release 5.19.1 (patch), package DCM-CHAT-31, DCM-CHAT-36, DCM-CHAT-18. No migration, no new setting, no new
dependency. Implementation: claude/sonnet (worker); fixes, docs, version and CHANGELOG: claude/sonnet (Orchestrator).
For apps: nothing to change. maana may remove its workaround for optional tool fields (MAANA-CHAT-26) with the new pin.
A tool without fields has to declare `properties` and `required` to stay strict; the empty schemas of Cinevia and
cockpit omit `required` and are now sent not strict, as are hram's schemas without `additionalProperties`.

### Self-check of the changes after round 1
Seven accepted defects, so the fixes got a delta review (engineering and sec_review, no findings): the `5.19.0`
heading in `CHANGELOG.md` restored; an object needs `properties` and `required` and no name twice; four missing tests
added. Rejected: a first message equal to the default title lets the next turn name the chat, which is Expected
outcome 5 of DCM-CHAT-18. Gates of all three WOs green after the fixes.

### Red test found by the publish run
Publish run 53046606066 of `27241bd` failed (2 of 5100 tests), so 5.19.1 was not published by it.
`test_subscription_chat_rule.py` expected a chat with two completed turns to keep the title "New chat", the behaviour
DCM-CHAT-18 changes (Expected outcome 5). The test now passes the short title of the completed turn to the title call;
no product code changed. Self-check: one argument and one comment in an existing test, nothing else; the file and the
CHAT-18 gate are green (103 of 103). The file was not in the test selection of the package.

Published: publish run 53047592349 of `36e5ac5` green, PyPI serves 5.19.1 (checked 2026-12-31).

- Tier: raised from 2 to 3 by the operator (Gate record), to match the register rows.

