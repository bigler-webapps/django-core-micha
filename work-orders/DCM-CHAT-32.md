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

