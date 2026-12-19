# DCM-DX-32 — run-dev: local stack from the develop release image

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Ziel: `run-dev` can start an app's local stack from the backend image that the develop release build published, instead of building from source, so interactive acceptance (webapps WS-GOV-319) and manual checks run on the artifact staging gets, on a stack that is not rebuilt underneath them.
- Background: operator decision 2026-12-19 in the webapps Expertenchat, after consulting the Infra Expertenchat: staging keeps its nightly production restore and gets no agent access; agents check locally, on the release image with synthetic data ("c+" in the Infra answer).
- Expected outcome:
  - An opt-in mode of `run-dev` (for example `--release [<tag>]`) pulls the app's backend image from its GHCR namespace and starts the stack with it; without a tag it takes the image of the newest develop release, with a tag exactly that one. No source mount and no image build in this mode; database, cache and other services as in the normal local stack.
  - The stack uses the local `.env` that `run-dev` already generates; no staging or production value is read or written.
  - The guarded synthetic seed of the app runs after the first start, as in the normal mode; a missing seed is reported, never replaced by any other data.
  - The started mode, image reference and digest are printed once at start, so a caller (WS-GOV-319) can record them.
  - A failed pull (no access, unknown tag, no network) ends with a named reason and starts nothing; it never falls back to a source build silently.
  - The normal source mode is unchanged.
- Existing capabilities: `run_dev.py` (compose handling, readiness wait, optional profiles), the apps' `docker-compose.yml` with `IMAGE_NAME`/`IMAGE_TAG` (e.g. `spesix/docker-compose.yml:3`), `isolated_test_start.py` (image handling of the isolated test instance), `generate_env`.

## Scope + non-goals
- In scope: `src/django_core_micha/scripts/run_dev.py` and helpers it needs, their tests, `CHANGELOG.md`, the `run-dev` usage text; one pilot app's compose or seed only if the mode needs a declared hook there (named in Completion).
- Non-goals: no change to the release build, the launcher, staging or production; no registry credential handling in dcm (the local Docker login is a precondition, not created by the tool); no change to the isolated test mode; no new dependency.
- Carried: none

## Tier · precondition / gate
- Tier 2: an additive opt-in capability of a shared core, released as a minor version; apps adopt it through their normal pin bump. Effort 4/10.
- Precondition: the local Docker can pull `ghcr.io/bigler-webapps/<app>-backend` (existing login); if it cannot, the pilot reports that as a blocker for the operator, the tool still ships with its named failure.

## Risks
- A silent fallback to a source build makes a check believe it ran on the release artifact: the mode fails instead.
- A stale local image is taken for the newest release: the mode resolves and prints the digest it runs.
- Release images carry staging- or production-only configuration that breaks locally: reported with the pilot, not worked around in the image.

## Required evidence
- **DCM-DX-32-T1** · `tests/test_run_dev.py` extended: the mode builds a compose invocation with the image reference and no build or source mount; no tag resolves to the newest develop release; a failed pull starts nothing and names the reason; the source mode's invocation is unchanged.
- Pilot (agent-run, recorded in Completion): one app's stack started in the release-image mode, seeded, healthy, login page reachable; mode, image and digest as printed.

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- `src/django_core_micha/scripts/run_dev.py:690` (`main`, arguments), readiness wait and compose helpers in the same file.
- `src/django_core_micha/scripts/isolated_test_start.py:157` (`consumer_image`) — how the isolated mode names and checks images.
- `src/django_core_micha/scripts/generate_env.py` — local `.env` generation.
- `tests/test_run_dev.py` — existing tests.
- App compose: `spesix/docker-compose.yml:3,72` (`IMAGE_NAME`/`IMAGE_TAG`), `docker-compose.local.yml`.
- Release images and tags: `webapp-management/docs/prebuilt-target-launcher.md` (read only).

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Use the configured `implementation` entry through `run-worker.py --wo DCM-DX-32 --repo django-core-micha`.

## Review routing

Tier 2: general lenses (requirements, engineering, tests) on the corrected diff, once.

## Verification

Scoped tests through `tests.py --wo DCM-DX-32 --select`, then `acceptance.py`; the pilot.

