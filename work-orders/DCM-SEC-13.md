# DCM-SEC-13 — Team seats become invitations the holder accepts, uniform answer (S487)

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Goal: a package owner can no longer attach another account to a team package without that account's consent. The seat endpoint no longer reveals whether an address is registered.
- Expected outcome:
  - A seat request creates a pending `TeamSeat`. It neither consumes nor charges anything until the holder accepts.
  - The holder lists their pending seat invitations, and accepts or declines them through new endpoints. Only the holder can do this.
  - The owner's request returns the same status and body for a registered address, an unregistered address and an address the owner shares no team with.
  - A notification mail goes to registered holders only. No mail goes to unknown addresses, and the answer stays the same.
  - Existing seats are migrated as active.
  - Billing resolution (`_target`) uses active seats only.
- Existing capabilities:
  - `TeamSeat` and `team_seats` in `billing/views.py`;
  - dcm mail sending;
  - the billing system checks.

## Background
- Finding S487 in `webapp-management/SECURITY_FINDINGS.md`. It is live in maana production through dcm 3.66.1.
- Operator decision 2026-12-17: "Einladung annehmen".
- maana adopts this in MAANA-SEC-4.

## Scope
1. Model: a seat state (pending, active), an additive field defaulting existing rows to active, and a migration.
2. Owner endpoint: create a pending seat; give the uniform answer.
3. Holder endpoints: list pending invitations, accept, decline.
4. `_target` and every charge path count active seats only.
5. Tests:
   - the uniform answer for the three address cases;
   - pending is not billable;
   - only the holder can accept or decline;
   - the migration keeps existing seats active.
6. A minor release with a changelog entry.

## Non-goals / do-not-touch
- Team membership rules.
- Package purchase.
- The maana UI (MAANA-SEC-4).
- DCM-SEC-11 and DCM-SEC-12.

## Tier · precondition / gate
- Tier 3: billing and account enumeration.
- The schema change is additive with a default, so it is not a Schema surface.
- Effort: 4/10.
- No precondition.
- Gate #1 approved (Gate record).

## Risks
- **An app relies on immediate seats:** maana is the only consumer with team seats. Its adoption is MAANA-SEC-4. Check bigler-consult and other consumers for `team_seats` before release.
- **The mail reveals registration indirectly:** the answer to the owner never depends on it.

## Required evidence
- Tests as in Scope item 5.
- Affected set: `billing`.

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map
- `src/django_core_micha/billing/views.py:141-145` (`_target`), `:149-172` (`team_seats`; unknown user 400 `:164`, direct `TeamSeat` create `:169`).
- `src/django_core_micha/billing/models.py` (`TeamSeat`), `billing/migrations/`, `billing/urls.py`.
- Mail helpers in `src/django_core_micha/` (search `send_mail`/`EmailMessage` in billing and invitations).
- Tests under `tests/` for billing (search `team_seat`).
- Changelog and version: `CHANGELOG.md`, `pyproject.toml`.
- Environment: tests through the Orchestrator's run. Do not open any `.env`.

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Use the configured `implementation` entry and the dispatch procedure in `orchestrate-codex/references/phase-dispatch.md`, through `run-worker.py --wo DCM-SEC-13 --repo django-core-micha`.

Launch evidence: unverified until dispatch.

## Review routing

Tier 3: `reviewer` (requirements, engineering, tests lenses) and `sec_reviewer`, on the corrected diff, once.

## Verification

Scoped tests through `tests.py --wo DCM-SEC-13 --select`, then `acceptance.py`. Before release, grep every consumer for `team_seats` and record the result.

## Register + commit

Register through `wo.py` only. Commit on `main`. After the release, MAANA-SEC-4 bumps the pin.

## Gate record

- Operator decisions 2026-12-17 in the Security chat:
  - S487: "Einladung annehmen (Recommended)";
  - creating the WOs: "Ja, anlegen".
- Gate #1 approved by the operator 2026-12-17 (Security chat: "Du kannst dann aber gerne auch Welle 2 starten", the operator's own handover request; covers the scope and the rules named above).

