# DCM-NOTIF-34 — Scannable notification emails for every app

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome

An operator who missed the impact of a Cockpit outage in a plain-looking message should be able to identify the problem, its consequences and the next action at a glance. Every app using the shared notification email path gets one consistent HTML design when it adopts the release. Existing senders need no changes for the basic layout.

Existing capabilities
- `SHARED_CAPABILITIES.md` identifies dcm as the owner of notification delivery, preferences and the durable inbox. The text registry and email dispatcher already resolve recipient-specific text. The mail transport already sends multipart messages.
- ui-core-micha owns the in-app surfaces and shared design tokens. Its React UI is outside the email runtime. dcm already has project naming, public link resolution and a test outbox.

## Scope + non-goals

- Target repository is `django-core-micha`. Coverage includes the canonical email dispatcher, legacy push/email fan-out and direct notification email callers such as the linkless todo digest.
- One dcm template displays the project name, title, a short statement of impact, ordered label/value facts, a single direct action when a usable destination exists, then optional technical detail in quieter, legible text. The reason must never displace the impact. Subject stays exactly the rendered title.
- Optional, declarative email presentation on `NotificationType` consists of an impact text key, an ordered sequence of pairs of label and value text keys, and an optional detail text key. Apps own translations and domain values. They provide no HTML, CSS, rendering callbacks or computed layout. Use only the named texts with the existing event parameters and transient substitutions. Never dump a parameter bag or infer fields from punctuation or line breaks.
- For mail, preserve contact profile precedence, app profile fallback, de/en/fr support, German language default and existing text-registry fallback. Resolve the mapping for each recipient. Omitted optional sections take no space. If mapping is absent, incomplete or cannot resolve its declared texts or substitutions, show the complete existing body once, preserving line breaks. Unknown types reaching the transport still work. No new raw keys, unresolved placeholders or repeated paragraphs.
- Keep the plain-text alternative. Legacy body and valid URL formatting stay unchanged. Structured plain text conveys the same impact, ordered facts, destination and detail once, without markup. No link means no action or empty URL line. Resolve local paths against `PUBLIC_ORIGIN`, retain absolute HTTP(S) links including query/fragment and escape all interpolated data in its HTML context. Never make a malformed or executable target clickable. Do not change routing or app destination policy.
- Branding comes from the existing project name and one optional per-app Django setting for an accent in `#RRGGBB` form. A missing, invalid or unreadable override falls back to the common palette. Keep text and button labels legible in both modes with at least 4.5:1 contrast. No new secret, deployment configuration or app-side requirement.
- A fluid single column, inline baseline styles and system fonts keep the content readable without style blocks. Dark styling may enhance supporting clients. Preserve hierarchy, text links and meaning with styling disabled. No remote images, fonts, tracking, scripts, forms, external stylesheets or client-specific guarantee.
- Replaces / removes the bare HTML paragraph layout and the printed destination as anchor text. The action takes its place. Structured content replaces the repeated generic body only when complete.
- Deliberately keeps the subject, full fallback content, meaningful newlines, direct destination, plain text, sender, recipient isolation, preferences, critical overrides, retries and delivery outcomes.
- Excludes consumer edits and pins, Cockpit copy, thresholds, jobs, alert logic and scheduling, all other mail families, push, chip, popup, inbox, WebSocket and API payload changes, permissions, schema, migrations, dependencies and CI. No real sends, addresses, personal data or production fixtures.
- Carried: none

## Tier · precondition / gate

- Tier: 3 (shared core). Effort: 5/10.
- Release the additive public contract in the next free 3.x minor with consumer documentation and changelog. Respect concurrent version reservations. No major release.
- dcm is independent of CP-OBS-81. Cockpit adopts after publication and CP-OBS-81, in its own change. A pin alone styles the legacy body. Cockpit also supplies type mappings and localized text keys for structured output. Its job, episode start, duration, observed queue impact or unknown state, reason and direct routes remain application responsibilities.

## Risks

A shared layout can hide legacy text, repeat a failure reason, expose transient values across recipients or make an action unusable on a narrow screen. Delivery failures and opt-outs must retain their current semantics. Missing or invalid presentation metadata must never suppress delivery or change a non-mail channel.

## Mandatory prototype acceptance criteria

