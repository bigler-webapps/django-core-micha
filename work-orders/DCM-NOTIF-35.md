# DCM-NOTIF-35 — Named email presentation variants per notification type

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome

A notification type with several situations shows each one as a structured email: impact sentence, ordered facts and optional detail fit that situation. A normal event never falls back to the complete legacy body only because one situation has different facts than another. Cockpit's `status.job_failed`, `status.job_persisting` and `status.job_recovered` are the first consumers: ops-poller with a known queue ("N releases wait in the deploy queue"), ops-poller with an unknown queue ("state of the deploy queue unknown"), and any other job ("job X failed on host Y"). The language is resolved per recipient from text keys; the producer sends no pre-worded sentence, no placeholder value and no additional type.

Existing capabilities
- DCM-NOTIF-34 (dcm 3.74.0) owns the structured email path: optional `email_impact_key`, `email_fact_keys` and `email_detail_key` on `NotificationType`, per-recipient resolution in `EmailDispatcher`, complete legacy-body fallback. Those three fields are fixed per type and cannot express more than one situation.
- The event already carries `title_key`, `body_key` and `params` in `content`. Cockpit already sends a distinct `body_key` per situation (`StatusNotif.Job*`, `StatusNotif.Poller*`, `StatusNotif.PollerUnknown*`, each for failed, persisting and recovered), so it sends nothing new.

## Scope + non-goals

- Target repository is `django-core-micha`. An optional, declarative set of named email variants per `NotificationType`, selected by the event's existing `body_key`. A variant is a complete presentation of its own: impact text key, ordered label/value text-key pairs and optional detail text key. Nothing is inherited from the type's default presentation or from another variant.
- Selection and fallback, in this order. (1) The event's `body_key` names a declared variant: resolve only that variant. If any of its texts or substitutions cannot be resolved for the recipient, show the complete legacy body once, as in 3.74.0. A variant never falls back to the type default, because the default may describe another situation. (2) The `body_key` names no declared variant: use the type's default presentation (the three existing fields) when it is declared and fully resolves, otherwise the complete legacy body. (3) A type without variants behaves exactly as in 3.74.0. A presentation is never suppressed: every path ends in a sent email.
- The recipient language, profile precedence, app-profile fallback, de/en/fr support, German default, text-registry fallback, parameter and transient-substitution merging and the escaping and plain-text rules of DCM-NOTIF-34 apply to variants unchanged. Variants are email-only and per recipient; push, chip, popup, inbox, WebSocket and API payloads, stored `content` and routing stay unchanged. No new field is written to stored content.
- A malformed variant declaration (empty or non-text key, a variant without an impact key, a fact entry that is not a label/value pair) is rejected when the type is registered, not at delivery.
- Replaces / removes: nothing. The three type-level fields stay as the default presentation. The release is backward compatible with 3.74.0: existing registrations and existing tests pass unchanged.
- Deliberately keeps: subject, layout and visual design (no HTML or style change), legacy body fallback, `hidden_body_key` behaviour for push, preferences, critical overrides, retries and delivery outcomes.
- Excludes: consumer edits and pins (Cockpit CP-OBS-83 follows after the release), Cockpit copy and mappings, ui-core-micha, schema, migrations, dependencies and CI, other mail families, any new notification type. No real recipients, addresses or personal data in fixtures; synthetic values and reserved test domains only.
- Carried: none

## Tier · precondition / gate

- Tier: 3 (change inside shared-core). Effort: 4/10. No prototype: the rendered design does not change. No operator-confirmed V rows.
- Release the additive public contract as the next free 3.x minor after 3.74.0, with changelog and consumer documentation in `docs/design/notifications-platform.md`; respect concurrent version reservations. A major release is not covered by this WO and needs the operator's approval naming the version.
- Cockpit lands its pin bump and mapping in one change after publication (CP-OBS-83, owned by the Infra expert chat).

## Risks

A variant shown for the wrong situation misleads an operator during an incident; hence the strict no-fallback-to-default rule for a selected variant. A registry that accepts malformed declarations would fail only at delivery; hence registration-time validation. Missing or invalid variant data must never suppress delivery or alter another channel.

