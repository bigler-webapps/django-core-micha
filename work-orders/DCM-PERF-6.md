# DCM-PERF-6 — Fewer database queries for notification settings and the user list

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Goal: the signed-in start of an app waits less for the server. Two shared routes ask the database again for every row they return, and some built files are cached for hours instead of permanently.
- Expected outcome: both routes give the same answers as today with a number of queries that does not grow with the number of rows. Built files whose name has no lower-case letter in its hash get the permanent cache header.
- Measured 2026-12-28 on the staging of jg-ferien (60 users, 22 declared pairs), each route alone:
  - notification settings (`preferences/channel-matrix/`): 80 queries, 188 ms; about 510 ms during the start of the app, when more than 20 requests arrive at once;
  - user list (`/api/users/`): 70 queries, 464 ms; 60 of them read the second factors, one query per person;
  - production of jg-ferien serves its main file `index-271YRHRY.js` with `max-age=14400`. In 18 local builds of the apps, 26 of 606 file names miss the rule for this reason, mostly one font file that every app ships. Whether the main file is hit changes by chance with every build.
- Existing capabilities: the rule for one pair (`is_channel_enabled`), the security state of one person (`get_user_security_state`) and the rule for unchangeable files (`immutable_file_test`) exist in the core.

## Scope + non-goals
- In scope, binding criteria:
  - **DCM-PERF-6-F01** Reading the notification settings takes at most five queries in the view, whether an app declares two pairs or fifty. Every row has the same fields and values as today, for all five levels of precedence.
  - **DCM-PERF-6-F02** The precedence of the five levels is written down in one place. The settings page and the sending of messages cannot come to different answers.
  - **DCM-PERF-6-F03** The user list reads the second factors of all listed people with one query. Every row has the same `security_state` as today. Apps that build their list on the queryset of the core receive this without a change of their own.
  - **DCM-PERF-6-F04** The gain of F03 applies to lists only. The own account, a single person, the sign-in and every permission check read the second factors fresh from the database, as today. Nothing is kept from one request to the next.
  - **DCM-PERF-6-F05** A file directly below the static prefix also counts as unchangeable when the eight characters at the end of its name contain capital letters and digits but no lower-case letter, such as `index-271YRHRY.js` and `dm-sans-latin-ext-500-normal-DR84L5F-.woff`.
  - **DCM-PERF-6-F06** Names without a capital letter in these eight characters keep the short cache time, even when they are a real hash. Files with ordinary names look the same (`logo512-maskable.png`, `gustav-haas-exact-variant1.png`), and a wrong permanent header cannot be taken back from a browser. The same holds for names of digits only and of capital letters only.
- Changelog and patch version.
- Replaces / removes: nothing.
- Explicit non-goals / do-not-touch:
  - No change to who sees whom, to the fields of an answer, to the policy for the second factor or to a preference of a person.
  - No reuse of database connections and no pool: this touches every app at once and gets its own examination.
  - No change to the daily mail run and to the sending of messages beyond F02.
  - No migration, no new setting, no new package, no change in ui-core-micha or in an app.
- Carried: none

## Tier · precondition / gate
- Tier: 2: same answers with fewer queries, a cache rule behind a patch release. `auth/security.py` is touched for reading only; no authentication or authorization decision changes. Effort: 3/10.
- Precondition: none.

## Risks
- A wrong value in `security_state` could hide or show the request to set up a second factor. The rows of a list must never mix the factors of two people.
- An app may override the queryset of the list or hand plain objects to the serializer. The state must then be read as today, not be reported as "no second factor".
- A file with an ordinary name of capital letters and digits, such as `Flyer-BERN2027.pdf` directly below the static prefix, would get the permanent header and stay old in browsers after a change. No such file exists in the apps today (checked 2026-12-28); the changelog names the rule.

## Required evidence
- New `src/django_core_micha/notifications/tests/test_preference_queries.py`: the same number of queries for two and for twenty declared pairs, at most five; for each level of precedence and all channels the row equals `is_channel_enabled`; the choices of another person have no influence (F01, F02).
- New `tests/test_user_list_queries.py`: one query on the second factors for three and for ten people; people with an authenticator app, a passkey, recovery codes, several and none get the same state as from `get_user_security_state` for the single person; an object without preloaded factors is read from the database; a factor added after the list was read is visible in the own account at once (F03, F04).
- `tests/test_static_immutable.py`, extended by the names of F05 and F06; its present names keep their result.
- Existing, unchanged: `src/django_core_micha/notifications/tests/test_preference_matrix.py`, `src/django_core_micha/notifications/tests/test_declared_channel_defaults.py`, `tests/test_auth_perf.py`.
- The gain in time is measured on the staging of jg-ferien with the pin bump there, not in this order.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- `src/django_core_micha/notifications/views.py:448` `ChannelMatrixView`: `row` reads the choice and calls `is_channel_enabled`, which reads the same choice again; `patch` uses `row` for one pair.
- `src/django_core_micha/notifications/prefs.py:11` `is_channel_enabled`: the five levels, up to three queries per call. Other callers: `notifications/router.py:38`, `notifications/todo/digests.py:147`, `:231`, `:255`, `is_digest_email_enabled`, and `spesix/backend/claims/notifications.py` and tests in jg-ferien; the signature stays.
- `src/django_core_micha/notifications/dispatch.py:35` `_recipient_language`: reads `user.contact_profile` once per person.
- `src/django_core_micha/auth/security.py:104`: the query per person, inside `get_user_security_state`.
- `src/django_core_micha/auth/serializers.py:201` `get_security_state`, used for lists and for the own account.
- `src/django_core_micha/auth/views.py:261` `BaseUserViewSet.get_queryset`, `:392` `current`. Example of an app that extends it: `jg-ferien/backend/users/views.py` (`_with_membership_prefetches`).
- `src/django_core_micha/settings/_static_files.py:39` `_is_vite_hashed_asset`.
- Other places that read the factors and stay as they are: `auth/admin_mfa_middleware.py:143`, `auth/account_deletion_confirmation.py:78`, `auth/views.py:927`.
- `CHANGELOG.md`, `pyproject.toml` (version 5.15.2 today).
- Tests: the test settings use the plain Django user without a profile model and set no `ROOT_URLCONF`; `test_preference_matrix.py:103` calls the view directly, `tests/test_auth_perf.py` counts queries.
- Environment: tests need `.venv-test/Scripts` first in PATH.

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Dispatch through `run-worker.py --wo DCM-PERF-6 --repo django-core-micha` per `orchestrate-codex/references/phase-dispatch.md`.

## Review routing

Tier 2: lenses `requirements`, `engineering`, `tests`. Name to the engineering lens: two people whose factors could be mixed, a list
without preloaded factors, and any reuse of preloaded factors in a permission check. If the diff changes such a decision, stop: Tier 3.

## Verification

The tests of Part A, no whole suite locally; the publish run is the full suite. Acceptance: `work-orders/DCM-PERF-6.acceptance.json`.

## Register + commit

Patch release; confirm it on PyPI. Report the version so that jg-ferien can take it with its next pin bump and repeat the two measurements.

## Gate record

Gate #1 approved by the operator 2026-12-28 (JG Expert chat: "Freigeben", for DCM-PERF-6 including the read-only change around `auth/security.py` and the publication as a patch version; it covers Part A as of 1f443c8).

## Completion
