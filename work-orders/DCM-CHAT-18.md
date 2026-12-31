# DCM-CHAT-18 — A chat gets its title also when the first answer failed

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Ziel: no chat keeps the title "New chat" only because its first message failed or was stopped.
- Expected outcome:
  1. The first turn that completes gives the chat its automatic title, whatever its number is.
  2. The title is made from this first completed turn, in the same way as today (short form at once, generated title afterwards).
  3. Later completed turns do not change it. A title the person has chosen is never replaced.
  4. Turns with protected content get no generated title, as today.
  5. Existing chats that still carry the default title get one with their next completed turn.
- Existing capabilities: the automatic title with `title_source` and the generated title (`title.py`).

## Scope + non-goals
- In scope: the condition for the automatic title, tests, `docs/design/assistant-chat.md`, `CHANGELOG.md`, version bump (with the package).
- Carried: none
- Non-goals: titling old chats without a new message, any migration, the wording of titles, the title call itself.

## Tier · precondition / gate
- Tier: 3 (raised by the operator, see Gate record; the change itself has no Tier 3 surface). Effort: 2/10.
- Package: DCM-CHAT-31, DCM-CHAT-36 and DCM-CHAT-18 are one package: one session, one release.

## Risks
- A second paid title call for the same chat. Outcome 3 and T1 cover it.
- Rollback: the previous version.

## Required evidence
- T1, extended file `src/django_core_micha/assistant/tests/test_generated_title.py`: first turn failed, first turn stopped, then a completed one; two completed turns give one title and one title call; a chosen title stays; an existing chat with the default title and completed turns.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- **Places:** `src/django_core_micha/assistant/turns.py:190` (short title at the end of a turn), `:350` (`title_pending`), `:801` (`post_completion`).
- **Generated title:** `assistant/title.py` (`generate_title`, compares with the short title), `assistant/consumers.py:103` (`_update_title`).
- **Default title:** `TITLE_DEFAULT` in `turns.py`.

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

Acceptance protocol `work-orders/DCM-CHAT-18.acceptance.json`. No CI run of its own beyond the release run.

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
| DCM-CHAT-18-T1 | T | pass | 2026-12-31 23:11 | .claude/scratch/acceptance-DCM-CHAT-18 @142c206+55eba93c; scope backend, 65 tests; wall 16.45s; reported test time 14.34s; files/classes: src.django_core_micha.assistant.tests.test_generated_title 14.34s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup; wall 26.38s; reported test time 7.91s; files/classes: src.django_core_micha.assistant.tests.test_core 7.91s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup; wall 34.50s; reported test time 6.27s; files/classes: src.django_core_micha.assistant.tests.test_turn_hooks 6.27s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
<!-- acceptance:end -->

- Release 5.19.1. Implementation: claude/sonnet; release: Orchestrator.
- Review: package round 1 and delta, recorded in `work-orders/DCM-CHAT-31.md` (agy/gemini-helium-medium and -high,
  requirements, engineering, tests, sec_review); for this WO: 1 finding raised, rejected (by design, Expected
  outcome 5).
- Tests: gate affected set green, 89 tests; acceptance T1 pass.
- Part B: errors: `turns.py:801` is `:820` since DCM-CHAT-32 (found by the Orchestrator).