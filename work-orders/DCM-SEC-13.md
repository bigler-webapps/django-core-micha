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
