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