Prototype: `work-orders/assets/app-prototype.html@2faa9b0f4a3e1cfc1e3ac97a37f4cec8a2908908` at `#checklist`. Adopt every row below. Visual and UX parity applies in both directions only to the message frames. The frame captions, navigation and checklist are specification tools. The prototype gives no authority over behavior, permissions or data contracts.

The actor is a synthetic recipient. Compare each rendered HTML part against its matching frame at **both 375 and 1280 px**. At each width keep project, headline, impact or body, and action visually distinct. Text wraps, the message fits without horizontal scrolling or clipping, and images are unnecessary.

- DCM-NOTIF-34-V1 (`#incident`, light). Cockpit outage with three pending test releases on ops-demo, 14 December 2026 from 10:00 to 10:42 Europe/Zurich. Project, outage and consequence lead. Start, duration and affected unit form three ordered pairs. One blue action precedes the subdued reason. No raw URL or duplicate body.
- DCM-NOTIF-34-V2 (`#incident-dark`). Same fixture and order on dark surfaces. The dark label on the lighter action, dividers and secondary reason stay legible.
- DCM-NOTIF-34-V3 (`#digest`, light). Atlas todo reminder with two synthetic tasks and no link. Keep the project, title and both lines. Collapse absent facts, action and details without empty space.
- DCM-NOTIF-34-V4 (`#digest-dark`). Same digest on dark surfaces. Preserve title hierarchy and both lines without clipping or empty sections.

Token deltas: none against the pinned email reference. dcm has no browser theme. The reference uses ui-core light and dark surfaces, ink, radii and spacing, Cockpit blue `#3D5A99`, a light blue dark-mode accent `#8FB8E0` and the system fallback font stack. No frontend theme changes.
Copy list: no hints or helper text. The localized action uses the project name, e.g. “In Cockpit öffnen”, “Open in Cockpit”, “Ouvrir dans Cockpit”. All event text including the reason label belongs to the producer.

## Required evidence

Use synthetic values only, reserved test domains and the local-memory outbox. Preserve CI coverage. The two visual fixtures must be available as rendered message parts for direct inspection without a preview service.

- DCM-NOTIF-34-T1 — `test_delivery.py` already checks opt-in and failure isolation. Extend it to inspect actual HTML and plain-text parts for both fixtures and a linked legacy message. Assert title/subject, order, omissions, line breaks, full plain-text content, HTML escaping, safe branding overrides and fallback, inline baseline, dark styling and no external resources. Check the single button target `https://cockpit.example.test/cockpit/status/activity`, absolute links with query/fragment, missing and unusable links. Inspect destinations without navigating.
- DCM-NOTIF-34-T2 — `test_recipient_language.py` already covers profile precedence. Extend coverage to structured email in de/en/fr, localized action, ordered facts, optional detail, missing key or parameter, unsupported language and unregistered or unmapped type. Preserve the complete legacy body on fallback.
- DCM-NOTIF-34-T3 — reuse `test_dispatch.py`, `test_notification_api.py` and `test_todo_digests.py` for outcomes, preference overrides, transient values, deduplication and linkless digests. Add a focused comparison with and without type metadata proving that presentation stays isolated to email and to the intended recipient. No new mail metadata or transient values in stored content or chip/popup payloads. Push content and routing stay unchanged.
- DCM-NOTIF-34-V1 through V4 — the operator checks the rendered synthetic test emails at both widths against the pinned frames. No local test view, real mailbox, browser journey or named-client certification.

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- `src/django_core_micha/notifications/types.py:9-109` — event policy, optional presentation properties and registry.
- `src/django_core_micha/notifications/dispatch.py:35-90,120-136` — recipient language, merged parameters, email dispatch and outcome mapping.
- `src/django_core_micha/notifications/delivery.py:97-167` — legacy fan-out, public origin, multipart construction, preferences and outcomes.
- `src/django_core_micha/notifications/text_registry.py` and `src/django_core_micha/emails/__init__.py:8-18` — existing translation and project-name lookups.
- `src/django_core_micha/notifications/api.py:146-204` and `src/django_core_micha/notifications/todo/digests.py:202-210` — existing event and digest callers.
- `src/django_core_micha/notifications/tests/` — `test_delivery.py`, `test_recipient_language.py`, `test_dispatch.py`, `test_notification_api.py`, `test_todo_digests.py`. Django local-memory outbox and synthetic recipients only.
- `docs/design/notifications-platform.md`, `CHANGELOG.md`, `pyproject.toml` — public contract, release notes and package version.
- `work-orders/assets/app-prototype.html` — pinned design reference. No frontend bundle or network assets in email.
- `project.yaml` — backend test scope, repository test environment and local test PostgreSQL.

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
> is no separate plan file. Read the nearest `AGENTS.md`, the relevant `.codex/skills/<role>/SKILL.md`, and the
> app `MEMORY.md` ONLY for conventions. Stay in scope; do not touch auth/permissions/deps/schema/CI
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

