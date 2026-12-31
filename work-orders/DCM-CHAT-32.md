# DCM-CHAT-32 — An excerpt whose release has ended no longer ends the whole chat

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Ziel: a chat stays usable after the release of an excerpt that an earlier answer used has ended. The app decides how long a release lasts; this order settles only what happens afterwards. In maana a released passage stays in the context for the first question and ten follow-up rounds, also when the researcher removes it with the X (MAANA-AI-5). Today every turn after that end fails with `protected_content_unavailable`.
- Expected outcome ("refused" means: the app's release check answers that this excerpt may not be used, be it withdrawn or replaced by a new source version):
  1. **The chat goes on.** A refused release that comes only from earlier completed turns does not end the turn. The person gets an answer.
  2. **All earlier answers stay in the context.** The questions and answers of earlier turns go to the provider as before, in their stored masked form, also those that discussed the refused excerpt. Nothing is removed, shortened or replaced by a marker.
  3. **The excerpt itself cannot be read again.** A new disclosure of refused content is refused as today.
  4. **Its names are not restored any more.** Names that came only from a refused release appear as their masking token in new answers and in the display of old ones.
  5. **It does not come back.** A refused release is not carried into the records of the new turn, so it is not checked again and again through later turns. Releases that are still allowed are carried as before, and their names are restored as before.
  6. **Withdrawn while an answer is being written:** a release that comes only from earlier turns behaves as in 1 to 5. A release disclosed in the running turn itself ends the turn as today.
  7. **Same on both routes:** the API route and the subscription route.
  8. **No notice.** The chat shows no message about the withdrawal.
  9. **Everything else still fails closed**, with the error code of today: the release check is missing or ends with an error (this is not a refusal), the masking profile has changed, a stored record is damaged, the masking capability cannot be resolved, or a stored protected user message cannot be verified.
- Existing capabilities: masked storage of answers with their release records and restorable names (DCM-PRIV-4), display that already restores names per release and only for allowed ones. No capability for skipping a refused record exists.

## Scope + non-goals
- In scope: how the turn treats release records and names of earlier turns, tests, `docs/design/assistant-masking.md`, `CHANGELOG.md`, version bump.
- Decided by the operator on 30 December 2026: all earlier answers stay in the context, although they may still reflect the content of the withdrawn excerpt; the chat shows no notice; the passage itself stays in the context for about ten further rounds, which maana does with MAANA-AI-5 by keeping the release valid for that time. While the app's check allows a release, nothing changes in dcm.
- Carried: none
- Non-goals: changing or deleting stored answers; protected user messages (`DCM_ASSISTANT_PROTECTED_INPUT`); a changed masking profile; the external MCP route; summaries of protected chats (they stay switched off); any migration; the length of a release and sending its text along in each round (both in MAANA-AI-5, which adopts the version). Left open on purpose: carried rows 0a8ceeca (DCM-BILL-31) and df0ce4f2 (DCM-CHAT-47) in `turns.py`.

## Tier · precondition / gate
- Tier: 3 (decides which stored text of a protected chat goes to a provider after a withdrawal). Effort: 5/10.
- Precondition: none. MAANA-AI-5 waits for the published version.

## Risks
- Main risk: the exception becomes too wide and a fault of the release check is taken for a refusal, or a release of the running turn is skipped. Today the check answers "not allowed" for a refusal and for an error alike; outcome 9 needs the two told apart. T1 covers both.
- Names of a withdrawn excerpt are restored through another path (repair round, final text, display of the old turn). T1 checks the provider payload, the stored turn and the displayed text.
- Known and accepted by the operator: an earlier answer can repeat the content of the withdrawn excerpt in its own words.
- Rollback: the previous version. Turns written by the new version carry fewer release records and stay readable for the old one.

## Required evidence
The provider is simulated in every test.
- T1, new file `src/django_core_micha/assistant/tests/test_withdrawn_release_history.py`: two excerpts, one withdrawn, the next turn completes; the provider payload holds all earlier questions and answers and no restorable name of the withdrawn excerpt; the allowed excerpt still restores; the new turn does not carry the refused record, and a further turn completes as well; withdrawal during the running turn for an inherited and for a fresh release; each case of outcome 9; the main case on the API route and on the subscription route.
- T2: the existing tests of protected turns stay green (files in the protocol). A test that pins the old behaviour for inherited releases changes its expectation; a test for a release of the running turn does not.
- No V or F row: this order has no screen. The check with real excerpts belongs to MAANA-AI-5.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- **Turn flow:** `src/django_core_micha/assistant/turns.py:524-541` (records and names of earlier turns), `:576-590` (check during the stream), `:725-740` (final check, records and names of the new turn).
- **Release check and session:** `assistant/disclosure.py` (`release_allowed`, `DisclosureSession.add_replay`, `add_replay_names`, `recheck`, `releases`, `names`). `recheck` is also called by `prepare`, `prepare_tool_content` and the drivers.
- **Records and names of a stored turn:** `assistant/protected_delivery.py` (`replay_names`, `mask_known_names`, `display_text`).
- **History:** `assistant/history.py` (`build_history`).
- **Protected user messages (unchanged):** `turns.py:425-452`, `assistant/protected_input.py`.
- **Release check of the first user (read only):** `maana/backend/assistant/protected_disclosure.py` (`release_allowed`).
- **Test helpers:** `assistant/tests/masking_support.py`, `release_support.py`, `subscription_support.py`.
- **Documentation:** `docs/design/assistant-masking.md`.
- **Environment:** PostgreSQL test database; no provider or detector is reachable in tests.

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Follow `orchestrate-codex` and its `references/phase-dispatch.md`.

## Review routing

Tier 3 without frontend: requirements, engineering, tests and `sec_review`, one round.

## Verification

Acceptance protocol `work-orders/DCM-CHAT-32.acceptance.json`. No CI run of its own beyond the release run.

## Register + commit

Per `AGENTS.md` → Finalize. The completion report names the published version for MAANA-AI-5.

## Gate record

Gate #1 approved by the operator 2026-12-30 (dcm/ucm Expertenchat, answer "Beide übergeben: Freigabe für beide; zwei Texte für den anderen Computer, dcm zuerst"; covers DCM-CHAT-32 and MAANA-AI-5).

## Completion



<!-- acceptance:begin -->
Acceptance (tests, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| DCM-CHAT-32-T1 | T | pass | 2026-12-31 09:14 | .claude/scratch/acceptance-DCM-CHAT-32 @e487e5c+bc106623; scope backend, 23 tests, batched x2; shared batch wall 170.21s; reported test time 149.47s; files/classes: src.django_core_micha.assistant.tests.test_chat_masking_modes 15.17s, src.django_core_micha.assistant.tests.test_chat_selection_boundaries 1.47s, src.django_core_micha.assistant.tests.test_mcp_disclosure 13.49s, src.django_core_micha.assistant.tests.test_protected_delivery 0.59s, src.django_core_micha.assistant.tests.test_protected_input 18.42s, src.django_core_micha.assistant.tests.test_protected_input_context_and_replay 2.04s, src.django_core_micha.assistant.tests.test_protected_provider_disclosure 10.72s, src.django_core_micha.assistant.tests.test_protected_reply 3.54s, src.django_core_micha.assistant.tests.test_protected_turn_flow 7.28s, src.django_core_micha.assistant.tests.test_subscription_chat_protection 27.91s, src.django_core_micha.assistant.tests.test_withdrawn_release_history 48.84s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-CHAT-32-T2 | T | pass | 2026-12-31 09:14 | .claude/scratch/acceptance-DCM-CHAT-32 @e487e5c+bc106623; scope backend, 203 tests, batched x2; shared batch wall 170.21s; reported test time 149.47s; files/classes: src.django_core_micha.assistant.tests.test_chat_masking_modes 15.17s, src.django_core_micha.assistant.tests.test_chat_selection_boundaries 1.47s, src.django_core_micha.assistant.tests.test_mcp_disclosure 13.49s, src.django_core_micha.assistant.tests.test_protected_delivery 0.59s, src.django_core_micha.assistant.tests.test_protected_input 18.42s, src.django_core_micha.assistant.tests.test_protected_input_context_and_replay 2.04s, src.django_core_micha.assistant.tests.test_protected_provider_disclosure 10.72s, src.django_core_micha.assistant.tests.test_protected_reply 3.54s, src.django_core_micha.assistant.tests.test_protected_turn_flow 7.28s, src.django_core_micha.assistant.tests.test_subscription_chat_protection 27.91s, src.django_core_micha.assistant.tests.test_withdrawn_release_history 48.84s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
<!-- acceptance:end -->

<!-- closeout:begin -->
Close-out (generated by closeout_render.py from records; edit only outside these markers)

- Tier: 3
- Tests: gate backend: affected set GREEN listed 226 green 226 red 0 flaky-known 0 (source: .claude/scratch/test-gate/django-core-micha/DCM-CHAT-32/backend.json)
- Acceptance: 2 pass, 0 fail, 0 unclear (source: django-core-micha/work-orders/DCM-CHAT-32.md, acceptance block)
- Review: claude/haiku, claude/sonnet, agy/claude-sonnet-5-5-high · lenses: requirements, engineering, tests, sec_review · 16 raised · 10 accepted · worst accepted: defect (source: .claude/scratch/review-quality/ledger.jsonl, .claude/scratch/review-DCM-CHAT-32-r1/collected.json, .claude/scratch/review-DCM-CHAT-32-r1-patch-delta/collected.json)
- Findings not accepted: 67fbfd87 none-for-rejected by_design; dce5d2e3 none-for-rejected already_handled; 3bfbecf1 none-for-rejected out_of_scope; 10db8a92 none-for-rejected incorrect; b27c738a none-for-rejected incorrect; e725d340 none-for-rejected incorrect. Reasons: 67fbfd87 releases of earlier protected user messages stay required (named non-goal); dce5d2e3 the final recheck before the finish already runs, the finding misread the order; 3bfbecf1 the rollback sentence in Part A is the Expertenchat's text: a chat whose older turn still carries a release written by 5.17 and dropped by 5.18 fails closed on 5.17 (reported, not edited); 10db8a92 the payload equality assertion already proves no restored name reaches the provider, a plain-name negative assertion was added anyway; b27c738a and e725d340 the "names" and "input" fault cases do raise through the history rebuild and the stored-input check.
- Carried: opened none; resolved none (source: django-core-micha/work-orders/carried.md)
- Runtime/model: claude/haiku, claude/sonnet, agy/claude-sonnet-5-5-high
- Part B: accurate (line ranges of turns.py matched HEAD; no error found)
- Author chain: implementation codex/gpt-6.3-astra (effort low, L3); fix pass claude/sonnet (codex route disabled at that point, step-down recorded). Review round 1 and the delta ran on the Claude API route (`--allow-configured-claude`, standing grant) and the delta on the Google-Claude route (same model family as the fix author, allowed and recorded).
- Pre-existing red: none seen in the affected set; the first `tests.py` run failed only because the global Python carries allauth 65.19.1 (the scope needs `.venv-test/Scripts` first on PATH, as the repo MEMORY.md says).
- Post-landing red (fixed under this WO, self-check, no further review round): the publish run of 3e7e407 failed four tests outside the affected set (`tests/test_masking_field_selection.py` x3, `assistant/tests/test_masking_reuse.py` x1) because `DisclosureSession.recheck` called the private `_release_decision` and so bypassed the module seam `release_allowed`, which those tests patch. Fix in `disclosure.py` `recheck`: ask `release_allowed` first; only when it answers False, classify through `_release_decision` (a refusal is an explicit False confirmed by a second ask; anything else stays fail-closed, as does a required record). Self-check: 6 lines, same semantics as the reviewed delta, the four tests and the 298-test affected set are green on the final tree, plus a new `flapping` case (False then True fails closed). Lesson: the affected set must include every test that patches `disclosure.release_allowed` (`grep` for the seam before changing a function other tests patch).
- Published version for MAANA-AI-5: django-core-micha 5.18.0 (release run after the push).
- Lessons learned: (1) the `tests.py` backend scope in django-core-micha needs `.venv-test/Scripts` on PATH and `docker compose -f compose.test-db.yml up -d` first; the implementer sandbox cannot reach PostgreSQL, so its `TESTS NOT RUN` is the norm here. (2) A refusal and an error of the release check were indistinguishable in `release_allowed`; the tri-state `_release_decision` (explicit bool only) is the seam to keep if the check is touched again. (3) A record dropped from the latest turn must stay in the session as profile-check-only, otherwise a profile change mid-turn is missed.
<!-- closeout:end -->

- Review waiver, 2026-12-31, Operator (dcm/ucm Expertenchat, answer "Darauf verzichten"): the fix after the landing (`f4aad17`, `DisclosureSession.recheck`) gets no independent delta review. It rests on the Orchestrator's self-check and the green release run.
- Acceptance by the Expertenchat, 2026-12-31: report and landed diff read against Part A, no deviation found; tests not rerun. For the acceptance of MAANA-AI-5: maana's `release_allowed` returns False on an internal error too, which dcm takes for a refusal (names in earlier answers then stay masked).
