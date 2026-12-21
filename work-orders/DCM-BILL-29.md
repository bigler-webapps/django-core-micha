# DCM-BILL-29 — Team billing: one payer, e-mail invitations, team pool in team projects

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Ziel: one team member pays a `team_monthly` subscription, invites members by e-mail and binds projects to the team. AI use inside those projects is charged to the team pool.
- Expected outcome:
  - **Team creation.** A `team_monthly` purchase (purchase state from DCM-BILL-28) makes its buyer the team's payer. All billing for the team runs through the payer.
  - **One team per person** (operator decision 2026-12-21). A person belongs to at most one team, either as its payer or as a member, never both and never several.
    - A `team_monthly` checkout by a person who is already in a team is refused `409 already_in_team` before any Stripe session is created.
    - Inviting is unchanged and gives the same answer for every address, including one already in a team, so the payer learns nothing about other teams.
    - Accepting while in a team is refused `409 already_in_team`; the invitation stays pending until it is declined or withdrawn, and can be accepted after the person has left their team.
  - **Pool.** The team pool receives the purchase's tokens once per paid period; like personal subscription tokens they expire at the end of that period (DCM-BILL-28). On `ended` or `refunded` the pool's remaining tokens are removed, the team stops paying and dissolves: its memberships, pending invitations and project bindings end, so its payer and members are free to join or start another team.
  - **Invitations.**
    - The payer invites by typing an e-mail address. There is no lookup or autocomplete of existing users.
    - The person with an account under that verified e-mail accepts or declines it in the app. The payer can withdraw a pending invitation and remove a member, without a confirmation step. A member can leave the team; from then on they pay with their own tokens (operator decision 2026-12-21).
    - Members plus pending invitations never exceed the catalogue's `max_members`. The payer counts as a member.
  - **Project binding.** The payer binds a project to the team, or unbinds it, in one step. There is no request/confirm round and no binding revision.
  - **Which tokens pay.**
    - A member working in a bound project pays from the team pool: `ai_guard.reserve(..., team=...)`.
    - When the pool cannot cover the call, it is paid from the member's own tokens (operator decision 2026-12-21). The reservation tells the app that it fell back, so the app can show a notice. With neither enough pool nor own tokens the call is denied `insufficient_tokens`. One call is paid from one source, never split.
    - In any other project the member pays with their own tokens.
    - A non-member in a bound project pays with their own tokens.
  - **Limits.** The only per-person limit is the member's group cap from DCM-BILL-27. Per-member ceilings are gone.
  - **Features.** While the purchase is active, the payer and every accepted member hold the features of the `team_monthly` catalogue entry (DCM-BILL-28). A member who leaves or is removed loses them.
  - **Free groups.** `privileged` and `operator` members never draw from the pool (they pay no tokens anywhere).
  - **App API** under the core's billing URLs, the contract the ucm team components (UCM-BILL-15) consume:
    - `GET team/` returns, for the payer, the team with pool balance, members, pending invitations, `max_members` and bound project references; for a member, the team name, the payer's name, the pool balance and the bound project references; for anyone, the invitations addressed to their verified e-mail, each with `can_accept` (false while the person is in a team);
    - payer only: `POST team/invitations/` with `{email}`, `DELETE team/invitations/<id>/`, `DELETE team/members/<user_id>/`, `PUT team/bindings/<project_ref>/` and `DELETE team/bindings/<project_ref>/`;
    - invited person only: `POST team/invitations/<id>/accept/` and `/decline/`; a withdrawn invitation answers 410;
    - member only: `POST team/leave/`;
    - `GET team/sources/?projects=<ref>,...` returns per reference the paying source for the signed-in user (`team_pool`, `own_tokens` or `own_account`) with its balance, so the app's project list and project screen show the same source.
    - `team/seats/` goes.
- Existing capabilities: `billing/models.py` (`TeamSeat`, `TeamBinding`), `billing/seat_invitations.py` (invite, withdraw, accept, decline), `billing/team_billing.py` (`reserve_team_cost`, `original_payer`), `billing/team_contracts.py` (`may_manage`).

## Scope + non-goals
- In scope: the core's team model and services for `team_monthly`: payer, membership, invitation by e-mail, project binding without revision and ceilings, pool grants and removal from purchase state, the answer to "which team pays for this user in this project", and the `team=` route of `ai_guard`.
- Decided:
  - the project identity is an opaque app-supplied reference;
  - the app decides what a project is;
  - the core stores only which project references are bound to which team.
