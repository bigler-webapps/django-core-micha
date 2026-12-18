# DCM-CHAT-45 — Consumers request Access contract v2 and upgrade a stored v1 policy in place

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Goal: a DCM consumer receives the Claude-Abo operator grants that BCO-AI-2 (bigler-consult 1e18c4e) delivers. BCO serves Access contract v2 only to a consumer whose policy GET carries `X-DCM-Access-Contract-Versions` listing `2`; everyone else keeps v1 plus `operator_route` (BCO-UI-26). DCM already validates and selects v2 (`access.py`, `group_selection.py:126`) but never asks for it.
- Blocker found by the Expertenchat on 2026-12-18: BCO serves the **same revision** with v1 content (plus `operator_route`) or v2 content (grants, no `operator_route`), depending on the header. A consumer that already holds a v1 state with a route and then advertises v2 receives that equal revision with different content. `apply_policy` (`policy.py` around 283-298) then refuses it: `invalid_operator_contract` (stored route, received none) or `conflicting_revision` (equal revision, different content). Simply adding the header would therefore stop every enrolled consumer with a stored operator route from refreshing.
- Expected outcome:
  - `EnrollmentTransport` sends `X-DCM-Access-Contract-Versions: 1,2` on the authenticated policy GET, next to the existing `X-DCM-Operator-Route-Versions: 1,2`.
  - **In-place upgrade:** a received state with the same revision whose access is contract v2 replaces a stored state whose access is contract v1 exactly once, when every other policy field is identical and the stored `operator_route` is either absent, route-off, or matches the v2 operator chat grant (same source and model). The upgrade stores the v2 access, clears `operator_route` and the acknowledgement binding, and acknowledges the revision again with the v2 contract.
  - **No downgrade:** once v2 is stored, a v1 state at the same revision is refused (`conflicting_revision`) and changes nothing; a lower revision is ignored as today. Any other equal-revision difference still raises `conflicting_revision`.
  - A v2 state without a stored predecessor, or with a higher revision, applies as today.
  - The acknowledgement for a v2 state carries the arguments BCO develop expects. The Orchestrator checks BCO's acknowledgement endpoint read-only; if BCO would refuse it, stop and report to the BCO Expertenchat. Do not edit bigler-consult.
  - CHANGELOG: one entry stating that consumers now request Access v2 and that a stored BCO-UI-26 route is upgraded in place.
- Existing capabilities: `ai_policy/access.py` (v1/v2 validation), `ai_policy/group_selection.py` (v2 operator grant selection, subscription evidence), `ai_policy/policy.py` (`apply_policy`, receive and acknowledge), `ai_policy/transport.py`.

## Scope + non-goals
- In scope: `ai_policy/transport.py`, `ai_policy/policy.py` (receive, apply, acknowledge), tests, CHANGELOG, version bump.
- Non-goals: bigler-consult; maana (its pin bump is a later WO); the v2 selection and evidence logic itself; activation of any Claude-Abo route; the operator-route contract (DCM-CHAT-27).
- Carried: BCO-AI-2 carried row "one revision number serves different v1/v2 content per consumer kind (DCM conflicting_revision on an in-place upgrade unverified)".

## Tier · precondition / gate
- Tier: 3 — policy apply and acknowledgement path shared by every consumer. Effort: 4/10.
- Precondition: DCM main at 3.84.0 or later, tree clean apart from the foreign `.tmp_codex_logs/`.
- Release: next minor after the current PyPI version. **Do not push to main before the BCO Expertenchat confirms**: a push publishes to PyPI.

## Risks
- A too-wide upgrade rule would let an equal revision change content silently. The rule is narrow: v1 → v2 only, everything else identical, route consistent with the chat grant.
- Losing the acknowledgement on upgrade leaves BCO waiting; the upgrade must re-acknowledge.

