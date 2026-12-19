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
