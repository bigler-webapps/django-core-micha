# DCM-BILL-43 — The shared balance follows the owner of a project; seats without teams

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Goal: an app whose projects belong to one person can use a subscription for several persons without teams. Maana has only projects and invited persons (decision of the operator, 2026-12-23).
- Today: the shared balance pays only in projects the payer has bound by hand, every seat has to be accepted, and the core sends its own mail with every invitation.
- Expected outcome, all of it opt-in; an app that sets nothing keeps today's behaviour unchanged:
  - **BILL43-01 The app names owners and persons.** One setting, `DCM_BILLING_PROJECTS`, names an object of the app with two read-only answers: `owners(project_refs)` returns the owner's user id per reference, for many references at once, without an entry for an unknown one; `people(payer)` returns the persons of the projects this payer owns, each with a display name: members with their user id and, if the app shows it to the payer anyway, an address; open project invitations with the address the payer typed. The four following points apply only with this setting.
  - **BILL43-02 Who pays.** The shared balance pays a call exactly when the project belongs to the payer of the live team the caller pays for or has a seat in. Everywhere else own tokens pay, also in projects of a seat holder and in an unknown project. The fall back to own tokens when the shared balance is too small, the free groups and free apps stay as they are. The guard, `source_balance` and `GET team/sources/` give the same answer. Stored bindings are kept and have no effect.
  - **BILL43-03 The app cannot answer.** When `owners` raises or returns something unusable, the call is refused without a charge, with a documented code of its own; it is never paid from a guessed source. `GET team/sources/` answers with an error instead of a wrong source.
  - **BILL43-04 A seat with one click.** The payer gives a member of the own projects a seat that is valid at once, without a consent (decision of the operator, 2026-12-23). The server checks against `people` that this person is a member there now; an open project invitation is not enough. The person gets a mail and can give the seat back. Nobody loses a seat or a subscription by this: whoever has a seat elsewhere, pays for a team or has an unfinished purchase of one gets none, and the payer learns only that this person cannot take a seat, not why. Two requests for the last free seat give it once. A pending seat invitation to an address of that person does not hold a second place.
  - **BILL43-05 The API for the page.** `GET team/` says whether projects count by owner, also for a person without a team. The payer can read the persons of the own projects with user id, address as named by the app, name, and whether they have a seat or an open seat invitation. Every member row has a name to show, from the account or else from the app. Binding and unbinding are refused with a documented code.
  - **BILL43-06 Mails.** The mail about a given seat and, with the setting, the mail of a seat invitation speak of a seat in a subscription, not of a team, in German (du) and English, without address or price. At most one mail per payer and person in 24 hours, sent detached as today.
- For every app, with or without the setting:
  - **BILL43-07 Invitation without a mail of the core.** `team_service.invite` takes per call that the app sends the message itself. This cannot be reached through the HTTP API. The answer stays the same for every address.
  - **BILL43-08 Ending a reserved seat.** The app can end the pending invitation of a payer's team by the address it was made for, without knowing an id; no pending one is not an error.
- Release: the next free minor version, together with DCM-BILL-44, with changelog entry and documentation of the contract an app has to fulfil.
- Existing capabilities: `team_service` (seats, invitations, giving and taking back, locks), `source_balance`, the guard with its fall back, the detached mail with its 24 hours, `import_string` settings as in `DCM_ASSISTANT_BILLING_PROJECT`.

## Scope + non-goals
- In scope: the outcomes above in `django-core-micha`, their tests, `docs/design/billing.md`, `CHANGELOG.md`, the version.
- Explicit non-goals / do-not-touch: `maana` (MAANA-APP-52 adopts it) and the pins of all apps; the shared page (UCM-BILL-21); the rules for buying, cancelling and refunds; buying tokens without a subscription, which stays possible for everybody; the purchase kind `team_monthly` and the field names of the present API; removing the bindings; receipts from the shared balance (DCM-RCPT-5).
- A person who leaves the projects of the payer keeps the seat until the app or the payer takes it back through the existing function.
- The other open rows of `ai_guard.py`, `team_views.py` and `team_service.py` stay open.
- Carried: a7badfd1 (DCM-BILL-29)

