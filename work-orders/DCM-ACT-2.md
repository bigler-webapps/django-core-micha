# DCM-ACT-2 - Activity counts people per area, and forgets who they were

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Goal: The activity of the core stores for each person and each hour how many seconds they were present in one object, for a year. It cannot say which parts of an app are used, how use develops, or who has never opened something, and it returns single people. No team can work with that, and it keeps more about people than anybody needs.
- Expected outcome: An app reports only that a signed-in person opened an area. The core answers how many people that were, per day and month, compared between objects, and how many of the expected people never came. It never answers who. After three months only sums are left. jg-ferien is the first and at present the only app that uses it (JG-UX-88).
- Existing capabilities: `django_core_micha.activity` with one policy per app that decides who may record and who may read and that refuses if none is there; the scheduler for nightly commands. The view for it is UCM-CHART-20.

## Scope + non-goals
- In scope, binding criteria:
  - **F01** What is recorded: person, day, scope and area, once per day. Not the time of day, not a duration, not an address, not a title. Repeating it changes nothing and is no error.
  - **F02** Only known areas: the app declares its areas; anything else is refused and not stored. An area has a name of the app for display, never a text that came with the call.
  - **F03** One visit, several scopes: the app says on the server for which scopes a visit counts, for example an event, its department and the whole organisation. A person counts once per day and scope. The browser cannot name further scopes.
  - **F04** Who is recorded: signed-in people whom the policy allows in that scope. No visitors, and nobody while they look at the app as another person; the app can say so in its policy. The number of calls per person is limited.
  - **F05** The day: days, weeks and months follow the time zone of the app, also at the change of the clock and at midnight.
  - **F06** Numbers for a scope: people in the last 7 or 30 days with the value per day, and for the last twelve months the people per month and their average. With them the same length of time before, only if it was counted completely, and the first day that was counted. Days without anybody are zero, days before the counting are missing.
  - **F07** Areas: per area the people of the same span, for the year the average per month, the most used first.
  - **F08** Comparison: for many objects at once how many people have opened each, and how many of the expected people never did. The app says on the server who is expected. The list of objects is what the app allows the reader to see. The number of queries does not grow with the number of objects.
  - **F09** One object: people who have opened it, the expected ones who have not, and its areas over the time for which people are still known.
  - **F10** Never who: no answer, no error, no log line and no export for readers contains a person, an id of one or a list from which one could be read. The former query keeps its form for apps that use it.
  - **F11** Forgetting: rows with a person are deleted after three months; the app can choose less, not more. Before that their sums per day and per month are stored without a person. Whether a person has opened an object is kept until the app says that the object has ended; then the two numbers are fixed and the rows go.
  - **F12** One command for the night does all of F11. Running it twice changes nothing, missed nights are made up, and an interruption leaves neither lost sums nor sums counted twice. A sum is stored before its rows are deleted, or neither happens.
  - **F13** A deleted account takes its rows along; sums and fixed numbers stay.
  - **F14** Taking over: an app can hand over once who opened an object before and when for the first time, and fixed numbers for objects that have ended. The counting over time does not start earlier through this.
  - **F15** Who reads: only whom the policy of the app allows for that scope, by a right of its own that is off if the app does not declare it. The refusal looks like something that does not exist.
- Deliberately keeps: the tables, addresses and answers of today. They are marked as outgoing in documentation and change log and go with the next major version.
- Explicit non-goals / do-not-touch:
  - No duration, no path through the app, no device, no comparison between people, no export.
  - No scope, area or word of a certain app in the core.
  - Not part of it: 7e9488d9 (DCM-SEC-14), it concerns the former call.
- Carried: none

## Tier · precondition / gate
- Tier: 3 (a new right to read, and what is kept about people and for how long). Additive; a minor release. Effort: 5/10.
- Precondition: none. JG-UX-88 needs it published.
- Rollback: older code runs on; the new tables are then not used.

## Risks
- A sum must be right when its rows are gone. F12 is the core of this order.
- Small groups: with one expected person "never opened" names that person. The readers know their participants anyway; the core does not hide small numbers, and the documentation says so.
- Many people open the app at the same moment, for example before an event. Recording must be one short write and must never fail the page.

## Required evidence
- T1 `activity/tests/test_visits.py` (new): F01 to F05 with midnight and both changes of the clock, two calls at once, a foreign area, an additional scope from the browser, a policy without the new rights.
- T2 `activity/tests/test_visit_numbers.py` (new): F06 to F10, F15: empty, first day, incomplete time before, a person in several areas and days, many objects with a fixed number of queries; answers and errors searched for people.
- T3 `activity/tests/test_visit_closing.py` (new): F11 to F14: twice, after missed nights, interrupted between sum and deletion, an end that moves, a deleted account, taking over twice.
- T4 the existing tests of the activity, unchanged.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- Paths are below `src/django_core_micha/`, read at `main` 37886fc3 (version 5.5.1).
- Activity today: `activity/models.py` (`ActivityBucket` with app key, content type and object id, `floor_to_bucket_start`), `activity/services.py`, `activity/policy.py` (`ActivityPolicy`, `register_activity_policy`, refusal without a policy), `activity/views.py` and `activity/urls.py` (`ping/`, `query/`), `activity/serializers.py`.
- Deleting today: `activity/management/commands/cleanup_activity_buckets.py`, setting `ACTIVITY_RETENTION_DAYS` with 365 as default; it stays for the former rows.
- Migrations: only `activity/migrations/0001_initial.py` exists; new tables only.
- Nightly runs: `scheduler/{declaration,engine,runner}.py`; an app names its commands in `SCHEDULED_COMMANDS`.
- Tests: `activity/tests/{test_policy,test_services,test_views}.py`.
- Documentation: `CHANGELOG.md`, `README.md`, `docs/design/privacy.md`; the entry of the capability in `webapp-management/SHARED_CAPABILITIES.md` follows with the landing.
- Consumer (read only): `jg-ferien/backend/events/activity_policy.py`, `backend/events/apps.py`.

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Follow `orchestrate-codex` and its `references/phase-dispatch.md`; two implementers (feature, tests).

## Review routing

Tier 3: requirements, engineering, tests, `sec_review`. The security lens gets F02, F03, F08, F10, F11 and F15 by name.

## Verification

Affected set; acceptance protocol `work-orders/DCM-ACT-2.acceptance.json`.

## Register + commit

Row DCM-ACT-2, short title "Aktivität: Personen zählen, vergessen". The push to `main` publishes the next minor version (normal flow).

## Gate record

Gate #1 approved by the operator 2026-12-24 ("Ja, freigeben", Expertenchat UX-Audit, one release for DCM-ACT-2, UCM-CHART-20, JG-UX-88, JG-UX-89, JG-UX-90 and JG-PWA-1)

## Completion
