# DCM-PWA-1 - The server side of apps that work without a network

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Goal: Several apps keep parts of themselves on the device, each in its own way. None can switch that off from the server, and an action that was sent twice or hours late is handled by each app alone, or by none.
- Expected outcome: The core delivers the worker of an app correctly, can switch saving off for all devices with one setting, and applies an action from a device exactly once and in the right order. The device side is UCM-PWA-1. jg-ferien uses both first (JG-PWA-1); no other app changes.
- Existing capabilities: the immutable static files, the scheduler for nightly commands, the check of an id for a repeated message in `messaging` (for messages only). Cinevia has its own check for repeated actions in the cache; it is the model, not a dependency.

## Scope + non-goals
- In scope, binding criteria:
  - **F01** The worker: the core answers `/sw.js` at the root with the right type and so that neither browser nor Cloudflare keeps a copy, without sign-in and without a cookie. If the file is missing, the answer is a plain "not found", never the page of the app.
  - **F02** Off by default: without the setting the app delivers the worker it has today, and nothing else changes.
  - **F03** Switched off again: an app that used the offline part and turns the setting off delivers the second worker file of UCM-PWA-1, which removes what was saved and keeps push messages. This works on devices whose saved app is broken, because the browser fetches the worker itself.
  - **F04** Once: an action carries an id from the device. The first call with it is applied; a repeated one changes nothing and gets the same answer. Two calls at the same moment are applied once. If applying fails, nothing is noted and the action can be sent again.
  - **F05** In order: the app names what the action changes, for example one tick. If something later was already applied there, the older action is answered as overtaken and changes nothing. A change made with a network counts with its time too.
  - **F06** The time: it is the time of the action by the clock of the server. The device sends its present time along, and the difference is corrected. No action lies in the future, and a device with a wrong clock does not win for ever.
  - **F07** Rights: the app checks at the moment of sending whether the person may do this now; the core never skips or replaces that check. Applied, repeated, overtaken, refused and no longer there are five answers a device can tell apart without reading a text.
  - **F08** Limits: signed-in people only, an id belongs to one person and is of no use to another, actions older than 30 days are refused, and calls per person are limited.
  - **F09** What is kept: person, id, what was changed, time and answer, no content. After 30 days a nightly command deletes it; running it twice changes nothing. A deleted account takes its rows along. Nothing of it stands in the log.
- Deliberately keeps: the check of repeated messages in `messaging`; the delivery of the worker in apps that do not switch over.
- Explicit non-goals / do-not-touch:
  - No word, area or rule of a certain app. No list of actions in one call, no sending without the app being open.
  - Cinevia, Gustav, kira, maana and spesix are not changed; each can switch over when something is due there.
- Carried: none

## Tier · precondition / gate
- Tier: 3 (actions of a person are applied later, and rows about people are kept). Additive, new table only; a minor release. Effort: 4/10.
- Precondition: none. UCM-PWA-1 and JG-PWA-1 need it published.
- Rollback: older code runs on; the new table is then not used.

## Risks
- Main risk: an action that is noted but not applied, or applied but not noted. Both happen together or neither (F04).
- Switching off must not depend on the saved app. That is why the server changes the worker and no page asks for a setting (F03).

## Required evidence
- T1 `src/django_core_micha/offline/tests/test_worker_delivery.py` (new): F01 to F03: headers, missing file, no cookie, setting never set, on, and off again.
- T2 `src/django_core_micha/offline/tests/test_device_actions.py` (new): F04 to F08: twice, at the same moment, failure while applying, overtaken, network and device mixed, clock wrong in both directions, lost right, foreign id, too old.
- T3 `src/django_core_micha/offline/tests/test_action_cleanup.py` (new): F09.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- Paths are below `src/django_core_micha/`, read at `main` 22da706 (version 5.5.1).
- Apps of the core and their registration: `settings/settings_base.py:104-110`; addresses of the API: `api_urls.py`.
- Static files: `settings/_static_files.py`, `settings/settings_base.py:288-301`.
- Model for a repeated id: `messaging/views.py:118` (`_idempotency_request_id`).
- Limits per person: `auth/throttles.py`. Log filter: `logging_filters.py`. Deleting at night: `scheduler/{declaration,engine,runner}.py` with `activity/management/commands/cleanup_activity_buckets.py` as pattern.
- Today's delivery in apps (read only): `jg-ferien/backend/backend/views.py:13` with `backend/tests/test_service_worker.py`; `spesix/backend/backend/views.py:23`.
- Model for actions (read only): `Cinevia/backend/cinevia/services/client_action.py`.
- Documentation: `CHANGELOG.md`, a page of its own beside `docs/design/bootstrap.md`, `docs/design/privacy.md`; the entry in `webapp-management/SHARED_CAPABILITIES.md` follows with the landing.

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Follow `orchestrate-codex` and its `references/phase-dispatch.md`; two implementers (feature, tests).

## Review routing

Tier 3: requirements, engineering, tests, `sec_review`. The security lens gets F01, F03, F04, F07, F08 and F09 by name.

## Verification

Affected set; acceptance protocol `work-orders/DCM-PWA-1.acceptance.json`.

## Register + commit

Row DCM-PWA-1, short title "Offline: Notschalter, Aktionen einmal". New prefix `PWA-*` in `WORK_ORDERS.md`. The push to `main` publishes the next minor version (normal flow).

## Gate record

Gate #1 approved by the operator 2026-12-24 (chat "Ja, freigeben" to the question naming DCM-PWA-1, UCM-PWA-1, JG-UX-91 and JG-PWA-1 including the browser test for offline).

## Completion


