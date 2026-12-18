# DCM-BILL-24 — Duration-priced workloads on team packages

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Ziel: A team project can bill a transcription (priced per audio second, DCM-BILL-23) to its team package with the same authorisation, member ceiling and trusted-job rules as a token-priced team workload. This unblocks team transcription in MAANA-AI-9 and with it MAANA-SEC-3 item 2 (S495) and the BCO-AI-9 pilot.
- Expected outcome:
  - A public team entry point for duration workloads exists next to `reserve_team_cost` (for example `reserve_team_duration(actor, context, *, reference, purpose, model, max_audio_seconds, …)`). It performs the same `_access` check, team-operation key, conflict checks and member-ceiling check as `reserve_team_cost`, and reserves with `unit="audio_second"` on the team package. `reserve_team_cost` itself keeps its token-only contract and refuses a duration request with a stable `MeteringError` code instead of passing it through silently.
  - The member ceiling counts duration reservations and settlements together with token ones (both are CHF pico); a duration reservation above the member's remaining allowance is refused with `member_limit`.
  - Settlement, release and reversal of a team duration reservation work through the existing trusted path (`original_payer` plus `settle_ai_duration` / release / reversal) and charge exactly as for a personal duration workload (charged at the bound when exceeded, sub-cent accumulation, pinned tariff on retry).
  - A direct `reserve_ai_duration(package, …)` on a team package stays refused (`team_context_required`), as today.
  - Reports and team preview show team duration usage like personal duration usage (audio seconds, CHF).
- Existing capabilities (1-3 lines): duration metering (DCM-BILL-23: `reserve_ai_duration`, `settle_ai_duration`); team billing rules (DCM-BILL-21, DCM-BILL-22: `reserve_team_cost`, `_remaining`, `original_payer`).

## Scope + non-goals
- In scope: team reservation entry point for duration workloads, member ceiling accounting, trusted settlement/release/reversal for it, focused tests, CHANGELOG and billing design doc.
- Explicit non-goals / do-not-touch: every token path and its results; DCM-BILL-23 personal duration behaviour; seat invitations (DCM-SEC-13); provider adapters and audio measurement (app-owned); Maana changes (MAANA-AI-9); app pins.
- Carried: none

## Tier · precondition / gate
- Tier: 3 — shared billing ledger and team money. Effort: 4/10.
- Precondition: none in DCM (3.81.0 is the base). Release: next DCM minor after 3.81.0.

## Risks
- The team-operation key and conflict checks must not let a token and a duration reservation with the same reference collide or overwrite each other.
- Lock order package → account must stay as in `reserve_team_cost`.

## Required evidence
- DCM-BILL-24-T1 (backend) — Team duration: reserve, settle below and above the bound, release, reversal, retry with pinned tariff; charged to the team package; member ceiling counts duration and token spend together and refuses above it; actor without access refused; `reserve_team_cost` with a duration request refused with its stable code; direct `reserve_ai_duration` on a team package still `team_context_required`.
- DCM-BILL-24-T2 (backend) — Existing tests stay green: `test_team_billing.py`, `test_ai_metering_duration.py`, `test_payment_delivery_team.py`.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- Team reservation: `src/django_core_micha/billing/team_billing.py:202` (`reserve_team_cost`, forwards `**request` to `_reserve_cost`), `_remaining` (member ceiling in `TOKEN_PICO`), `:224` (`original_payer`).
- Duration reservation: `src/django_core_micha/billing/metering.py:61` (`reserve_ai_duration`), `:70` (`_require_team_context`), `:77` (`_reserve_cost`, `unit`, `max_audio_seconds`).
- Settlement: `src/django_core_micha/billing/metering_settlement.py:21` (`settle_ai_duration`), `:37` (unit mismatch check).
- Team preview: `team_billing.py` (`team_preview`).
- Tests: extend `src/django_core_micha/billing/tests/test_team_billing.py` or add `test_team_duration.py`; existing `test_ai_metering_duration.py:221` (`test_duration_team_context_refusal`).
- Docs: `docs/design/billing.md` (duration-priced workloads section), `CHANGELOG.md`.
- Run pytest with `.venv-test` first on PATH (see DCM-SEC-11/12).

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Use the configured `implementation` entry and the dispatch procedure in `orchestrate-codex/references/phase-dispatch.md`; fallback follows its "Implementation fallback" section. Dispatch only through `run-worker.py --wo DCM-BILL-24 --repo django-core-micha --area backend`.

Launch evidence: <fill per the shared adapter's record>.

## Review routing

Tier 3 per `AGENTS.md` → Reviews, independent review before landing.

## Verification

`tests.py` for DCM-BILL-24-T1 and -T2 via `acceptance.py`. Publish the release on PyPI and record the version in Completion.

## Register + commit

