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


<!-- acceptance:begin -->
Acceptance (tests, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| DCM-CHAT-53-T1 | T | pass | 2026-12-26 10:04 | .claude/scratch/acceptance-DCM-CHAT-53 @5bc4bfc+74322b37; scope backend, 44 tests, batched x2; shared batch wall 28.14s; reported test time 25.54s; files/classes: src.django_core_micha.assistant.tests.test_chat_masking_modes 3.20s, src.django_core_micha.assistant.tests.test_chat_selection_boundaries 0.38s, src.django_core_micha.assistant.tests.test_protected_input 9.57s, src.django_core_micha.assistant.tests.test_protected_input_context_and_replay 0.43s, src.django_core_micha.assistant.tests.test_subscription_chat_protection 11.96s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-CHAT-53-T2 | T | pass | 2026-12-26 10:04 | .claude/scratch/acceptance-DCM-CHAT-53 @5bc4bfc+74322b37; scope backend, 75 tests, batched x2; shared batch wall 28.14s; reported test time 25.54s; files/classes: src.django_core_micha.assistant.tests.test_chat_masking_modes 3.20s, src.django_core_micha.assistant.tests.test_chat_selection_boundaries 0.38s, src.django_core_micha.assistant.tests.test_protected_input 9.57s, src.django_core_micha.assistant.tests.test_protected_input_context_and_replay 0.43s, src.django_core_micha.assistant.tests.test_subscription_chat_protection 11.96s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
<!-- acceptance:end -->

<!-- closeout:begin -->
Close-out (generated by closeout_render.py from records; edit only outside these markers)

- Tier: 3
- Tests: gate backend: affected set GREEN listed 56 green 56 red 0 flaky-known 0 (source: .claude/scratch/test-gate/django-core-micha/DCM-CHAT-53/backend.json)
- Acceptance: 2 pass, 0 fail, 0 unclear (source: django-core-micha/work-orders/DCM-CHAT-53.md, acceptance block)
- Review: agy/gemini-helium-medium, agy/gemini-helium-high · lenses: requirements, engineering, tests, sec_review · 6 raised · 5 accepted · worst accepted: defect (source: .claude/scratch/review-quality/ledger.jsonl, .claude/scratch/review-DCM-CHAT-53-r1/collected.json)
- Findings not accepted: e2533a16 none-for-rejected duplicate [same cache finding as 39149ccd, fixed there]
- Carried: opened none; resolved none (source: django-core-micha/work-orders/carried.md)
- Runtime/model: agy/gemini-helium-medium, agy/gemini-helium-high
- Part B: accurate
- Lessons learned: in the assistant tests `selected` patches `disclosure._profile` after `protected_setup`, with a fixed revision and `person_name: False`; a test that needs a changed profile or a name token patches `_profile` itself, and restores `disclosure._cache`.
<!-- closeout:end -->

Implementation: claude/sonnet (claude_subscription, L3; Codex skipped on a quota hold). Fix dispatch: claude/sonnet L2, test file only.

Orchestrator edits, self-check:
- Before review: two sentences in `docs/design/assistant-masking.md` narrowed to history with a protected input (tool-only history is not bound to declaration or route set); the masked-name test corrected to answer with the name token, as a provider can only quote the token.
- After review: the fix diff was read against the five accepted findings; the changed-profile test did not change the active profile (it failed red) and was corrected to patch `disclosure._profile` with a new revision. No production code changed after review. Affected tests rerun green.

Publish: the push to `main` publishes 5.14.0; the publish run executes the whole suite.