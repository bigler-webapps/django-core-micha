# DCM-CHAT-53 — Claude subscription: keep a chat usable after an answer that read protected data

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Ziel: a follow-up works on the Claude subscription route in a chat whose earlier answers read protected data, as it already does on the API routes.
- Expected outcome:
  - A chat turn on `claude_cli` replays earlier turns that are protected only by a tool result or the turn context (they carry release records and no protected input). This holds for turns written on the subscription itself and on an API route.
  - Each replayed turn's releases are checked again before anything reaches the CLI, exactly as on the API routes: a release the app no longer allows, or a changed masking profile, refuses the call.
  - Names stay masked: the replayed text is the stored, prepared text.
  - Unchanged: who may use the subscription route and the per-call evidence; no resumed CLI session; turns with a protected input stay bound by their selection digest (mode, category, route and evidence), so apps that use `DCM_ASSISTANT_PROTECTED_INPUT` behave as before; history with a protected input is still refused where the app no longer declares one.
- This reverses one finding of DCM-PRIV-14 round 3 ("unbound tool history replay") and part of its operator review, by operator decision of 2026-12-26. The test that pins the refusal is replaced, not deleted without successor.
- Existing capabilities: release recheck of `DisclosureSession` (`add_replay`, `recheck`), the subscription guard, replay names. No new mechanism is needed.

## Scope + non-goals
- In scope: the refusal in the chat turn, its tests, `docs/design/assistant-masking.md`, the changelog, a minor version.
- Explicit non-goals / do-not-touch: the subscription route rule and evidence; input-bound history and its digest; the API routes; completions; masking and detector; the error code of a failed turn; the notice text in ui-core-micha (a separate order, not yet approved); the pin bumps of the apps.
- Left out on purpose: DCM-CHAT-47 (re-check around the repair round) and MAANA-AI-5 (a withdrawn excerpt blocks a chat); both are independent of this rule.
- Carried: none

## Tier · precondition / gate
- Tier: 3 (changes which stored text is sent to a provider).
- Effort: 3/10.
- Precondition: the core checkout is free.
- Follow-up: maana takes the released version with its own pin bump and checks a follow-up question on staging; that is maana's work, not a criterion here.

## Risks
- **Earlier answers reach the subscription.** After a switch from an API route, answers that quote protected data are sent under the terms of the Claude account. The operator accepted this.
- **Replay rests on release records.** A turn whose protection left no release record (tool field masking only) has nothing to recheck; it is replayed as stored, masked text, as on the API routes today.

## Required evidence
- `src/django_core_micha/assistant/tests/test_subscription_chat_protection.py`, extended and with the pinned test turned around:
  - a follow-up after a protected tool result is answered and the CLI receives the earlier question and answer;
  - the same after the chat switched from an API route to the subscription;
  - a release the app refuses on the second call sends nothing to the CLI;
  - a masked name of an earlier answer is not sent in the clear.
- Stay green without change: the other tests of that file, `test_protected_input.py`, `test_protected_input_context_and_replay.py`, `test_chat_masking_modes.py`, `test_chat_selection_boundaries.py`.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- Refusal: `src/django_core_micha/assistant/turns.py:407`; history and release replay `:401`, `:530`-`:545`
- History rows: `src/django_core_micha/assistant/history.py:3`
- Release recheck: `src/django_core_micha/assistant/disclosure.py` (`add_replay`, `recheck`)
- Test to replace: `src/django_core_micha/assistant/tests/test_subscription_chat_protection.py:333`
- Docs: `docs/design/assistant-masking.md:141` (What reaches the CLI), `CHANGELOG.md`, version in `pyproject.toml`

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Follow `orchestrate-codex` and its `references/phase-dispatch.md`.

## Review routing

Tier 3: requirements, engineering, tests, `sec_review`. No frontend. The security lens gets the risks of Part A and the DCM-PRIV-14 finding named above.

## Verification

The test files named in Part A, once after the last fix. The publishing run executes the whole suite. Acceptance protocol `work-orders/DCM-CHAT-53.acceptance.json`.

## Register + commit

Row DCM-CHAT-53. The push to `main` publishes the next minor version. Confirm the release on PyPI and name the version in the completion report; the coordinator passes it to maana.

## Gate record

Gate #1 approved by the operator 2026-12-26 (coordinator chat local_600ff385-f380-4b2a-bc8d-e8d9e6b98a4e, answer "Nur DCM-CHAT-53, für UCM-CHAT-40 gibt es noch mehr" to the question whether DCM-CHAT-53 and UCM-CHAT-40 may be entered, implemented and published as new minor versions)

## Completion