## Register + commit

Register through `wo.py` only. Commit on `main`, minor release. Report back to the webapps Expertenchat that WS-GOV-319 can use the mode.

## Gate record

Gate #1 approved by the operator 2026-12-19 (webapps Expertenchat local_155f2119: "Ja, beide übergeben", together with webapps WS-GOV-319)

## Completion


<!-- acceptance:begin -->
Acceptance (tests, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| DCM-DX-32-T1 | T | pass | 2026-12-19 20:38 | .claude/scratch/acceptance-DCM-DX-32 @1646b1d+31149170; scope test-management-launcher, 77 tests; wall 2.39s; reported test time 0.21s; files/classes: tests.test_run_dev 0.21s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
<!-- acceptance:end -->
<!-- closeout:begin -->
Close-out (generated by closeout_render.py from records; edit only outside these markers)

- Tier: 2
- Tests: gate backend: affected set RED listed 60 green 48 red 12 flaky-known 0 (source: .claude/scratch/test-gate/django-core-micha/DCM-DX-32/backend.json); gate test-management-launcher: affected set GREEN listed 77 green 77 red 0 flaky-known 0 (source: .claude/scratch/test-gate/django-core-micha/DCM-DX-32/test-management-launcher.json)
- Acceptance: 1 pass, 0 fail, 0 unclear (source: django-core-micha/work-orders/DCM-DX-32.md, acceptance block)
- Review: agy/gemini-4-hydrogen-medium · lenses: requirements, engineering, tests · 15 raised · 8 accepted · worst accepted: defect (source: .claude/scratch/review-quality/ledger.jsonl, .claude/scratch/review-DCM-DX-32-r1/collected.json)
- Findings not accepted: 4ef8b4c9 none-for-rejected by_design; f1542367 none-for-rejected other; dd4234d5 none-for-rejected out_of_scope; 34ecf971 none-for-rejected other; b9ea7e49 none-for-rejected other; 00bd3774 none-for-rejected other; 0607e5ba none-for-rejected other. Reasons: 4ef8b4c9 (auto-seed): Part A premise that the normal mode seeds is false, run-dev has no seed step; seeding is an opt-in `--seed COMMAND` (spesix: `seed_e2e`). f1542367 (pilot evidence): not a code defect; the pilot is blocked on the Part A precondition, see below. dd4234d5: run_dev.py size/refactor out of scope. The four tests nits (untested git rev-list/OSError, --env/log-stream paths, UV_FLAGS/COMPOSE_PROFILES asserts, check=False assert) are non-blocking and not pursued.
- Carried: opened none; resolved none (source: django-core-micha/work-orders/carried.md)
- Runtime/model: agy/gemini-4-hydrogen-medium
- Part B: errors: (1) it listed no image tag scheme: release images are tagged with the full commit SHA (`image_tag: github.sha`), there is no moving `develop` tag, so "newest develop release" is resolved from the app repo's `origin/develop` (newest 10 first-parent commits, first one that pulls); (2) the WO assumed the normal mode seeds, it does not; (3) acceptance json used scope `backend` (`pythonpath=.`, imports an installed stale dcm locally); changed to `test-management-launcher` (same test file, `pythonpath=src`), criterion ID unchanged. The `backend` RED line above is that stale-import run, superseded by the GREEN scope. Found by the Orchestrator.
- Pilot (blocked, precondition): `run-dev --release --env --migrate --seed seed_e2e --no-log-stream` in spesix resolved the newest develop SHA and stopped with `no access to the registry (check the local Docker login)`, nothing started, no fallback: the named failure works, the local Docker has no GHCR login. Operator step: `docker login ghcr.io`, then rerun the command above from `spesix` with the dcm source on `PYTHONPATH` (or after the pin bump). Pilot evidence (mode, image, digest, healthy, login page) is still to be recorded.
- Release: pyproject 3.86.0, CHANGELOG heading 3.86.0. Implementer: claude:sonnet (subscription), codex disabled on this machine; two fix passes.
- Lessons learned: pass the registry/tag scheme and the real test scope into Part B for tooling WOs; a seed hook has to exist before a WO can say "as in the normal mode".
<!-- closeout:end -->
