# DCM-SEC-12 — Billing hardening: fixed declaration receipt, reversal keeps expiry, throttled attempt pull (S497, S499, S500)

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Ziel: Close three small billing findings from the 2026-12-17 security scan in the shared core: the public declaration form can no longer relay foreign text (S497, P4, active in maana production), a reversed debit cannot turn expiring tokens into permanent ones (S499, hardening), and reading a checkout attempt cannot trigger unlimited central pulls (S500, hardening, latent).
- Expected outcome:
  - S497: The acknowledgement mail of a declaration contains only fixed text, the declaration kind, the reference and the receipt time. It no longer repeats name, contract hint, reason or message. The mail is still sent to the given address; intake, throttles and stored data are unchanged.
  - S499: `reverse_debit` gives back tokens with the expiry they had when they were spent. Tokens whose expiry has passed in the meantime are not restored as spendable. A debit with no expiring source behaves as today.
  - S500: `GET` on a checkout attempt runs `pull_and_apply` at most once per attempt within a short window (about 10 seconds) and not at all for an attempt that is already terminal; otherwise it answers from the stored state.
- Existing capabilities (1-3 lines): declaration intake and acknowledgement (`billing/declarations.py`), token ledger (`billing/services.py`), checkout attempts and central sync (`billing/views.py`, `billing/central_sync.py`).

## Scope + non-goals
- In scope: `send_acknowledgement`, `reverse_debit` (and whatever `debit_tokens` must record for it), `checkout_attempt`, focused tests.
- Explicit non-goals / do-not-touch: declaration intake form, throttles and confirmation flow; `reverse_ai_settlement`; `expire_tokens`; central sync semantics; any app repo.
- Carried: none
- Non-goal (carried, in scope but left): c70daae5, 38b7e750 (DCM-BILL-25, `record_ai_call` replay), 43ff4085 (DCM-BILL-19, Stripe webhook for published catalogues) — different code paths in the same files.

## Tier · precondition / gate
- Tier: 3 — token ledger in the shared billing core. Effort: 4/10.
- Precondition: none. Can run before or after DCM-SEC-11 (one Orchestrator in this repo at a time). Release: next DCM minor; maana production gets S497 only with its next DCM pin.

## Risks
- Recording spent sources in `debit_tokens` touches every debit; it must keep idempotency and lock order.
- The receipt must still prove receipt to a genuine sender (reference and time stay).

## Required evidence
- DCM-SEC-12-T1 (backend) — The acknowledgement mail body contains reference, kind and receipt time and none of the submitted name, contract hint, reason or message.
- DCM-SEC-12-T2 (backend) — A debit from an expiring grant, reversed before expiry, restores tokens with that expiry; reversed after expiry, it restores nothing spendable; a debit from non-expiring tokens reverses as today.
- DCM-SEC-12-T3 (backend) — Two `GET`s on a pending attempt within the window cause one central pull; a terminal attempt causes none.
- DCM-SEC-12-T4 (backend) — Existing tests stay green: `test_declarations_intake.py`, `test_checkout_attempts.py`, `test_central_checkout_attempts.py` and the ledger tests that call `reverse_debit`.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- Receipt mail: `src/django_core_micha/billing/declarations.py:143` (`send_acknowledgement`, text at `:151-157`).
- Reversal: `src/django_core_micha/billing/services.py:116` (`reverse_debit`); debits at `:81` (`debit_tokens`), which today record no spent sources.
- Ledger model: `src/django_core_micha/billing/models.py:59` (`TokenEntry`, `expires_at`, `remaining`); a migration is allowed if a source record is needed.
- Attempt read: `src/django_core_micha/billing/views.py:337` (`checkout_attempt`), pull at `:343-346`; Django cache is available.
- Tests: new `src/django_core_micha/billing/tests/test_sec12_hardening.py`; existing tests listed in T4.

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Use the configured `implementation` entry and the dispatch procedure in `orchestrate-codex/references/phase-dispatch.md`; fallback follows its "Implementation fallback" section. Dispatch only through `run-worker.py --wo DCM-SEC-12 --repo django-core-micha --area backend`.

Launch evidence: <fill per the shared adapter's record>.

## Review routing

Tier 3 per `AGENTS.md` → Reviews, independent review before landing.

## Verification

`tests.py` for DCM-SEC-12-T1..T4 via `acceptance.py`. Publish the release on PyPI and record the version in Completion.

## Register + commit

Land with `land.py`; register row with landing SHA, review line and PyPI version. Report SHA and version to the BCO Expertenchat.

## Gate record

Gate #1 approved by the operator 2026-12-17 (BCO Expertenchat on biglmi: "Ja, alle drei" for DCM-SEC-11, DCM-SEC-12 and MAANA-SEC-3, after BCO-SEC-4 was dropped).

## Completion

Tier 3 · release 3.81.0 (PyPI). Writer: claude/sonnet L3 (subscription; Codex disabled), no fallback step. Boundary: one EXTRA-PATH, the migration `0024_token_debit_sources.py` (kept, inside the area).