## Tier · precondition / gate
- Tier: 3 (billing: who pays, and who gets paid access).
- Effort: 6/10.
- Precondition: DCM-BILL-44 has landed (same package, one writer at a time in this repo).
- Package: one Orchestrator session implements DCM-BILL-44 and then DCM-BILL-43 and releases both in one version.
- Rollback: possible at any time; without the setting the stored bindings count again.

## Risks
- **Somebody else's balance pays.** The source may follow only from the owner the app names on the server, never from a request. The tests try a foreign project, a former seat, a former owner and a change of owner between the two reads of the guard.
- **Slow or failing answers of the app.** `owners` runs under the locks of the guard and more than once per call. The documentation tells the app: only the database, no external call, no writes.
- **A seat without a consent.** It may block the person from buying a subscription with seats until they give it back; the mail and the page say how. It gives access and never takes money.
- **Names and addresses.** The payer sees only what the app names for the own projects; the core never adds an address from the account.

## Required evidence
- DCM-BILL-43-T1 `src/django_core_micha/billing/tests/test_project_owner_pays.py` (new): BILL43-02 and BILL43-03 for payer, seat holder, member without a seat, former seat, stranger, privileged person and free app; own project of a seat holder, unknown project, stored binding, change of owner between the two reads and a dissolved team between them; guard, `source_balance` and `team/sources/` agree; one question to the app for a list of 100 references.
- DCM-BILL-43-T2 `src/django_core_micha/billing/tests/test_give_seat.py` (new): BILL43-04 to BILL43-06 with every refusal, the same answer for every reason, not the payer, last seat twice at the same time, pending invitation of the same person, one mail in 24 hours, no mail after a refusal.
- DCM-BILL-43-T3 `src/django_core_micha/billing/tests/test_team_seat_invitations.py` (extended): BILL43-07 and BILL43-08, and that the HTTP API cannot suppress the mail.
- DCM-BILL-43-T4 without the setting nothing changes: `test_team_api.py`, `test_team_pool_guard.py`, `test_team_pool.py`, `test_team_membership.py`, `src/django_core_micha/assistant/tests/test_team_pool_payer.py` and `tests/test_ai_guard.py` stay green without a changed assertion; a setting that cannot be loaded is refused at the start.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- Who pays: `src/django_core_micha/billing/team_service.py:90` (`paying_source`), `:100` (`source_balance`); guard `src/django_core_micha/ai_policy/ai_guard.py:145` (`_reserve_for_project`, reads the source twice, under the user lock and then the team lock) and `:291` (`_close_abandoned_for`)
- Refusal codes of the guard and their readers: `AIUsageDenied` in `ai_policy/ai_guard.py`, `src/django_core_micha/assistant/chat_billing.py`, `assistant/turns.py`
- All readers of the bindings: `team_service.py:95`, `:350`-`:358`, `:388`; `src/django_core_micha/billing/team_views.py:51`, `:174` (reads `team.projects` directly)
- Seats: `team_service.py:219` (`invite`), `:298` (`_in_or_becoming_team`), `:305` (`_fits`), `:312` (`accept`), `:183` (`invited_addresses`); order of locks: user, then team
- API: `team_views.py:45` (`_team_body`), `:76` (`overview`), `:152` (`binding`), `:171` (`sources`); `billing/urls.py`
- Mail: `src/django_core_micha/billing/seat_invitations.py` (texts, cooldown, detached thread)
- Checks at the start: `src/django_core_micha/billing/apps.py` (ids up to `dcm_billing.E006` are taken there)
- Settings that name a function of the app: `src/django_core_micha/assistant/hooks.py:45`, `assistant/chat_billing.py:16`
- Test helpers: `src/django_core_micha/billing/tests/team_support.py`
- Documentation: `docs/design/billing.md:164`-`:224` ("Purchased teams"), `docs/design/assistant-chat.md`, `CHANGELOG.md`, `pyproject.toml`

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Use the configured `implementation` entry and the dispatch procedure in `orchestrate-codex/references/phase-dispatch.md`; fallback follows its "Implementation fallback" section. Dispatch only through `run-worker.py --wo DCM-BILL-43 --repo django-core-micha`. The tests of the core need `.venv-test/Scripts` first in the PATH.

