# DCM-SEC-9: Throttles key on the real client; bound image decode, reset oracle, healthz and log redaction (S248, S283, S277, S299, S253, S284)

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome

- Goal: Every DRF throttle in an app that installs django-core-micha identifies an anonymous client by the shared client address. In the same release, dcm closes four cheap abuse and logging gaps.
- Expected outcome:
  - **S248.** DRF throttles in an app with dcm installed resolve the client through `resolve_client_ip`, with no app code change. This covers the stock `AnonRateThrottle`, `ScopedRateThrottle`, the anonymous branch of `UserRateThrottle`, and app subclasses of `SimpleRateThrottle` that use DRF's `get_ident`. A client-supplied `X-Forwarded-For` never selects a throttle bucket.
  - **S283.** A messaging image attachment whose pixel dimensions or size exceed a bound is rejected before its pixel data is decoded.
  - **S277.** The password reset request:
    - answers known and unknown addresses with the same response and without a timing difference caused by mail delivery;
    - never returns a 500 because a mail could not be sent;
    - applies its `password_reset` throttle scope.
  - **S299.**
    - An anonymous `healthz` response no longer names missing configuration keys.
    - Repeated anonymous calls do not each start a new check run; a short-lived cached result serves them.
    - The version field stays, because deploy verification reads it.
  - **S253, S284.** The `redact_pii` filter also covers the `django_core_micha` logger tree and `uvicorn.access`.
  - The change ships as a minor dcm release.
- Existing capabilities:
  - `django_core_micha.auth.client_ip` (`resolve_client_ip`, `ClientAddressThrottleMixin`, DCM-SEC-4, 3.20.0) and the `Core*RateThrottle` classes already key on `CF-Connecting-IP`.
  - The `redact_pii` filter exists in the base `LOGGING`.

## Scope + non-goals

- In scope:
  - dcm's throttle identity for DRF;
  - `messaging/attachments.py` image validation;
  - the password reset request flow in `invitations`;
  - `health` views;
  - the base `LOGGING` filters;
  - the tests for each.
- Explicit non-goals and do-not-touch:
  - App pin bumps: the apps take this release in a later coordinated bump (operator, 2026-12-12). S248 stays partial until then.
  - App-local throttle classes.
  - S259, the `traefik_proxy` network bypass.
  - Every other dcm finding.
  - Changing throttle rates.
  - Removing the version from `healthz`.
- Carried: none.

## Tier · precondition / gate

- Tier 3: a change inside shared-core that touches authentication flows and rate limiting.
- Effort: 5/10.
- No precondition. A major version is not allowed; this is a minor release.

## Risks

- **Throttle buckets change in every app at its bump.** Clients behind one NAT now share a bucket only when their Cloudflare client address is the same. Local and internal requests without `CF-Connecting-IP` fall back to `REMOTE_ADDR`, as the `Core*` throttles already do.
- **Overriding DRF identity globally can surprise an app** that subclasses `SimpleRateThrottle` with its own `get_ident`. Such an override must keep working.
- **A dimension bound that is too low rejects legitimate photos.** The bound must admit normal phone photos.

## Required evidence

- Unit tests in dcm:
  - **S248:** a stock `AnonRateThrottle`, a `ScopedRateThrottle` and a plain `SimpleRateThrottle` subclass bucket by `CF-Connecting-IP`, and a changed `X-Forwarded-For` does not change the bucket.
  - **S283:** an oversized image is rejected before decode, and a normal photo passes.
  - **S277:** a mail backend failure on a known address yields the neutral response, the same as for an unknown address.
  - **S299:** the anonymous `healthz` body carries no missing key names, and a second call within the cache window does not rerun the checks.
  - **S253, S284:** the logging configuration attaches `redact_pii` to the `django_core_micha` and `uvicorn.access` loggers.
- Run the existing `client_ip`, throttle, `health`, `invitations` and messaging attachment tests as the affected set.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- Client identity: `src/django_core_micha/auth/client_ip.py` and `src/django_core_micha/auth/throttles.py:29-37`. App start hook: `src/django_core_micha/auth/apps.py:8`.
- DRF defaults: `src/django_core_micha/settings/settings_base.py:335-345` (`DEFAULT_THROTTLE_CLASSES`, `DEFAULT_THROTTLE_RATES`).
- Logging: `src/django_core_micha/settings/settings_base.py:528-549` (`LOGGING`, `redact_pii`).
- Image validation: `src/django_core_micha/messaging/attachments.py:57-68` (`_safe_image`).
- Reset request: `src/django_core_micha/invitations/mixins.py:39-48`, `src/django_core_micha/invitations/mixins.py:155-180` and `src/django_core_micha/invitations/emails.py:88`.
- Health: `src/django_core_micha/health/views.py:85`, `src/django_core_micha/health/views.py:186-224` and `src/django_core_micha/health/views.py:250`.
- Existing tests: find them with `rg -l "client_ip|RateThrottle|healthz|reset_request|_safe_image" tests src`.
- Environment: pytest uses the repo's `.venv-test` interpreter. No database server is needed for these unit tests.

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
> **Files.** Read a file over ~400 lines by locating with `Grep -n` and reading only the needed
> range — never the whole file, never the same range twice without a change in between. Write new code
> into cohesive modules named by behaviour: a new source or test file stays under ~400 lines; code
> added to a file already over ~800 lines goes into a new module unless it is a small change to
> existing logic. Name test files by the behaviour they cover, never by the work-order ID.
>
> Narrate continuously: a `PLAN: <step1> | <step2> | …` line up front, then a single-line
> `PROGRESS: [<n>/<total>] <present-tense action>` before every relevant action (and `… done` on
> completion), spaced so no gap exceeds ~2 min, stdout unbuffered, plus exactly one final
> `RESULT: DONE|BLOCKED <reason>`.

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Dispatch the initial implementation through the configured `implementation` entry per `orchestrate-codex`. Pass the complete WO including the in-file preamble.