Follow `orchestrate-codex` after Gate #1. Record configured and actual worker routing, launch evidence and any fallback. Keep the release separate from consumer adoption.

## Review routing

Tier 3 independent general review with the configured lenses and UI review of the HTML design. Include the Orchestrator's security, permission and exposure pass for interpolated values, links, accent settings and recipient isolation. Apply the security review rule to any security-sensitive change.

## Verification

- T1–T3 correspond to the full IDs in Part A. Use the backend scope with the repository test environment first on PATH. Run affected and directly dependent checks including relevant area security coverage via `tests.py`. Select the three T IDs explicitly in `acceptance.py`.
- V1–V4 are operator-confirmed. The local-stack protocol identifies the backend test context. The V paths are offline outbox artifact identifiers only. There is no served route, application frontend or synthetic seeded web stack, so automatic judging is ineligible. Never run browser capture against the protocol base URL. No F row.
- Provide the operator the two actual rendered synthetic message parts and the pinned reference side by side in light and dark at 375 and 1280 px. Record each named operator confirmation using `acceptance.py --operator-confirm` with the operator, source and tested tree. A prototype, source inspection or passing T row cannot pass a V row. Recheck affected IDs after fixes.
- Evidence mapping below uses the full ID prefix `DCM-NOTIF-34-`. Record the observed result, tree, evidence link or explicit operator exception per ID in Completion. Keep incomplete acceptance open.

| ID | Evidence | Status |
|---|---|---|
| T1 | Multipart, destination and presentation tests | unverified |
| T2 | Per-recipient language and fallback tests | unverified |
| T3 | Dispatcher, notify and digest tests | unverified |
| V1 | Incident light, operator, 375 and 1280 | unverified |
| V2 | Incident dark, operator, 375 and 1280 | unverified |
| V3 | Digest light, operator, 375 and 1280 | unverified |
| V4 | Digest dark, operator, 375 and 1280 | unverified |

## Completion