Launch evidence: <fill per the shared adapter>.

## Review routing

Tier 3: general lenses and `sec_review`, concurrently. No frontend in the diff.

## Verification

`tests.py --wo DCM-BILL-43 --select` once after the last fix; the shared core allows `--full shared-core`. Acceptance through `acceptance.py`. Self-started CI test runs wait while more than 5 jobs wait for our runners; no CI run of its own after landing.

## Register + commit

- Register through `wo.py`. A push of `pyproject.toml` or `src/**` to `main` publishes at once: DCM-BILL-44 lands first without a version, this order raises the version for both. Only own files (`work-orders/flakes.jsonl` is foreign). Confirm the release on PyPI.
- Report the published version and the final names of settings, functions, routes and codes at once: UCM-BILL-21 and MAANA-APP-52 build on them. No step in `maana`, no promotion.

## Gate record

Gate #1 approved by the operator 2026-12-23 (chat "AUTH-Aufgaben koordinieren": "alles ist freigegeben ausser UCM-BILL-21", in answer to the question about DCM-BILL-44 and DCM-BILL-43).

## Completion


<!-- acceptance:begin -->
Acceptance (tests, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| DCM-BILL-43-T1 | T | pass | 2026-12-23 15:49 | .claude/scratch/acceptance-DCM-BILL-43 @e0d3d34+f97c7dc6; scope backend, 43 tests, batched x4; shared batch wall 41.41s; reported test time 33.03s; files/classes: src.django_core_micha.assistant.tests.test_team_pool_payer 6.14s, src.django_core_micha.billing.tests.test_give_seat 2.59s, src.django_core_micha.billing.tests.test_project_owner_pays 13.63s, src.django_core_micha.billing.tests.test_team_api 2.22s, src.django_core_micha.billing.tests.test_team_membership 2.09s, src.django_core_micha.billing.tests.test_team_pool 1.48s, src.django_core_micha.billing.tests.test_team_pool_guard 2.39s, src.django_core_micha.billing.tests.test_team_seat_invitations 0.59s, tests.test_ai_guard 1.89s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-BILL-43-T2 | T | pass | 2026-12-23 15:49 | .claude/scratch/acceptance-DCM-BILL-43 @e0d3d34+f97c7dc6; scope backend, 29 tests, batched x4; shared batch wall 41.41s; reported test time 33.03s; files/classes: src.django_core_micha.assistant.tests.test_team_pool_payer 6.14s, src.django_core_micha.billing.tests.test_give_seat 2.59s, src.django_core_micha.billing.tests.test_project_owner_pays 13.63s, src.django_core_micha.billing.tests.test_team_api 2.22s, src.django_core_micha.billing.tests.test_team_membership 2.09s, src.django_core_micha.billing.tests.test_team_pool 1.48s, src.django_core_micha.billing.tests.test_team_pool_guard 2.39s, src.django_core_micha.billing.tests.test_team_seat_invitations 0.59s, tests.test_ai_guard 1.89s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-BILL-43-T3 | T | pass | 2026-12-23 15:49 | .claude/scratch/acceptance-DCM-BILL-43 @e0d3d34+f97c7dc6; scope backend, 11 tests, batched x4; shared batch wall 41.41s; reported test time 33.03s; files/classes: src.django_core_micha.assistant.tests.test_team_pool_payer 6.14s, src.django_core_micha.billing.tests.test_give_seat 2.59s, src.django_core_micha.billing.tests.test_project_owner_pays 13.63s, src.django_core_micha.billing.tests.test_team_api 2.22s, src.django_core_micha.billing.tests.test_team_membership 2.09s, src.django_core_micha.billing.tests.test_team_pool 1.48s, src.django_core_micha.billing.tests.test_team_pool_guard 2.39s, src.django_core_micha.billing.tests.test_team_seat_invitations 0.59s, tests.test_ai_guard 1.89s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-BILL-43-T4 | T | pass | 2026-12-23 15:49 | .claude/scratch/acceptance-DCM-BILL-43 @e0d3d34+f97c7dc6; scope backend, 121 tests, batched x4; shared batch wall 41.41s; reported test time 33.03s; files/classes: src.django_core_micha.assistant.tests.test_team_pool_payer 6.14s, src.django_core_micha.billing.tests.test_give_seat 2.59s, src.django_core_micha.billing.tests.test_project_owner_pays 13.63s, src.django_core_micha.billing.tests.test_team_api 2.22s, src.django_core_micha.billing.tests.test_team_membership 2.09s, src.django_core_micha.billing.tests.test_team_pool 1.48s, src.django_core_micha.billing.tests.test_team_pool_guard 2.39s, src.django_core_micha.billing.tests.test_team_seat_invitations 0.59s, tests.test_ai_guard 1.89s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
<!-- acceptance:end -->

<!-- closeout:begin -->
Close-out (generated by closeout_render.py from records; edit only outside these markers)

- Tier: 3
- Tests: gate backend: affected set GREEN listed 260 green 255 red 0 flaky-known 0 removed 5 (source: .claude/scratch/test-gate/django-core-micha/DCM-BILL-43/backend.json)
- Acceptance: 4 pass, 0 fail, 0 unclear (source: django-core-micha/work-orders/DCM-BILL-43.md, acceptance block)
- Review: native/sonnet · lenses: requirements, engineering, tests, sec_review · 39 raised · 33 accepted · worst accepted: defect (source: .claude/scratch/review-quality/ledger.jsonl, .claude/scratch/review-DCM-BILL-43-r1/collected.json, .claude/scratch/review-DCM-BILL-43-r2/collected.json)
- Findings not accepted: 466ea245 none-for-rejected incorrect; 4f785c69 none-for-rejected by_design; 43a78d08 none-for-rejected by_design; 0a15a293 none-for-rejected by_design; 71bd11f5 none-for-rejected incorrect; ad97e650 none-for-rejected by_design [Judgement: add per-finding reason text]
- Carried: opened 2747b721, cb4062f0, 73890b28, 5bf732a4, 4cdaefe5, 4426ae85, 495fe098, 68952fce, 8ccf6295; resolved a7badfd1 (source: django-core-micha/work-orders/carried.md)
- Runtime/model: native/sonnet
- Part B: accurate | errors: ...
- Lessons learned: JUDGEMENT: add lessons learned
<!-- closeout:end -->
- Built: with `DCM_BILLING_PROJECTS` (`owners`, `people`) the shared balance pays by project owner and the payer gives a seat in one step (`team_service.give_seat`, `people_of_payer`, `invite(app_sends_message=)`, `withdraw_by_address`, `GET team/people/`, `POST team/seats/`, check `dcm_billing.E007`); version 5.5.0, which also releases DCM-BILL-44. Without the setting nothing changes.
- Launch: implementation and two fix passes native/sonnet (`native_writer`); after the closing review three tests (mail limit per payer and person, session and CSRF of the new routes, dotted-path setting) and two doc sentences by the Orchestrator (claude/claude-sonnet-5-6), self-checked.
- Part B: errors: the map does not name `assistant/drivers/base.py` (`REFUSAL_CODES`), through which a protected call passes a refusal code on; found during implementation.
- Findings not accepted: file size (466ea245, 71bd11f5) is pre-existing growth the approved functions belong to; showing the account's full name (4f785c69), naming owned projects to a seat holder (43a78d08, ad97e650) and refusing an inactive or address-less account (0a15a293) are intended.
- Addition to the approved refusals: an inactive account or one without an e-mail address gets no seat (`cannot_take_seat`), so that every given seat has its mail.
- Design choice on the mail limit: at most one seat mail per payer and person in 24 hours, so the invitation mail already says that the seat can be given directly and how to give it back.
- Accepted and carried, for the operator: a payer can give a returned seat again at once; a payer who invites a guessed address and then gives the seat learns whether it is a verified address of the person (follows from "no second place"); a member without an account name whom the app no longer lists appears without a name.
- Lessons learned: a native writer reads only inside the repository and creates only files named as `--own-path`, so its brief has to be inline and new files listed; all reviews came from the author's model family because the other routes were closed.