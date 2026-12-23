# DCM-PRIV-16 — A text is searched for personal data once, and simultaneous questions wait instead of failing

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Goal: masking no longer makes a chat slow or lets it fail when several people ask at once, with the same protection as today.
- Measured on staging 2026-12-23: the detector needs 0.5 s for 5 characters, 0.65 s for 100 and 2.1 s for 1000, one text at a time. Every new chat searches the same event details again, because the result is kept in the memory of one process under the id of the chat. The detector holds one running and one waiting request and answers every further one with 429 at once; the core turns that into a failed answer.
- Expected outcome:
  - **Searched once**: a text that was searched is not sent to the detector again, for all people, chats and server processes of the app, until the text or the searched types change. The same holds for a part of a longer text that did not change.
  - **What is kept**: a keyed fingerprint of the text and types, and the positions and types found. Never the text, a name or a part of them, also not in a log. Entries expire after 7 days. A new detector model or a new core rule can declare all entries void.
  - **Protection unchanged**: which fields are masked, the replacement of a name per chat and the permission check of every answer stay as they are. A kept result never grants access to anything.
  - **Busy detector**: when the detector answers that it is busy, the core waits and tries again within the existing total limit of 30 seconds. Only then does the answer fail as today. Other refusals still fail at once.
  - **Without the shared cache** (not reachable, broken or altered entry) the text is searched normally; the answer never goes out unsearched.
  - **Landing** without a new version, with a changelog entry under "Unreleased"; the shared version follows with DCM-BILL-42. No migration, no new setting an app has to make.
- Existing capabilities: Django's shared cache on Redis (`CACHES` of the core's base settings), the in-memory cache of `DisclosureSession`, the bounded detector call.

## Scope + non-goals
- In scope: the outcomes above in `django-core-micha`, their tests, the changelog entry.
- Explicit non-goals / do-not-touch: the version in `pyproject.toml`; `maana`; the detector service and its size (Infra; WM-INF-252 covers its limits); the rules of the apps on what is masked; the pin of jg-ferien (its own chat raises it); any promotion.
- Row e61657f5 (DCM-PRIV-10, size limit of a batched text) stays open.
- Carried: none

## Tier · precondition / gate
- Tier: 3 (handling of personal data).
- Effort: 5/10.
- Precondition: DCM-CHAT-49 has landed (same package).

## Risks
- **A wrong hit would let personal data through.** A kept result may only be used for exactly the same text and types. The fingerprint is keyed with a secret of the app, because a short text could otherwise be guessed from it.
- **Stale results after a new detector model.** The entries expire after 7 days, and the core can void them.
- **Longer waiting under load.** Waiting replaces a failure; the total limit stays.

## Required evidence
- DCM-PRIV-16-T1: the same text in another chat, by another person and in another process causes no detector call and the same masking; a changed text, changed types and a changed part cause one; replacement names stay different per chat.
- DCM-PRIV-16-T2: the stored entry holds neither text nor name; an unreachable cache, an altered entry and an entry with positions outside the text lead to a new search.
- DCM-PRIV-16-T3: a busy answer is repeated and then succeeds; a lasting busy answer ends within the total limit as `protected_content_unavailable`; an unavailable detector fails at once. The existing masking tests stay green.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- Search in parts and total limit: `src/django_core_micha/assistant/masking.py:16`-`:17` (bounds), `:68` (`_validate_spans`), `:87` (`_detect_spans`)
- Client of the detector: `src/django_core_micha/assistant/masking_detector.py:23`; every failure becomes the same `MaskingError` today, the 429 too
- Joining of the fields into one text: `src/django_core_micha/assistant/masking_selected.py:138`-`:157`
- In-memory cache per chat: `src/django_core_micha/assistant/disclosure.py:88`-`:90`, `:220`-`:243`
- Shared cache: `src/django_core_micha/settings/settings_base.py:200` (Redis, timeouts of 2 s); tests run on `LocMemCache`
- Detector (read only): `webapp-management/ansible/roles/pii_detector/files/detector_process.py:95` (`infer`, one waiter, 4 s), `detector_http.py:192` (429 `busy`, 504 `timeout`, 503 otherwise)
- Callers and tests: `src/django_core_micha/assistant/tests/masking_support.py`, `test_chat_masking_modes.py`, `test_mcp_disclosure.py`, `test_mcp_masking_modes.py`, `test_protected_provider_disclosure.py`; new test `test_masking_reuse.py` in the same folder
- Changelog: `CHANGELOG.md`

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Use the configured `implementation` entry and the dispatch procedure in `orchestrate-codex/references/phase-dispatch.md`; fallback follows its "Implementation fallback" section. Dispatch only through `run-worker.py --wo DCM-PRIV-16 --repo django-core-micha`.

Launch evidence: <fill per the shared adapter>.

## Review routing

Tier 3: general lenses and `sec_review`, concurrently. No frontend in the diff.

## Verification