## Required evidence
- DCM-CHAT-45-T1 (backend) — header sent; in-place upgrade v1+route → v2 at equal revision applies once and re-acknowledges; v1 after v2 at equal revision refused; route inconsistent with the chat grant refused; unchanged v1 consumer behaviour (route-only refresh, equal content no-op); existing ai_policy tests stay green.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map
- `src/django_core_micha/ai_policy/transport.py:56-61` — request headers.
- `src/django_core_micha/ai_policy/policy.py` — `apply_policy` (about 265-312: the `invalid_access_contract`, `invalid_operator_contract` and equal-revision `conflicting_revision` checks), the receive function after it (about 330-380: acknowledgement binding and `send_ack`, `operator_contract_version`), state reads around 400-456.
- `src/django_core_micha/ai_policy/access.py:18-31` — contract versions and the `claude_subscription` group shape.
- Tests: `tests/test_ai_policy.py`, `tests/test_ai_policy_transport.py`; add a behaviour-named module for the upgrade.
- BCO reference, read only: `bigler-consult/backend/ai_providers/operator_delivery.py` (`supports_access_contract`, `delivery_access`), the acknowledgement view in `bigler-consult/backend/ai_providers/views.py`, `bigler-consult/docs/api-contract.md` (Access v2 section).

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive
Use the configured `implementation` entry and the dispatch procedure in `orchestrate-codex/references/phase-dispatch.md`; fallback follows its "Implementation fallback" section. Dispatch only through `run-worker.py --wo DCM-CHAT-45 --repo django-core-micha`.

## Review routing
Tier 3 per `AGENTS.md` → Reviews.

## Verification
T1 via `acceptance.py`, only with the Security Expert's acceptance slot.

## Register + commit
Commit locally with `land.py` up to the push. Report to the BCO Expertenchat with the commits, version and acceptance result and wait for its confirmation before pushing main. After the push: PyPI version check, register done, report.

## Gate record

2026-12-18 — Operator request in the BCO Expertenchat on biglmi: selected "DCM: Access-v2-Header" ("Machst du alle vier als einen Release?"). Gate #1 approved for this scope; the in-place upgrade rule is the Expertenchat's design decision after reading `apply_policy`. The push to main needs the Expertenchat's confirmation.
## Completion

- Implemented (3.85.0): `EnrollmentTransport` sends `X-DCM-Access-Contract-Versions: 1,2`; new `ai_policy/access_upgrade.py` decides the in-place upgrade; `apply_policy` lets a stored Access v1 state (with or without `operator_route`) be replaced by a received v2 state at an equal revision exactly once under the narrow rule, and lets a v2 state at a higher revision apply over a stored v1 route. No downgrade: a v1 state at the same revision after v2 is `conflicting_revision`. Re-acknowledgement is the existing no-route path (`transport.applied(revision[, masking_revision])`, no `operator_contract_version`).
- BCO acknowledgement (read-only check of bigler-consult `EnrollmentAppliedView`): it validates `operator_contract_version` only when sent and does not look at the access contract, so the plain acknowledgement of a v2 state is accepted. Side effect for BCO to know: a re-acknowledgement of an equal revision without a version keeps the previously stored `operator_contract_version`, so BCO's `operator_contract_acknowledged` stays true for that revision after the upgrade.
- Finding of the Orchestrator while testing: BCO derives the top-level `allowed`, `families` and `verified_execution` from the groups, so a v2 policy lacks the route pair at the top level as well, not only in the groups. The narrow rule therefore ignores the stored route pair in both places (Part A said "every other policy field identical"). Reported as Part B/Part A inaccuracy.
- Writers: claude_subscription Sonnet (L3 implementation, L2 fix, L3 fix); the first dispatch ended `BOUNDARY-VIOLATION` only because the Orchestrator edited CHANGELOG.md and pyproject.toml during the run (and git touched `.git/FETCH_HEAD`); the worker's own files were inside its paths and were kept. Codex disabled (spend cap).
- Tests: affected set 221 green (`tests.py --scope backend --wo DCM-CHAT-45`, `PYTHONPATH=<repo>/src` because site-packages carries an older installed dcm 3.83.0 that `pytest -o pythonpath=.` would otherwise import: the first run went red against it). Test DB: `docker compose -f compose.test-db.yml up -d`.
- Review: round 1 (requirements, engineering, tests, sec_review on agy/gemini-4-hydrogen medium/high): 1 blocker (a stored v1 route meeting v2 at a HIGHER revision still raised `invalid_operator_contract`), defects (route-source masking dropped wholesale, group proofs/legacy not stripped, one-sided stripping hid a permission expansion, test gaps), nits; all accepted ones fixed in one dispatch, the `claude_subscription` grant finding rejected as by design (v2 grants are the content BCO delivers and `validate_access` checks them). Round 2 (closing): no blocker; 4 accepted items carried (see `work-orders/carried.md`), the `claude_subscription` finding raised again and rejected as by design.
- Part B: errors: top-level fields differ between the v1 and v2 delivery of one revision (found by the Orchestrator while running tests); Part A's higher-revision case needed the invalid_operator_contract guard relaxed (found by the engineering lens).
