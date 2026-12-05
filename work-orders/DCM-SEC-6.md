# DCM-SEC-6 — Stock DRF throttles in consumer apps identify the client by Cloudflare's address

Prepared: 2026-12-05. Target repository: `django-core-micha` (`main`, minor release). Origin: webapp-management SECURITY_FINDINGS.md S248 (rest after DCM-SEC-4), S244.

# A. Envelope — addressed to everyone

## Goal & expected outcome

- Goal: every DRF throttle in an app on the shared core identifies an anonymous sender by the shared client address, including the stock DRF throttle classes that apps use directly.
- Expected outcome: with `django_core_micha` installed, a throttle built on DRF's stock classes (`AnonRateThrottle`, `UserRateThrottle` for anonymous requests, `ScopedRateThrottle`, or an own `SimpleRateThrottle` subclass that keys on `get_ident`) buckets by the address `resolve_client_ip` returns (`CF-Connecting-IP`, else `REMOTE_ADDR`). Rotating `X-Forwarded-For` no longer resets a budget anywhere in the estate. Apps get this through the dcm pin bump alone, without editing their settings, middleware list or throttle classes.
- Existing capabilities: `django_core_micha.auth.client_ip` (`resolve_client_ip`, `ClientAddressThrottleMixin`) and the `Core*RateThrottle` classes from DCM-SEC-4 (3.20.0); allauth's rate limits already use the same address through `CoreAccountAdapter.get_client_ip` in every app. `CoreAuthConfig.ready()` already applies a process-wide default at startup (`secure_default_admin_site`).

## Why

DCM-SEC-4 fixed the identity for dcm's own defaults and views. Apps that name DRF's stock classes keep DRF's own identity, which with `NUM_PROXIES` unset is the raw, sender-controlled `X-Forwarded-For`. Stand `main` 2026-12-05: kerzenziehen and reimbursements override `DEFAULT_THROTTLE_CLASSES` with the stock classes; survey_app, survey_contact_app, spesix, fitness-monitor, cockpit, bigler-consult, hpc-bridge, Gustav, Cinevia, Kira and Photogallery use stock throttle classes in their views. Twelve of eighteen apps define their own `MIDDLEWARE` list, so a fix that needs a per-app settings entry would not reach them; the fix has to take effect from the installed core.

## Operator decisions this Envelope records (2026-12-05)

1. The rest of S248 is closed centrally in django-core-micha, not per app.
2. The identity is the one DCM-SEC-4 defined (`resolve_client_ip`); this WO does not change its rules.
3. It takes effect through the pin bump alone: no per-app settings, middleware or throttle edits are required.

## Scope + non-goals

- In scope: the identity DRF's stock throttles use in a process where django-core-micha is installed; a release note naming the behaviour change for consumers.
- Non-goals: no change to rate values or scopes; no change to throttles that override `get_ident` or build their cache key from something other than `get_ident` (key-, body- or user-based throttles, e.g. jg-ferien `DepartmentFeedbackThrottle`, dcm `PerEmail*`); no change to `resolve_client_ip`'s rules, the audit helper or the allauth adapter; no consumer pin bumps; no app code (survey_app's and Gustav's stored first-XFF address are app findings, tracked in S248); no network or proxy configuration (WM-SEC-37).

## Tier · precondition / gate