## Required evidence

Synthetic fixtures only, Django local-memory outbox, regular CI. Names are illustrative of the Cockpit shape, not Cockpit's own copy.

- DCM-NOTIF-35-T1 — extend `test_recipient_language.py`. For one type with three declared variants and a default: each `body_key` yields its own impact, facts and detail in de, en and fr; a `body_key` without variant yields the default; a selected variant with a missing text key, missing parameter or unsupported language yields the complete legacy body and never the default; a type without variants and an unregistered type behave as in 3.74.0; malformed variant declarations raise at registration.
- DCM-NOTIF-35-T2 — extend `test_delivery.py` and `test_dispatch.py`. Through the real dispatcher and the outbox, for two recipients with different languages: the three situations each produce the matching HTML and plain-text parts (impact once, facts in order, no placeholder, no unresolved key); the incomplete-variant case produces the legacy body once; push, chip and stored `content` are identical with and without variants; existing 3.74.0 tests still pass unchanged.

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- `src/django_core_micha/notifications/types.py:8-66` — `NotificationType` presentation fields and `__post_init__` validation.
- `src/django_core_micha/notifications/email_layout.py:12-32` — `resolve_presentation(policy, language, params)`, the single resolution seam.
- `src/django_core_micha/notifications/dispatch.py:120-148` — `EmailDispatcher.deliver`; merged parameters, language, `content` with `body_key`.
- `src/django_core_micha/notifications/text_registry.py` — existing per-language key resolution; reuse it, add no lookup.
- `src/django_core_micha/notifications/tests/` — `test_recipient_language.py`, `test_delivery.py`, `test_dispatch.py`; reuse their existing synthetic recipients and outbox helpers.
- `docs/design/notifications-platform.md:78` (email presentation contract), `CHANGELOG.md`, `pyproject.toml:7` — contract text, release notes, version.
- Environment: Django local-memory outbox and test database via the repo's test environment; no network, no dependencies.

## Preamble

> **You are the dispatched implementer of this work order, not its Orchestrator. Rules in `AGENTS.md`
> and in skills that address the Orchestrator, a Codex parent or the Expertenchat (delegation, dispatch,
> review, register, landing) do not apply to you. You never run `codex` or `codex exec`, never write to
> git, and never edit the register or `.claude/codex-status.md`.**
>
> **Your first tool action is the hook canary: run the shell command `codex-hook-canary-ws-gov-60`
> exactly (it is a command string, not a file). The expected result is a denial,
> `WS-GOV-60 canary: workspace hooks are active`; continue after it. If it is not denied, report
> that once as unverified hook coverage and continue.**
>
> The text above is the COMPLETE spec — the committed WO file's content, not a plan to refine; there
> is no separate plan file. Read the nearest `AGENTS.md` and the
> app `MEMORY.md` ONLY for conventions; the engineering rules of your task's area are part of your prompt, so load no other skill. Stay in scope; do not touch auth/permissions/deps/schema/CI
> unless the spec says so; do not update `MEMORY.md`. **Do NOT edit `WORK_ORDERS.md` — the register
> row and the review verdicts are the orchestrator's alone.** **Your tools are for editing source
> and test files and for running the tests you wrote — nothing else.** Do NOT install dependencies,
> touch a lockfile, run a package manager, or tidy up stray files; if something in the repo state
> blocks you, stop and report it as `RESULT: BLOCKED <reason>` instead of fixing it. Do NOT
> `git add`/`commit`/`push` — leave every
> change uncommitted in the working tree for the orchestrator's independent review. Add or extend
> only the tests explicitly requested under `Required evidence`. If you write tests, **run those
> tests once**. The Orchestrator runs the applicable evidence checks and owns the independent review.
>
> **Running your tests in the sandbox (WS-GOV-110, measured).** Django-core / Django app pytest: use the
> repo's own interpreter, `<repo>\.venv-test\Scripts\python.exe -m pytest -p no:cacheprovider <file>`; the bare
> `python` has no `django_core_micha`. Vitest works only when your writable root is that repo
> (`node node_modules/vitest/vitest.mjs run <file>`; with another root it fails with EPERM on
> `node_modules\.vite-temp`). Workspace gate suites: `python -I -B <test file>`. Never redirect a cache to
> make a tool work and never start a database or Docker. A test run that cannot work in the sandbox is NOT
> a blocker: when the code is complete and only the run is missing, end `RESULT: DONE` and add the line
> `TESTS NOT RUN: <reason>` (known reasons: needs PostgreSQL/Docker/WSL; SWC native addon refuses any
> sandbox cache folder, so Vitest on an SWC-plugin frontend such as jg-ferien cannot start). Use
> `RESULT: BLOCKED` only when the code itself cannot be completed.
>
> Narrate continuously: a `PLAN: <step1> | <step2> | …` line up front, then a single-line
> `PROGRESS: [<n>/<total>] <present-tense action>` before every relevant action (and `… done` on
> completion), spaced so no gap exceeds ~2 min, stdout unbuffered, plus exactly one final
> `RESULT: DONE|BLOCKED <reason>`.

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Follow `orchestrate-codex` after Gate #1. Record configured and actual worker routing, launch evidence and any fallback. Keep the release separate from Cockpit adoption; report version and release back to the Infra expert chat (`local_352c82ad-06db-4503-bbca-a5a9c223d20c`) in the completion report.