- Explicit non-goals / do-not-touch:
  - team packages and the old binding request/confirm and revision flow, which stay here; DCM-BILL-30 removes them;
  - the app's own project UI and maana's candidate lookup endpoint (maana adoption WO);
  - every UI (UCM WO with prototype);
  - new mail infrastructure (an existing invitation notification is kept as it is).
- Carried: none

## Tier · precondition / gate
- Tier: 3 (money/billing; who may spend a team's pool is an authorization decision).
- Rollback stance: forward-only (recover with compatible code); decided by the operator 2026-12-21.
- Effort: 6/10.
- Precondition: DCM-BILL-28 has landed on `main`.
- Sensitive surface approved with Gate #1: only the payer manages invitations, members and bindings; only accepted members draw from the pool.

## Risks
- **Pool drained by outsiders.** A non-member draws from the pool through a bound project. The membership check in the "which team pays" answer is the guard.
- **Lost invitation.** An e-mail without a matching verified account leaves the invitation pending; it does not fail.

## Required evidence
- Pool: a `team_monthly` purchase creates the team with its payer; each period grants the pool once; `refunded` and `ended` remove the remainder and dissolve the team, after which a former member can accept another invitation.
- Invitations:
  - invite by e-mail;
  - accept and decline only by the account with that verified e-mail;
  - withdraw and remove only by the payer (others 403);
  - a member leaves, and the next call in a bound project is charged to their own tokens;
  - `max_members` is enforced, counting pending invitations.
- One team per person:
  - a member and a payer each get `409 already_in_team` on accepting another invitation, and the invitation stays pending with `can_accept: false`; after leaving, the same invitation is accepted;
  - a member's or payer's `team_monthly` checkout is refused `409 already_in_team` and creates no Stripe session;
  - the invite answer is identical for an address in no team and one already in a team.
- Paying source:
  - member in a bound project: pool;
  - member in a bound project with an exhausted pool: own tokens, the reservation marks the fallback; with no own tokens either: `insufficient_tokens`;
  - member elsewhere: own tokens;
  - non-member in a bound project: own tokens;
  - `privileged` member: no tokens and no pool use.
- Binding and unbinding take one call by the payer; anyone else gets 403.
- App API: `team/` answers per role as above; each payer-only, invited-only and member-only route refuses the other roles (403); `team/sources/` names the same source `ai_guard` charges for each case under Paying source.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- Team models: `src/django_core_micha/billing/models.py:21` (`TeamPackage`), `:27` (`TeamSeat`), `:40` (`TeamBinding`)
- Binding and pool: `src/django_core_micha/billing/team_billing.py:61` (`confirm_binding`, ceilings), `:87`, `:202` (`reserve_team_cost`), `:218`, `:240` (`original_payer`)
- Invitations: `src/django_core_micha/billing/seat_invitations.py:86`, `:99`, `:135`, `:162`; routes `src/django_core_micha/billing/urls.py:5`
- Management rights: `src/django_core_micha/billing/team_contracts.py:12`, `:62`; team claims `src/django_core_micha/billing/team_terms.py:56`
- Purchase state and guard from DCM-BILL-28 and DCM-BILL-27 (`ai_policy.ai_guard`, `team=`)
- Consumer reference for the app side: maana `backend/maana_billing/team_context.py`, `team_metering.py`, `team_binding.py` (read only, not edited here)
- Environment: PostgreSQL in CI; the core's test settings.

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Use the configured `implementation` entry and the dispatch procedure in `orchestrate-codex/references/phase-dispatch.md`; fallback follows its "Implementation fallback" section. Dispatch only through `run-worker.py --wo DCM-BILL-29 --repo django-core-micha`. Check the precondition (DCM-BILL-28 on `main`) first.

Launch evidence: <fill per the shared adapter>.

## Review routing

Tier 3: general lenses and `sec_review`, concurrently. No frontend.

## Verification

`tests.py --wo DCM-BILL-29 --select` once after the last fix; acceptance through `acceptance.py`.

## Register + commit

Register through `wo.py`. No version bump, unless this is the last WO of the joint major on dcm `main`: then bump the major to the version the operator approved, as recorded under `## Gate record`.

## Gate record

Gate #1 approved by the operator 2026-12-21 (BCO Expertenchat, answer "Gate #1 freigeben" for the whole billing package; removals, schema drops, the masking id check and the write gate as named in the Envelope)

## Completion