<!-- acceptance:begin -->
Acceptance (tests, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| DCM-PWA-1-T1 | T | pass | 2026-12-24 14:13 | .claude/scratch/acceptance-DCM-PWA-1 @c8becef+cb2677cf; scope backend, 21 tests, batched x3; shared batch wall 14.25s; reported test time 12.16s; files/classes: src.django_core_micha.offline.tests.test_action_cleanup 0.10s, src.django_core_micha.offline.tests.test_device_actions 11.76s, src.django_core_micha.offline.tests.test_worker_delivery 0.29s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-PWA-1-T2 | T | pass | 2026-12-24 14:13 | .claude/scratch/acceptance-DCM-PWA-1 @c8becef+cb2677cf; scope backend, 53 tests, batched x3; shared batch wall 14.25s; reported test time 12.16s; files/classes: src.django_core_micha.offline.tests.test_action_cleanup 0.10s, src.django_core_micha.offline.tests.test_device_actions 11.76s, src.django_core_micha.offline.tests.test_worker_delivery 0.29s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-PWA-1-T3 | T | pass | 2026-12-24 14:13 | .claude/scratch/acceptance-DCM-PWA-1 @c8becef+cb2677cf; scope backend, 7 tests, batched x3; shared batch wall 14.25s; reported test time 12.16s; files/classes: src.django_core_micha.offline.tests.test_action_cleanup 0.10s, src.django_core_micha.offline.tests.test_device_actions 11.76s, src.django_core_micha.offline.tests.test_worker_delivery 0.29s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
<!-- acceptance:end -->

<!-- closeout:begin -->
Close-out (generated by closeout_render.py from records; edit only outside these markers)

- Tier: 3
- Tests: gate backend: GREEN listed 4238 green 4228 red 0 flaky-known 0 removed 3 (source: .claude/scratch/test-gate/django-core-micha/DCM-PWA-1/backend.json)
- Acceptance: 3 pass, 0 fail, 0 unclear (source: django-core-micha/work-orders/DCM-PWA-1.md, acceptance block)
- Review: agy/gemini-helium-medium, agy/gemini-helium-high, claude/haiku · lenses: requirements, engineering, tests, sec_review · 51 raised · 29 accepted · worst accepted: defect (source: .claude/scratch/review-quality/ledger.jsonl, .claude/scratch/review-DCM-PWA-1-r1/collected.json, .claude/scratch/review-DCM-PWA-1-r2/collected.json)
- Findings not accepted: 3e77cae1 none-for-rejected by_design; aa60eb4a none-for-rejected by_design; f45c862a none-for-rejected incorrect; 918bb34e none-for-rejected other; 9717235c none-for-rejected duplicate; ee1cbc6e none-for-rejected by_design; c90a732a none-for-rejected other; deb7807c none-for-rejected other; b4ef1597 none-for-rejected other; faf22fc9 none-for-rejected by_design; df8ed02a none-for-rejected by_design; b01e008a none-for-rejected by_design; eda29a95 none-for-rejected by_design; 729c4b8e none-for-rejected incorrect; 51bdc4e2 none-for-rejected by_design; c1d4c99f none-for-rejected by_design; 33bd40f1 none-for-rejected by_design; fbc82b6e none-for-rejected other; cf8ce763 none-for-rejected by_design; b9a5d458 none-for-rejected by_design; 9e92e196 none-for-rejected by_design; dc2b52dd none-for-rejected by_design [Judgement: add per-finding reason text]
- Carried: opened c1921f3c, 15d34779, 8b4ff3c5, 5147aaab; resolved none (source: django-core-micha/work-orders/carried.md)
- Runtime/model: agy/gemini-helium-medium, agy/gemini-helium-high, claude/haiku
- Part B: accurate
- Lessons learned: a delta lens that never launched (Windows lock on `.claude/worker-status.json`) cannot be retried with an unchanged patch; a `git pull` in `webapp-management` during a round changes the review prompts, so retry a failed lens with `--retry-snapshot`.
<!-- closeout:end -->

Implementation: two implementers (feature, tests) and one fix worker, all `claude_subscription/sonnet` (Codex on quota hold); one fix by the Orchestrator before the review (the nightly cleanup could delete a target row between insert and lock and turn an action into `gone`).

Review round 1: four lenses ran, no blocker, eight accepted defects, all accepted findings fixed. The delta review of the fixes did not run: both lenses stopped at the launch on the `worker-status.json` lock, and a delta attempt has no retry. The second review therefore ran as a full round 2 (`phase-review.md`, the unverified-lens case); it closes the review. Round 2: no blocker. Its `tests` lens succeeded on a `--retry-snapshot`, but the ledger did not parse its 13 items (the counts above exclude them); hand triage: items 1 (Django clears the finder cache when `STATICFILES_DIRS` changes), 5 (a resend after cleanup is the too-old case), 8, 9, 10 and 13 (`makemigrations --check` was run: no changes) rejected; items 2, 3, 4, 6, 7, 11 and 12 accepted as nits and carried.

Findings not accepted, reasons: `by_design` the behaviour is what Part A or the contract asks for (throttle floor, client-supplied times, sw.js read per request, finders as WhiteNoise uses them, refused rows kept for the repeat answer); `incorrect`/`other` the claim does not hold on this stack (PostgreSQL, fast delete).

After round 2 (small later change): three clarifying sentences in `docs/design/offline.md` (nothing in front of Django may answer `/sw.js`; any `ObjectDoesNotExist` answers `gone`; the retention covers late retries, not forged times). Documentation only, no code or test changed.

Publish: run 51593201807 green; 5.7.0 (wheel and sdist) confirmed on PyPI on 2026-12-24. The row in `webapp-management/SHARED_CAPABILITIES.md` landed with it.

Tests: full core suite green after the fixes. `messaging` `test_last_message_is_none_bounded_and_reflects_special_kinds` flaked for the second time and passed on rerun: defect row DCM-CI-4.