## Completion

Tier 3 · release 3.82.0 (PyPI, published by the Publish workflow on the push). Writer: claude/sonnet L3 (subscription; Codex disabled). The first writer run aborted with a false BOUNDARY-VIOLATION (parallel commits of another session in the same repo while the worker ran) and its three new files were removed; the native last resort wrote nothing (its hook denied the repo); the third run (after the operator restored the subscription handoff and the writer proof was renewed) produced the files. Fixers: two bounded fix dispatches (claude/sonnet L2), one per review round.

Delivered: `TeamSeat.state` (pending/active, default active, migration `0025_team_seat_invitations` with a one-pending-per-package unique constraint and a CHECK that a pending row is `active=False`, so every consumer `active=True` reader, maana included, never sees an invitation); owner `POST team/seats/` answers 202 `{"status":"invited"}` for registered, unknown and already-seated addresses (400 only for a malformed body); owner `DELETE` answers `{"status":"removed"}` and cancels a pending invitation or deactivates a seat; owner `GET` lists active seats only; holder endpoints `GET team/invitations/`, `POST team/invitations/<id>/accept/` (409 `team_ended`, `seat_limit`, `seat_exists`), `.../decline/` (404 for another user's or a non-pending invitation); the seat limit is checked at accept, not at invite; `access_state` and `operator.accounts` read active state only. Mail: registered holders only, fixed bilingual text, sent detached after commit, at most once per package and address per 24 h (cache cooldown, fail closed), delivery failure logged and never changes the answer.

Review: round 1 (requirements, engineering, tests, sec_review on agy/gemini-4-hydrogen) raised 21 findings; round 2 (closing) raised 15 (security lens: none). Accepted and fixed: mail failure never logged (`fail_silently`), mail-latency enumeration side channel (detached send), mail-bombing via DELETE+POST (cooldown), API contract doc, listing of not-yet-started packages, cooldown ordering, DB connection close in the thread, and the test gaps (pending not billable incl. `removed_at` and the metering seat check, operator list, cooldown per package, `Cache-Control`, future package accept, re-invite after deactivation, malformed bodies, real detached thread, constraints, migration default). Carried (accepted, not fixed, no blocker): crash-survivable invitation delivery (an outbox/retry would be a new mechanism; the invitation stays visible in `GET team/invitations/`), small DB-timing difference between an unknown and a registered target on the owner POST (mail path is detached; row write remains), the migration default is proven by state metadata and a model test, not by a forward/backward run against existing rows, `_plan_names` import cycle between `views` and `seat_invitations`, the redundant `team_ended` check shape. No blocker open.

Consumer check (before release): `team_seats`/`TeamSeat` references found only in maana (reads `TeamSeat` with `active=True`; its own `api/billing/` route shadows dcm's generic `team/seats/`, so the changed owner answer reaches maana only through MAANA-SEC-4) and in a bigler-consult model-list test; ui-core-micha only builds the `team/seats/` URL in `src/billing/wire.js` (a UI that reads `user_id`, `removed` or expects 201 needs adaptation when it adopts 3.82.0). No other app references seats.

Tests: whole backend scope `--full schema` 3999 green, 0 red (2 skipped), run in the repo `.venv-test` with the test Postgres container up. The gate file was reset once: an earlier affected-set run without the venv first in PATH imported the installed package and listed four bogus units (kept aside as `backend.invalid-first-run.json.bak` in the scratch gate folder); the final whole-scope run is the evidence. Acceptance: DCM-SEC-13-T1 (T, backend) is pending; it runs after this landing, once the shared host slot is free (one acceptance run at a time); status stays in-review until it passes. Pre-existing red: none. Foreign paths left open: `.tmp_codex_logs/` (untracked, DCM-AUTH-2/3 review scratch, not from this WO; propose ignore or delete by the operator).

Part B: accurate (line numbers drifted; the mail helper search hint pointed at the generic mail helpers, a plain `send_mail` is used).