`tests.py --wo DCM-PRIV-16 --select` once after the last fix; the shared core allows `--full shared-core`. Acceptance through `acceptance.py`.

## Register + commit

- Register through `wo.py`, status `in-review` until the shared release. `pyproject.toml` keeps its version: `publish.yml` uploads only a version higher than the one on PyPI. Push code, tests and changelog, only own files (`work-orders/flakes.jsonl` is foreign), and confirm in the run of `publish.yml` that the upload was skipped.
- No step in `maana`; it follows with DCM-BILL-42.
- The time of a first and a second search of the same synthetic text on staging is read with DCM-BILL-42.

## Gate record

Gate #1 approved by the operator 2026-12-23 (coordination chat "Koordination Umsetzung Aufträge": the operator pasted the table of DCM-CHAT-49, UCM-CHAT-38, UCM-BILL-20 and DCM-PRIV-16 with their start order and asked to coordinate the implementation)

2026-12-23 · Operator · decision "releases erst nach Ende der Reihe" (chat "Core Expert"): code, tests and changelog land on `main` without a new version; one shared version, the pin in `maana` and the staging checks of DCM-CHAT-49, DCM-PRIV-16, DCM-BILL-41 and DCM-BILL-42 follow with DCM-BILL-42. Parts A to C were adapted to this by the coordinating chat before the start.

## Completion