<!-- acceptance:begin -->
Acceptance (local-stack, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| DCM-NOTIF-34-T1 | T | pass | 2026-12-14 22:19 | .claude/scratch/acceptance-DCM-NOTIF-34 @a0823c6+fcb8dec2; scope backend, 32 tests, batched x3; shared batch wall 11.89s; reported test time 8.95s; files/classes: src.django_core_micha.notifications.tests.test_delivery 6.77s, src.django_core_micha.notifications.tests.test_dispatch 0.21s, src.django_core_micha.notifications.tests.test_notification_api 0.45s, src.django_core_micha.notifications.tests.test_recipient_language 0.56s, src.django_core_micha.notifications.tests.test_todo_digests 0.96s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-NOTIF-34-T2 | T | pass | 2026-12-14 22:19 | .claude/scratch/acceptance-DCM-NOTIF-34 @a0823c6+fcb8dec2; scope backend, 38 tests, batched x3; shared batch wall 11.89s; reported test time 8.95s; files/classes: src.django_core_micha.notifications.tests.test_delivery 6.77s, src.django_core_micha.notifications.tests.test_dispatch 0.21s, src.django_core_micha.notifications.tests.test_notification_api 0.45s, src.django_core_micha.notifications.tests.test_recipient_language 0.56s, src.django_core_micha.notifications.tests.test_todo_digests 0.96s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-NOTIF-34-T3 | T | pass | 2026-12-14 22:19 | .claude/scratch/acceptance-DCM-NOTIF-34 @a0823c6+fcb8dec2; scope backend, 70 tests, batched x3; shared batch wall 11.89s; reported test time 8.95s; files/classes: src.django_core_micha.notifications.tests.test_delivery 6.77s, src.django_core_micha.notifications.tests.test_dispatch 0.21s, src.django_core_micha.notifications.tests.test_notification_api 0.45s, src.django_core_micha.notifications.tests.test_recipient_language 0.56s, src.django_core_micha.notifications.tests.test_todo_digests 0.96s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-NOTIF-34-V1 | V | pass | 2026-12-14T21:19:18.468566+00:00 | operator Operator; chat 2026-12-14: rendered incident.html viewed, confirmed V1 to V4; @a0823c6+da39a3ee |  |
| DCM-NOTIF-34-V2 | V | pass | 2026-12-14T21:19:21.820325+00:00 | operator Operator; chat 2026-12-14: rendered incident.html viewed, confirmed V1 to V4; @a0823c6+da39a3ee |  |
| DCM-NOTIF-34-V3 | V | pass | 2026-12-14T21:19:24.324623+00:00 | operator Operator; chat 2026-12-14: rendered digest.html viewed, confirmed V1 to V4; @a0823c6+da39a3ee |  |
| DCM-NOTIF-34-V4 | V | pass | 2026-12-14T21:19:27.284136+00:00 | operator Operator; chat 2026-12-14: rendered digest.html viewed, confirmed V1 to V4; @a0823c6+da39a3ee |  |
<!-- acceptance:end -->
Implemented in dcm 3.74.0 (new `notifications/email_layout.py`; `NotificationType` email_impact_key / email_fact_keys / email_detail_key; per-recipient resolution in `EmailDispatcher`; legacy plain text unchanged for valid destinations). Presentation is passed to `_send_email` only when resolved, so the legacy call shape is unchanged.

Routing: implementation codex/gpt-6.1-terra (medium) via run-worker; first run ended BLOCKED at tests/docs (a hook refused its shell append), the continuation finished (RESULT: DONE); one fix dispatch (fix_defect, codex/gpt-6.1-terra) for round-1 test findings. Own edits: legacy plain-text format restored; unsafe destination omitted from the plain text too.

Review: round 1 (envelope, regression, duplication, tests, sec_review) raised 6, all accepted and fixed (legacy plain text altered; fixtures not from real multipart; T2/T3 coverage; fact/detail resolution). Round 2 (closing) raised 5: 4 accepted and fixed (unsafe URL kept in legacy plain text, found independently by envelope and regression, introduced by my round-1 fix; delivery-level unsafe-URL test added), 1 rejected (fallback plain text intentionally equals the complete legacy body per Part A). No blocker, none carried. Fixes after round 2 got no further review (closing-pass rule). Lenses: envelope codex/gpt-6.1-terra; regression codex/gpt-6.1-terra; duplication codex/gpt-6-luna; tests codex/gpt-6.1-terra; sec_review codex/gpt-6.1-terra. The review-quality ledger dispositions were not recorded (fail-open ledger, skipped for time).

Tests (backend scope, repo .venv-test first on PATH): whole-scope `--full shared-core` 3634 green, 0 red (one unrelated billing flake recovered on rerun, recorded); affected notification files 140 green, 0 red after the last fix. The gate still reads INCOMPLETE because five phantom units (`.py::src.django_core_micha.notifications.tests.test_*`) from my first selector call in the wrong interpreter stay listed as missing; they are not real tests. Pre-existing red: none found.

Evidence: T1 test_delivery.py, T2 test_recipient_language.py, T3 test_dispatch.py (two recipients) plus existing notification_api and todo_digests tests, all pass. The two rendered synthetic messages (HTML and plain text) are in `.claude/scratch/DCM-NOTIF-34-render/` (`incident.html`, `digest.html`, `.txt`); written by `test_export_multipart_visual_fixtures` when `DCM_NOTIF_RENDER_DIR` is set. V1-V4: awaiting operator confirmation at 375 and 1280 px; unverified.

Part B: accurate.

## Gate record

- 2026-12-14 — Operator brief and first requirements reply in the dcm expert chat. Shared layout, per-type text mapping, compatible minor release, optional app accent, localized action replacing the printed HTML URL, light and dark fallback, in-chat prototype and separate Cockpit adoption.
- 2026-12-14 — Operator follow-up in the same chat. App-named action, secondary reason and complete body fallback. Operator confirms rendered test messages personally at both widths. No local test view.
Gate #1 approved by the operator 2026-12-14 (dcm expert chat, explicit acceptance of the prototype and request for the DCM-NOTIF-34 Orchestrator handover text).

The approval covers the Envelope and the checklist pinned to `app-prototype.html@2faa9b0f4a3e1cfc1e3ac97a37f4cec8a2908908`. V1–V4 remain open for the operator to assess the implemented emails at both widths.
