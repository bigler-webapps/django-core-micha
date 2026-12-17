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