- Tier 3: a change inside the shared core on a security surface (abuse protection of every app's public endpoints).
- Precondition: none.

## Risks

- A process-wide default affects every app on the next bump; an app that intentionally relied on the `X-Forwarded-For` identity would change behaviour. None is known; local development without `CF-Connecting-IP` falls back to `REMOTE_ADDR`, as with the dcm defaults today.
- Throttles that override `get_ident` must keep their own identity; overriding them would break deliberate app choices.
- The identity is unforgeable only for traffic that reaches the app through Cloudflare; neighbouring containers on the shared network are WM-SEC-37, the tailnet is S260.

## Required evidence

- Existing evidence first: `tests/test_client_ip.py` (resolver and `Core*` classes) stays green unchanged.
- New test, scoped: in dcm's test settings, a stock `rest_framework.throttling.AnonRateThrottle` and `ScopedRateThrottle` (and a `SimpleRateThrottle` subclass that keys on `get_ident`) with a small rate throttle a request carrying a fixed `CF-Connecting-IP` after the budget, and changing only `X-Forwarded-For` does not reset it; without the CF header the bucket is `REMOTE_ADDR`.
- New test, scoped: a throttle subclass that defines its own `get_ident` keeps returning its own value.
- Release note in `CHANGELOG.md` names the behaviour change and that apps need only the pin bump.

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- Shared resolver and mixin: `src/django_core_micha/auth/client_ip.py` (`resolve_client_ip`, `ClientAddressThrottleMixin`).
- Core throttle classes: `src/django_core_micha/auth/throttles.py` (`CoreAnonRateThrottle`, `CoreUserRateThrottle`, `CoreScopedRateThrottle`, body-keyed throttles that stay as they are).
- Startup hook of the auth app: `src/django_core_micha/auth/apps.py` (`CoreAuthConfig.ready`, existing process-wide default `secure_default_admin_site`).
- Settings default: `src/django_core_micha/settings/settings_base.py` (`REST_FRAMEWORK["DEFAULT_THROTTLE_CLASSES"]`, ~line 335).
- DRF identity reference: `rest_framework/throttling.py` (`BaseThrottle.get_ident`, `SimpleRateThrottle.get_cache_key`, `AnonRateThrottle`, `ScopedRateThrottle`) in the installed DRF.
- Existing tests to keep green and extend from: `tests/test_client_ip.py`, `tests/test_auth_throttles.py`, `tests/test_bootstrap.py`; minimal settings in `tests/settings.py` (locmem cache, `RequestFactory`).
- Environment: no database needed for throttle tests; pytest through `.venv-test`.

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

Configured `implementation` entry per `orchestrate-codex`; Tier 3, shared core, not infra lane.

## Review routing

Tier 3: the configured review lenses concurrently plus `sec_reviewer`, one closing re-run; the Orchestrator's own security pass on the startup hook (process-wide effect, which classes it reaches and which it must not).

## Verification

Scoped tests: `tests/test_client_ip.py`, `tests/test_auth_throttles.py`, `tests/test_bootstrap.py`, the new throttle-identity test file. After release, one consumer check is welcome but not required here (consumer bumps are out of scope).

## Register + commit

Row to `done` with the review line and landing SHAs; minor release (version bump, CHANGELOG) per the repo's publish flow. After rollout, the Security chat sets S248 in webapp-management SECURITY_FINDINGS.md to `[x]` once the consumer apps run the release in production.

## Gate record

Gate #1 approved by the operator 2026-12-05 (Security chat, button "Orchestrator starten").

## Completion

Landed as 3.56.0. `CoreAuthConfig.ready()` calls `install_stock_throttle_identity()` (new `auth/drf_throttle_identity.py`): idempotent, skipped when `rest_framework` is not importable, replaces `BaseThrottle.get_ident` with `resolve_client_ip(request) or "unknown"` (the DCM-SEC-4 identity, unchanged). In DRF 3.18.3 `SimpleRateThrottle` does not define its own `get_ident`, so `AnonRateThrottle`, anonymous `UserRateThrottle`, `ScopedRateThrottle` and own `SimpleRateThrottle` subclasses inherit the patched method; a class defining `get_ident` (dcm `Core*` mixin, app overrides) keeps it. No settings, middleware or consumer edits.

Implementer: codex/gpt-5.6-terra effort medium (RAN line from `run-worker.py`; banner confirmed), 3 tests written and run once. Release note and version bump by the Orchestrator.

Tests (Orchestrator, `tests.py --scope backend`, repo `.venv-test` first on PATH): new `tests/test_drf_stock_throttle_identity.py` 3 passed; `tests/test_client_ip.py` 19 passed unchanged; full backend scope GREEN 2522/2522, 0 red, 3 skipped (full run because the hook is process-wide, not scoped).

Envelope pass (Orchestrator): (1) the diff delivers Part A (stock classes bucket by `resolve_client_ip`, XFF rotation does not reset, `REMOTE_ADDR` fallback, own `get_ident` kept, CHANGELOG names the change and pin-bump-only); (2) nothing beyond Part A, rates, scopes, resolver rules, audit helper and allauth adapter untouched; (3) nothing missing. Security pass: the patch reaches only classes inheriting `BaseThrottle.get_ident`; key-, body- and user-keyed throttles that override `get_ident` or build their key elsewhere are unaffected; identity is exactly `resolve_client_ip`.

Review round 1 (also the closing pass, no fixes followed): codex/gpt-5.6-terra envelope, regression, tests, sec_review; codex/gpt-6-luna duplication. 2 raised after dedup, 0 accepted, carried: 0.
- envelope blocker + regression defect (same finding): "`SimpleRateThrottle` defines its own `get_ident`, so the `BaseThrottle` patch does not reach the stock classes". Rejected: false for the installed DRF 3.18.3 (`rest_framework/throttling.py` defines `get_ident` only at line 23 in `BaseThrottle`), and the new tests fail without the patch and pass with it. Risk noted: a future DRF that adds the override to `SimpleRateThrottle` would be caught by the same tests on that dependency bump.
- sec_review defect: `CF-Connecting-IP` is trusted without proving the request came through Cloudflare. Rejected as out of scope: it is the DCM-SEC-4 resolver rule this WO must not change (non-goal, Operator decision 2), network exposure is WM-SEC-37 and the tailnet S260 (see Risks).
- duplication, tests: no findings.

pre-existing red: none. Part B: accurate.