Launch evidence: unverified until dispatch.

## Review routing

Tier 3: lenses envelope, regression, duplication, tests and sec_review, concurrently on the diff, plus the Orchestrator's security, permission and exposure pass.

## Verification

The affected test set through `tests.py --wo DCM-SEC-9` after the last fix.

## Register + commit

Land with `land.py`; the register row moves to `in-review` on landing and to `done` with the evidence above. Report the findings closed or left partial to the Expertenchat for `webapp-management/SECURITY_FINDINGS.md`.

## Gate record

Gate #1 approved by the operator 2026-12-12 (chat reply "Ja, fünf starten" in the WM-SEC-50 Expertenchat).

## Completion

Release 3.67.0 (minor). No app pin bumped (operator, 2026-12-12). Implementer: codex/gpt-6.1-terra (RESULT: DONE) plus two fix dispatches (fix_defect, same model).

Findings by Envelope item:

- **S248: already closed in dcm.** `drf_throttle_identity.install_stock_throttle_identity()` (DCM-SEC-6, 3.56.0, wired in `auth/apps.py`) patches `BaseThrottle.get_ident` to `resolve_client_ip`; its tests (`tests/test_drf_stock_throttle_identity.py`: stock Anon/User/Scoped, a plain `SimpleRateThrottle` subclass, rotating `X-Forwarded-For`, own-`get_ident` override kept, REMOTE_ADDR fallback) pass in the affected set. No code change here. Partial for the apps until they take dcm >= 3.56.0 (this release carries it).
- **S283:** `_safe_image` rejects raw size over `MAX_ATTACHMENT_SIZE`, any side over 12000 px and over 64,000,000 pixels from the header, before `verify()`/`load()`. 64 MP admits 48 MP phone photos.
- **S277:** `reset_request` looks the user up once for known and unknown addresses; for a known one it builds the link with `self._build_frontend_url` (app overrides kept) and submits only the send to a 4-thread executor; a mail error is logged and never reaches the response; identical 200 body both ways. Fallback `CoreScopedRateThrottle` (`password_reset`) is appended when the view has no client-address scoped throttle (a body-keyed one does not count) and the rate exists.
- **S299:** anonymous `healthz` no longer carries `missing`; result cached 10 s per process under a lock (`reset_healthz_cache()` for tests); `version` stays.
- **S253, S284:** `LOGGING["loggers"]` gives `django_core_micha` the console handler (it carries `redact_pii`) plus the filter, and `uvicorn.access` the filter; a subprocess test proves a child logger and an access record are redacted.

Orchestrator three-question pass: (1) the diff does what Part A asked; (2) nothing outside Part A beyond the throttle-fallback guard and a `reset_healthz_cache()` helper; (3) S248 needed no change (see above).

Tests: affected set via `tests.py --scope backend --wo DCM-SEC-9` with the repo `.venv-test` first on PATH: 104 passed, 0 failed (client_ip, DRF stock throttle identity, health view, auth/registration throttles, invite link lifetime, security notifications, bootstrap, new abuse-bound tests). Note: the first attempt of the gate ran with the global Python (no Pillow, installed dcm) and left seven stale red unit names (`.py::tests.*`) in the WO gate file that no later run can clear; they are collection errors of that wrong-interpreter run, not tests.

Review: round 1 and the closing round 2, lenses envelope, regression, duplication, tests, sec_review. 14 raised after deduplication, 10 accepted, worst accepted: defect. Rejected: S248 blocker (already shipped in 3.56.0, the lens did not see the unchanged module), logging-children (already fixed by the console handler, proven by the subprocess test), reset timing difference (only token and URL work, microseconds, not caused by mail), version-value assertion (value pinned in `test_health_view.py::TestVersionInfo`). Fixed from round 1: throttle fallback shape and rate guard, health cache test isolation, unbounded threads (bounded executor), weak tests. Carried (2, `work-orders/carried.md`): in-memory reset-mail queue (lost on restart, unbounded queue); no 429-through-view test for the reset throttle.

Part B: accurate (line numbers drifted by a few lines only; S248 files already contained the work).

Pre-existing red: none seen in the affected set.