## Review routing

Tier 3 independent general review (requirements, engineering, tests lenses) plus the Orchestrator's security and exposure pass for variant selection by `body_key`, interpolated values and recipient isolation. No UI review: the rendered design is unchanged.

## Verification

- T1 and T2 correspond to the full IDs in Part A. Backend scope with the repository test environment first on PATH; run the affected and directly dependent notification tests via `tests.py`, plus `--full shared-core` for a shared-core change. Select the two T IDs explicitly in `acceptance.py`. No V or F rows.
- Confirm the version is the next free 3.x minor and that `pyproject.toml`, `CHANGELOG.md` and the design document agree.

| ID | Evidence | Status |
|---|---|---|
| T1 | Variant resolution and fallback tests | unverified |
| T2 | Dispatcher and multipart tests | unverified |

## Gate record

- 2026-12-14 — Operator decisions in the Infra expert chat: solution in dcm, no pre-worded text, no placeholders, no additional types; variant selection by `body_key`, complete variants, no fallback from a selected variant to the type default, default then legacy body for an unknown variant (answer "1-4 wie empfohlen").
Gate #1 approved by the operator 2026-12-14 (dcm expert chat, own request "Übergeben" for the DCM-NOTIF-35 Orchestrator handover).

## Completion

- Released as dcm 3.75.0 (pyproject, CHANGELOG and docs/design/notifications-platform.md agree). New optional `NotificationType.email_variants` (dict body_key -> {impact_key, fact_keys, detail_key}), validated in `__post_init__`; `resolve_presentation(..., body_key)`; selected variant never falls back to the default, unknown body_key uses default then legacy body.
- Routing: implementer codex/gpt-6.1-terra medium (run-worker, `--area` not yet accepted by the script at launch, omitted); one fix dispatch (fix_defect, same model) for round-1 test findings.
- Review: round 1 (requirements, engineering, tests, sec_review; all codex/gpt-6.1-terra): 4 raised (all test-side defects), 4 accepted, fixed. Round 2 closing: no findings. No UI review (design unchanged).
- Tests: backend scope `--full shared-core` 3689 green after the fix; T1 (test_recipient_language.py) and T2 (test_delivery.py, test_dispatch.py) green.
- Self-check after closing review: the fix worker's placeholder assertion (`"{" not in part`) tripped on the HTML CSS braces; replaced by a regex for `{word}` placeholders in test_delivery.py (test-only, 3 lines), reran test_delivery.py green.
- Environment note: the dcm backend scope needs `.venv-test\Scripts` first on PATH (Windows-style path in Bash), else the global dcm shadows the checkout.
- Part B: accurate. Pre-existing red: none.

| ID | Evidence | Status |
|---|---|---|
| T1 | test_recipient_language.py variant tests | pass |
| T2 | test_delivery.py / test_dispatch.py | pass |