Built: S497 receipt body = fixed text, kind and type via fixed mapping (unknown kind: generic text), reference, receipt time; name, e-mail, contract hint, reason, message and requested end date removed. S499 new `TokenDebitSource` (debit, source, amount; additive migration 0024) recorded by `debit_tokens`; `reverse_debit` restores each portion with its source expiry, an already expired portion as `adjustment` with `remaining=0`; one source keeps `reversal:<ref>`, several use `reversal-part:<ref>:<source pk>`; a debit without recorded sources reverses as before. S500 `checkout_attempt` never pulls for `paid`/`failed`/`expired`, otherwise `cache.add` per app and reference with 10 s, cache failure means no pull.

Tests: whole backend scope `--full shared-core` 3967 green, 0 red (2 skipped); after the review fixes the hardening file alone 10 green, gate 3972 listed 3972 green. Note: the first run of every gate must use the repo venv `.venv-test` first in PATH, otherwise pytest imports an older installed `django_core_micha` (first attempt this session was invalid for that reason and is not evidence).

Review: one round, lenses requirements, engineering, tests, sec_review on agy/gemini-4-hydrogen (medium: requirements, tests; high: engineering, sec_review); 7 raised, 5 accepted (worst accepted: defect), 4 fixed in the test file by the Orchestrator, 1 carried, 2 rejected (requirements: test evidence is the Orchestrator's gate, not a code defect; tests: `RequestFactory` call is intended, it exercises the view directly). sec_review: no findings.
Carried (1, nit): when one debit spans several sources `reverse_debit` returns only the first reversal row (`.amount` is that portion, not the total); documented in the changelog, no in-repo caller reads it. A consumer needing the total sums `reversal-part:<ref>:*`.
Self-check of the post-review edit: only `test_sec12_hardening.py` changed after the review (added `test_pull_window_is_per_attempt_and_ten_seconds`, `test_acknowledgement_kind_and_type_come_from_a_fixed_mapping`, `test_reverse_debit_across_an_expired_and_a_valid_source_restores_only_the_valid_part`; cache failure now patches `cache.add`; unused import removed); product code unchanged; ran the file (10 green) and the acceptance rows.

Known limit: debits created before 0024 have no recorded sources and still reverse as one permanent adjustment (cannot be reconstructed). `record_ai_call` and AI settlement debits are separate paths and out of scope (carried c70daae5, 38b7e750, 43ff4085 stay open).
pre-existing red: none. Part B: accurate.

Landed: code c0eb24be3ff21415445f833dadf58b7eb0a02a62 (3.81.0), register 19f3349. Release: PyPI django-core-micha 3.81.0 published by the Publish workflow run 50146437504 (job log: wheel and sdist uploaded, run green). maana production receives S497 with its next DCM pin to 3.81.0; apps need the additive migration `0024_token_debit_sources`. Foreign and left open: `.tmp_codex_logs/` (untracked, not from this WO; likely DCM-AUTH-2/3 review scratch, propose ignore or delete by the operator).

<!-- acceptance:begin -->
Acceptance (local-stack, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| DCM-SEC-12-T1 | T | pass | 2026-12-17 21:06 | .claude/scratch/acceptance-DCM-SEC-12 @9e4a8c7+6a5d7c30; scope backend, 10 tests, batched x2; shared batch wall 102.88s; reported test time 88.97s; files/classes: src.django_core_micha.billing.tests.test_central_checkout_attempts 16.40s, src.django_core_micha.billing.tests.test_checkout_attempts 32.26s, src.django_core_micha.billing.tests.test_declarations_intake 2.97s, src.django_core_micha.billing.tests.test_sec12_hardening 37.35s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-SEC-12-T2 | T | pass | 2026-12-17 21:06 | .claude/scratch/acceptance-DCM-SEC-12 @9e4a8c7+6a5d7c30; scope backend, 10 tests, batched x2; shared batch wall 102.88s; reported test time 88.97s; files/classes: src.django_core_micha.billing.tests.test_central_checkout_attempts 16.40s, src.django_core_micha.billing.tests.test_checkout_attempts 32.26s, src.django_core_micha.billing.tests.test_declarations_intake 2.97s, src.django_core_micha.billing.tests.test_sec12_hardening 37.35s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-SEC-12-T3 | T | pass | 2026-12-17 21:06 | .claude/scratch/acceptance-DCM-SEC-12 @9e4a8c7+6a5d7c30; scope backend, 10 tests, batched x2; shared batch wall 102.88s; reported test time 88.97s; files/classes: src.django_core_micha.billing.tests.test_central_checkout_attempts 16.40s, src.django_core_micha.billing.tests.test_checkout_attempts 32.26s, src.django_core_micha.billing.tests.test_declarations_intake 2.97s, src.django_core_micha.billing.tests.test_sec12_hardening 37.35s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-SEC-12-T4 | T | pass | 2026-12-17 21:06 | .claude/scratch/acceptance-DCM-SEC-12 @9e4a8c7+6a5d7c30; scope backend, 60 tests, batched x2; shared batch wall 102.88s; reported test time 88.97s; files/classes: src.django_core_micha.billing.tests.test_central_checkout_attempts 16.40s, src.django_core_micha.billing.tests.test_checkout_attempts 32.26s, src.django_core_micha.billing.tests.test_declarations_intake 2.97s, src.django_core_micha.billing.tests.test_sec12_hardening 37.35s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
<!-- acceptance:end -->