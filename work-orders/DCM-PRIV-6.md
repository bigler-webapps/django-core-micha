# DCM-PRIV-6 Complete the detector rotation challenge from the running app

## A. Envelope

**Target:** `django-core-micha` on `main`. **Tier 3** (a change inside shared-core to the credential handling of the client that sends unmasked text to the PII detector).

### Goal and outcome

The central PII detector (WM-INF-190) rotates an app's bearer token with an overlap of two verifier generations. It retires the old verifier only after a successful detector request from the **running application process**. That request must use the pending token and carry the one-time challenge issued for that rotation in exactly one `X-Detector-Challenge` header. A separate probe process or a file read does not count (WM-INF-190 Part A, "Tokens", and `webapp-management/docs/pii-detector-staging.md` "Rotation orchestration and recovery"). The DCM detector client (DCM-PRIV-4) today knows only `DCM_ASSISTANT_MASKING_DETECTOR_URL`, `_CREDENTIAL` and `_TIMEOUT`, so no app can complete a rotation.

Expected outcome: after a rotation `start` and the app's sanctioned reload, a DCM app completes the challenge on its own within the rotation window without user traffic. WM-INF-191 part 2b can then prove the rotation live on Maana staging.

### Delivery contract (decided at Gate #1, 2026-12-03: the recommended runtime-file contract)

The detector issues the challenge at rotation `start`. Today the named apply only prints it to the operator. The running app needs it as data.

- **Recommended:**
  - `start` writes the challenge into the app's protected runtime file as `DCM_ASSISTANT_MASKING_DETECTOR_CHALLENGE`. It does so in the same atomic update that publishes the pending token.
  - `finish` and `recover` remove that line.
  - DCM reads the setting. Each serving process that may call the detector sends one confirmation request after it starts.
  - The infra side of this contract is a webapp-management change and belongs to WM-INF-191 part 2b, not to this work order.
- **Alternative (not chosen):** DCM would attach the challenge only to the next ordinary detection request of each process. The rotation would then complete only if a real masked chat turn ran inside the 900-second window.

### Scope

- An optional setting, `DCM_ASSISTANT_MASKING_DETECTOR_CHALLENGE`:
  - Absent or empty: the client behaves exactly as today.
  - Present: it must be a bounded ASCII token. Any other value is refused with the existing `masking_unavailable` code and never sent.
- With the setting present, each long-running serving process makes one confirmation request after it starts, without waiting for user traffic. Serving processes are the web or ASGI process and an assistant worker process if the app runs one. The request:
  - goes to the existing `POST /v1/detect`;
  - uses the configured credential and the existing URL, redirect, proxy, timeout and response checks;
  - carries a fixed synthetic text with no user, chat or project data and a minimal valid type set;
  - carries exactly one `X-Detector-Challenge` header.
- Retries are bounded and stop after one success. A failed confirmation never blocks or alters ordinary masking, which keeps using the configured credential.
- The confirmation never runs in management commands, migrations or the test runner unless a test enables it explicitly.
- Ordinary detection requests never carry the challenge header.
- Logs, errors, metrics and exceptions never contain the challenge, the credential or the synthetic payload. Outcomes use only fixed codes.
- Document the setting, the lifecycle (set by rotation `start`, removed by `finish` or `recover`) and the one-confirmation-per-process behaviour in `docs/design/assistant-masking.md`.
- Minor release: changelog entry and version bump.

### Non-goals

- No change to the detector, the webapp-management rotation applies or the runtime delivery. That is WM-INF-191 part 2b, or WM-INF-190 for defects.
- No caller-triggered path: no endpoint, management command or view that accepts a challenge or token from a user or operator.
- No change to masking profiles, protected disclosure, provider dispatch or the detector request and response schema beyond the one header.
- No change in any consuming app. Maana's live rotation proof belongs to WM-INF-191 part 2b, MAANA-AI-2 stays without rotation scope, and the variable reaches each app only through the infra delivery.

### Existing capabilities

- `src/django_core_micha/assistant/masking_detector.py` holds the bounded client: URL and credential validation, no redirects, no proxy, size limits and payload-free errors.
- The detector side is already built and tested synthetically (WM-INF-190): `detector_http.py` records success for exactly one `X-Detector-Challenge` header on an authenticated `ok` inference, and `rotation_confirmation.py` matches the challenge to the pending generation and deadline.

### Risks

- A confirmation that leaks into logs, or runs in a management command, would expose the challenge or prove the wrong process.
- A confirmation that blocks process start or masking would degrade every protected app while a rotation is pending.
- Several workers each confirming is harmless, because the detector consumes the evidence at most once. The tests must still show a bounded number of requests per process.

### Required tests to write

- Against a local fake detector:
  - with the setting present, a serving process sends exactly one confirmation request with the configured credential, one `X-Detector-Challenge` header and the fixed synthetic body, then stops after success;
  - with the setting absent, there is no confirmation request and ordinary requests are byte-identical to today.
- An invalid challenge (non-ASCII, too long, containing a newline) is refused and never sent. A failing or timing-out detector leads to bounded retries without exceptions escaping, and ordinary masking still works.
- Ordinary detection requests never carry the header. No confirmation runs during a management command.
- Captured logs and exception text contain neither the challenge, the credential nor the synthetic text.

## B. Implementation map

- Detector client: `src/django_core_micha/assistant/masking_detector.py` (`MaskingDetector._detect`, request headers ~56-57, validation ~44-46).
- Caller of the client: `src/django_core_micha/assistant/masking.py:81`.
- App startup seam: `src/django_core_micha/assistant/apps.py:9` (`ready`).
- Existing client tests: `tests/test_assistant_masking.py:93-125` (detector settings and timeout cases).
- Detector contract, read only: `webapp-management/ansible/roles/pii_detector/files/detector_http.py:208-210` (header handling), `webapp-management/ansible/roles/pii_detector/files/rotation_confirmation.py:58-84`, `webapp-management/docs/pii-detector-staging.md` (rotation section).
- Docs and release: `docs/design/assistant-masking.md` (configuration ~24, detector API ~32-46), `CHANGELOG.md`, `pyproject.toml`.
- Environment: PostgreSQL test database from `compose.test-db.yml`; the implementer does not start it. No network access beyond a local fake detector in tests.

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

## C. Orchestrator only

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

- Execution, review routing and verification per `orchestrate-codex` for a Tier 3 shared-core change: all lenses including sec_review in round one; the dcm backend gate from Git Bash; minor release.
- Coordinate the variable name and lifecycle with the WM-INF-191 Orchestrator before landing, so that part 2b writes and removes exactly `DCM_ASSISTANT_MASKING_DETECTOR_CHALLENGE`. The live proof on Maana belongs to WM-INF-191 part 2b after Maana pins this release.
- Report back to: `local_5f03072b-01d2-4786-ae3f-608ba9beded0`.

## Gate record

Gate #1 approved by the operator 2026-12-03 ("Runtime file (empfohlen)" in session local_5f03072b): the recommended delivery contract. Rotation `start` writes `DCM_ASSISTANT_MASKING_DETECTOR_CHALLENGE` into the protected runtime file, `finish` and `recover` remove it (infra side owned by WM-INF-191 part 2b), and DCM sends one confirmation request per serving process.