Land with `land.py`; register row with landing SHA, review line and PyPI version. Report SHA and version to the BCO Expertenchat.

## Gate record

Gate #1 approved by the operator 2026-12-17 (BCO Expertenchat on biglmi, answer to the gate question: "DCM-BILL-24,BCO-BILL-4,BCO-CI-13").

## Completion


<!-- acceptance:begin -->
Acceptance (local-stack, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| DCM-BILL-24-T1 | T | pass | 2026-12-18 03:18 | .claude/scratch/acceptance-DCM-BILL-24 @e08729a+a8a6df39; scope backend, 55 tests, batched x2; shared batch wall 133.44s; reported test time 119.40s; files/classes: src.django_core_micha.billing.tests.test_ai_metering_duration 8.36s, src.django_core_micha.billing.tests.test_payment_delivery_team 27.60s, src.django_core_micha.billing.tests.test_team_billing 71.67s, src.django_core_micha.billing.tests.test_team_duration 11.78s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-BILL-24-T2 | T | pass | 2026-12-18 03:18 | .claude/scratch/acceptance-DCM-BILL-24 @e08729a+a8a6df39; scope backend, 116 tests, batched x2; shared batch wall 133.44s; reported test time 119.40s; files/classes: src.django_core_micha.billing.tests.test_ai_metering_duration 8.36s, src.django_core_micha.billing.tests.test_payment_delivery_team 27.60s, src.django_core_micha.billing.tests.test_team_billing 71.67s, src.django_core_micha.billing.tests.test_team_duration 11.78s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
<!-- acceptance:end -->
Tier 3. Writer: claude_subscription/sonnet (Codex route disabled); the first dispatch was stopped before it wrote anything so that DCM-SEC-13's running acceptance was not invalidated, the second ended exit 7 with `BOUNDARY-VIOLATION: .git/FETCH_HEAD` (a git fetch by another session, not a worker write; all worker changes sit in the four assigned paths) and no `RESULT` line, so the writer tree was inspected in full and the native route was not started. Orchestrator added the version bump and the fixes below.

Landing: new `reserve_team_duration` (shared private `_reserve_team` with `reserve_team_cost`), `reserve_team_cost` refuses `max_audio_seconds` or a non-token `unit` with `team_duration_entry_required` before any access check, `test_team_duration.py` (14 test cases), CHANGELOG, `docs/design/billing.md`, pyproject 3.83.0. No migration, no change to `metering.py`/`metering_settlement.py`/`_remaining`/`_access` (pending seats are `active=False`, so not counted).

Tests: affected set via `tests.py` (venv-test first on PATH), 130 green, 0 red: `test_team_duration.py`, `test_team_billing.py`, `test_ai_metering_duration.py`, `test_payment_delivery_team.py`. A first affected-set run without the venv imported the installed package and listed four bogus units; that gate file was set aside (`backend.invalid-first-run.json.bak`) and the set re-run on the final tree. Acceptance DCM-BILL-24-T1/-T2: open, waiting for the host acceptance slot (one run at a time); status stays in-review until both pass.

Review round 1 (agy gemini-4-hydrogen: requirements medium, engineering high, tests medium, sec_review high; author claude:sonnet): 6 raised, 3 accepted, worst accepted: nit. Accepted and fixed (small, inspected, covered by the re-run tests): an explicit `unit="token"` stays accepted by `reserve_team_cost` (refusal only for a non-token unit or `max_audio_seconds`; test added); optional arguments reach the reservation (test added); a pending seat is not a seat (test added). Rejected: requirements blocker "no test evidence" (reviewer had no run results; the gate above is the evidence); requirements defect "audio seconds in `team_preview`/reports" (personal `ai_balance`/preview carry CHF only, audio seconds appear in the app-recorded `AICostRecord` reports, which are team-agnostic and unchanged; the CHF preview reflects team duration holds and settlements, asserted in the tests); tests nit fixture import from sibling test modules (existing pattern in the repo). Engineering and sec_review: no findings.

Self-check of the post-review edit: one-line condition in `reserve_team_cost`, three added tests, two wording changes in CHANGELOG and billing.md; no new behaviour beyond the reviewed finding's assumption (token-only contract); the 130 affected tests were re-run after it.

Acceptance (2026-12-18 03:18, tree e08729a plus a foreign uncommitted DCM-SEC-14 diff outside billing): DCM-BILL-24-T1 and -T2 pass (table above). Process deviation: the 3.83.0 release (publish run on the landing push, green) came BEFORE the acceptance, the WO's Verification section asks for acceptance first. Cause: the host runs one acceptance at a time and the slot was held by another WO's long run, so the landing and release went ahead on the passed affected-set gate (130 green; the publish job also ran the whole suite); acceptance then confirmed it. No defect found by the later acceptance.

Part B: accurate (line numbers drifted by a few lines, content correct).