<!-- acceptance:begin -->
Acceptance (tests, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| DCM-PRIV-16-T1 | T | pass | 2026-12-23 10:44 | .claude/scratch/acceptance-DCM-PRIV-16 @e82effd+24d21c6e; scope backend, 19 tests, batched x2; shared batch wall 30.38s; reported test time 27.97s; files/classes: src.django_core_micha.assistant.tests.test_chat_masking_modes 10.96s, src.django_core_micha.assistant.tests.test_masking_reuse 0.46s, src.django_core_micha.assistant.tests.test_mcp_disclosure 4.64s, src.django_core_micha.assistant.tests.test_mcp_masking_modes 8.59s, src.django_core_micha.assistant.tests.test_protected_provider_disclosure 3.32s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-PRIV-16-T2 | T | pass | 2026-12-23 10:44 | .claude/scratch/acceptance-DCM-PRIV-16 @e82effd+24d21c6e; scope backend, 19 tests, batched x2; shared batch wall 30.38s; reported test time 27.97s; files/classes: src.django_core_micha.assistant.tests.test_chat_masking_modes 10.96s, src.django_core_micha.assistant.tests.test_masking_reuse 0.46s, src.django_core_micha.assistant.tests.test_mcp_disclosure 4.64s, src.django_core_micha.assistant.tests.test_mcp_masking_modes 8.59s, src.django_core_micha.assistant.tests.test_protected_provider_disclosure 3.32s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-PRIV-16-T3 | T | pass | 2026-12-23 10:44 | .claude/scratch/acceptance-DCM-PRIV-16 @e82effd+24d21c6e; scope backend, 117 tests, batched x2; shared batch wall 30.38s; reported test time 27.97s; files/classes: src.django_core_micha.assistant.tests.test_chat_masking_modes 10.96s, src.django_core_micha.assistant.tests.test_masking_reuse 0.46s, src.django_core_micha.assistant.tests.test_mcp_disclosure 4.64s, src.django_core_micha.assistant.tests.test_mcp_masking_modes 8.59s, src.django_core_micha.assistant.tests.test_protected_provider_disclosure 3.32s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
<!-- acceptance:end -->

<!-- closeout:begin -->
Close-out (generated by closeout_render.py from records; edit only outside these markers)

- Tier: 3
- Tests: gate backend: affected set GREEN listed 402 green 402 red 0 flaky-known 0 (source: .claude/scratch/test-gate/django-core-micha/DCM-PRIV-16/backend.json)
- Acceptance: 3 pass, 0 fail, 0 unclear (source: django-core-micha/work-orders/DCM-PRIV-16.md, acceptance block)
- Review: agy/gemini-helium-medium, agy/gemini-helium-high, claude/haiku · lenses: requirements, engineering, tests, sec_review · 62 raised · 17 accepted · worst accepted: defect (source: .claude/scratch/review-quality/ledger.jsonl, .claude/scratch/review-DCM-PRIV-16-r1/collected.json, .claude/scratch/review-DCM-PRIV-16-r2/collected.json)
- Findings not accepted: beaab257 none-for-rejected already_handled; d80a0480 none-for-rejected already_handled; 3097d5ef none-for-rejected duplicate; 92412854 none-for-rejected other; f9f1ce69 none-for-rejected incorrect; b35123f4 none-for-rejected duplicate; 6deb85ea none-for-rejected by_design; 0bbe70b5 none-for-rejected other; 08f71f2f none-for-rejected incorrect; 88496d8e none-for-rejected by_design; f565d534 none-for-rejected duplicate; 8d652a8d none-for-rejected by_design; aec09797 none-for-rejected duplicate; 2bd879f1 none-for-rejected by_design; 8072909f none-for-rejected by_design; f3025a4d none-for-rejected incorrect; 44c39b01 none-for-rejected already_handled; 0f44f613 none-for-rejected by_design; 8086ea38 none-for-rejected incorrect; b08d16fa none-for-rejected other; f04138a6 none-for-rejected incorrect; d7b35e6d none-for-rejected other; 8ea101d5 none-for-rejected other; 0138e690 none-for-rejected already_handled; efc3230a none-for-rejected other; b9079370 none-for-rejected incorrect; baeb31b2 none-for-rejected already_handled; 925e5b98 none-for-rejected already_handled; f9a8635b none-for-rejected by_design; b2c121e4 none-for-rejected by_design; 4da523bb none-for-rejected incorrect; 46a9d05e none-for-rejected other; 91dd1fa3 none-for-rejected by_design; 3550929a none-for-rejected by_design; 344c08be none-for-rejected already_handled; f0eb66c5 none-for-rejected other; fa21c60b none-for-rejected incorrect; 984e9179 none-for-rejected incorrect; 8ba48dcd none-for-rejected by_design; bb317fbf none-for-rejected incorrect; 4e53ae90 none-for-rejected by_design; dd27d0c2 none-for-rejected by_design; d420a05e none-for-rejected by_design; 03a03cab none-for-rejected by_design; db89ae4f none-for-rejected by_design [Judgement: by design = asked for in Part A (one result for all people and chats, the shared cache, waiting within 30 s, only positions and types kept, the core voids entries); incorrect = checked against code and green tests (the cache is cleared before the chat tests through `protected_setup`, `email` is part of the searched types); already handled = the only caller turns a raw `TimeoutError` into `MaskingError`, and every cache call is bounded by the 2 s socket timeout and left alone after a failure]
- Carried: opened dee9ef88, f76f1df2, 91857476, b711fd7d, 2a17f991, 11643c65; resolved none (source: django-core-micha/work-orders/carried.md)
- Runtime/model: agy/gemini-helium-medium, agy/gemini-helium-high, claude/haiku
- Part B: errors: line of `_validate_spans` (:56, not :68) and the bounds (:15-:16) off, found by the Orchestrator
- Lessons learned: a result cache in front of a call that tests fake makes the tests of the core and of the apps share answers; a fake of `MaskingDetector.detect` needs an empty cache per test
<!-- closeout:end -->

Notes of the Orchestrator

- Writers: implementation `claude/sonnet` (route `claude_api`, L3, effort high), fix of the round 1 findings `claude/sonnet` (L2, effort medium); Codex skipped (quota hold). The writers had no shell; the hook canary did not run, so hook coverage of the writer runs is unverified.
- Review rounds: 2 (round 1 full, round 2 closing, no blocker). The round 1 test-lens blocker was refuted.
- Beyond the map: long texts are now split where the content says (parts of 800 to 1200 characters), because fixed distances would move every later part after a change of length and nothing would be reused.
- What "a part that did not change" means: a kept result belongs to one text as sent to the detector. Fields joined into less than 1200 characters are one part, so a change of one field searches all of them again.
- For Infra and the operator: after a new detector model the kept results stay valid for up to 7 days unless `RESULT_GENERATION` is raised, which needs a core release.
- Not measured: queued requests against the 5 s limit of one request, and the longer first search of long texts (both in `carried.md`, to be read with the staging timing of DCM-BILL-42).
- For the pin in `maana` (DCM-BILL-42): tests of the app that fake the detector have to clear the cache between tests.
- Staging read 2026-12-23 with 5.4.0 in Maana (synthetic text of 1150 characters): first search 3.3 to 3.7 s, second 0.00 s. Two or three simultaneous first searches: in 9 of 10 groups at least one failed at the 5 s limit of a request. Cause as carried in dee9ef88: the detector holds a request up to 4 s in its queue, the core ended the whole request after 5 s.
- Fix, released as 5.4.1 with DCM-BILL-42 (which owns the version): the queue wait comes on top of the configured search time. Measured on staging before the release with 9 s per request: 14 of 14 simultaneous searches succeeded, the third after 6.9 to 7.7 s. Author: the Orchestrator (native/opus). Affected masking tests: 165 green.
- Delta review of the fix by two fresh native reviewers (regression, sec_review); the records of rounds 1 and 2 are not on this PC, so `review-lenses.py --delta` could not attach. 1 raised, 1 accepted (nit, doc sentence added).
- f76f1df2 (first search of a long text takes a few more requests) stays carried: not measured.
- Staging read with the released 5.4.1 (Maana `a2bfb12`, `/api/healthz` 200 with `a2bfb12`, database, cache, migrations and config ok; load average 5 to 6): first search 3.2 s, second 0.00 s, two at once 2.2 and 4.6 s, three at once 2.1 to 2.4 s, 4.3 to 4.7 s and 6.7 to 7.0 s. 14 of 14 simultaneous searches succeeded. Maana's 121 tests around masking are green on 5.4.1.
