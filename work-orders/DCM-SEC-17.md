# DCM-SEC-17 — sync-secrets and generate-env read only the own vault and the items the webapp-management list allows (S545, part 2)

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Ziel: `sync-secrets` (push to GitHub Environments and repository secrets) and the local `generate-env` read a Proton entry only when it is in the app's own vault or on the app's list in webapp-management. A write on one app repository can then no longer make these tools pull a platform credential into that repository's GitHub secrets or a local `.env`.
- Finding S545 (webapp-management `SECURITY_FINDINGS.md`, confirmed in the code 2026-12-31 by the Infra Expertenchat): `get_proton_secret` (`src/django_core_micha/scripts/sync_secrets.py:382`) checks only the `proton://` prefix and three path parts; `resolve_source` (`:164-201`) even resolves `{server}` to a server entry. Nothing compares vault or item with the app.
- Operator decisions (2026-12-31, Infra Expertenchat): all three read paths are covered; WM-SEC-87 (webapp-management) owns the list and its read-only query, this WO uses it; an app may read its own vault without a list entry; a list entry is `vault/item`.
- Expected outcome:
  - Before any Proton read, `sync-secrets` and `generate-env` determine the app (the checkout directory name, as `ops_delivery.app_name` does) and its allowed foreign `vault/item` pairs from the webapp-management query of WM-SEC-87, found the same way `ops_delivery.cli_path` finds the delivery CLI.
  - A reference whose vault is not the app's own (case-insensitive name match) and whose `vault/item` is not allowed is not read: the secret counts as unresolved, the run reports the variable, vault and item (never a value), and nothing is pushed for that run. The check applies after `source_template` resolution, including `{target}` and `{server}`.
  - When the query is unavailable (no webapp-management checkout beside the app and no `WEBAPP_MANAGEMENT_DIR`), or it fails, only own-vault references are read; every foreign reference is refused. `dev_default` values and values files are unaffected.
  - The change lands on `main` without a version bump; it ships with the next batched dcm release (operator rule 2026-12-19).
- Existing capabilities: `ops_delivery.app_name`, `ops_delivery.cli_path` and the subprocess pattern of `ops_delivery.managed_environments` (timeout, fixed error codes); `resolve_source`, `resolve_secret_value`, `get_proton_secret` in `sync_secrets.py`; `generate_env.py` reads through `sync_secrets.resolve_secret_value`.

## Scope + non-goals
- In scope: the allow check in front of every Proton read of `sync_secrets.py` (and so of `generate_env.py`), the call of the WM-SEC-87 query, tests.
- Explicit non-goals / do-not-touch: the list itself and the ops delivery (WM-SEC-87); the gate-file protection (WS-GOV-394); a dcm version bump or release; consumer pin bumps; the `values_file`/`yaml` secret sources; any change to which items an app reads.
- Carried: none

## Tier · precondition / gate
- Tier 3: changes secret handling.
- Precondition: WM-SEC-87 landed on webapp-management `main`; its query's invocation and output format are taken from that landing.

## Risks
- A missing webapp-management checkout beside an app turns every foreign read into a refusal for that run (fail closed). On the operator's machines the layout exists; elsewhere the run reports the refused variables.
- The operator's globally installed `sync-secrets` and `generate-env` carry the check only after the next dcm release is installed there; until then S545 stays open for these two paths.

## Required evidence
- T1: tests in `tests/test_sync_secrets.py`: an unlisted foreign item is refused before any `pass-cli` call and its run pushes nothing; the own vault is allowed case-insensitively; a listed item is allowed; a `{server}` or `{target}` template is checked after resolution; with the query missing or failing only own-vault references are read; the report names variable, vault and item and no value.
- T2: tests in `tests/test_generate_env.py`: the local `.env` path refuses an unlisted foreign item and keeps `dev_default` values.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- Proton read: `src/django_core_micha/scripts/sync_secrets.py:382-430` (`get_proton_secret`), its caller at `:526` (`resolve_secret_value`), source resolution `:164-201` (`resolve_source`, `{target}`/`{server}`), dependency check `:376-378`.
- Local path: `src/django_core_micha/scripts/generate_env.py:90-135` (`load_inputs_from_secrets_yaml`, calls `sync_secrets.resolve_secret_value`).
- App and CLI lookup: `src/django_core_micha/scripts/ops_delivery.py:45-60` (`app_name`, `cli_path`), `:71-96` (`managed_environments`, subprocess and error pattern).
- Query contract: webapp-management `ansible/deliver_secrets.py` (the read-only query added by WM-SEC-87; invocation and output per its landed commit, quoted into Part C by the Orchestrator).
- Tests: `tests/test_sync_secrets.py`, `tests/test_sync_secrets_ops_delivery.py`, `tests/test_generate_env.py` (scope `backend` in `project.yaml`).

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Review routing

Tier 3: general lenses (requirements, engineering, tests) and `sec_review`, independent fresh instances. Codex reviewers cannot read the sibling webapp-management repo: quote the WM-SEC-87 query contract into the payload.

## Verification

T1-T2 through `acceptance.py --repo django-core-micha --wo DCM-SEC-17`. Before dispatch, quote the landed WM-SEC-87 query invocation and output format here.

### Query contract (landed in webapp-management `992c6a91`; the WM-SEC-87 Completion does not restate it, taken from the landed code)

- Invocation: `python -I ansible/deliver_secrets.py sources --app <app directory name>`.
- Docstring, quoted: "`sources` prints the foreign `vault/item` pairs the app's `secrets.yaml` may name (`ansible/vars/credential-sources.json` of this checkout), one per line; it reads nothing else. Exit status 0, or 2 with `error: <code>`."
- Success: exit 0; stdout holds zero or more lines `vault/item` (sorted; own-vault pairs omitted; no output for an app without a list entry).
- Failure: exit 2; stdout `error: <code>` (`app_invalid`, `source_list_unreadable`, `unexpected_error`).
- Matching in the ops path (`credential_value.refused_sources`): the own vault is compared case-insensitively with the app name; a foreign pair must equal a printed line exactly.

## Gate record

Gate #1 approved by the operator 2026-12-31 (chat, "Alle drei freigeben", for WM-SEC-87, DCM-SEC-17 and WS-GOV-394)

- Starts after WM-SEC-87 has landed on webapp-management `main`.

## Completion

- Implemented: new module `scripts/proton_access.py` (allow check, query call) in front of every `pass-cli` read of `sync_secrets.py`; a run checks all its GitHub targets before the first push. The check also applies to `provision-app` and `provision-server-access`, which read through `get_proton_secret`.
- Review findings without a ledger id (the `requirements` answer was not parsed): the claimed ops-delivery read path through `resolve_secret_value` is incorrect (ops delivery is webapp-management code with its own check); the claimed lost `dev_default` is incorrect (`generate_env` takes it before any read, T2 covers it); the `{target}` case is covered by the `{server}-{target}` template; the single-target test gap and the misleading refusal text were accepted and fixed.
- Self-check of the fixes (no second review: no blocker, fewer than six accepted defects): the failure reason changes the refusal message only, the check itself is unchanged; three tests added; T1, T2 and the test gate run after the fixes.
- Real query check: the new lookup run against the landed webapp-management query from real app folders answered (hram 9, bigler-consult 7, Gustav 4 pairs).
- Release note: not in any dcm release yet. The release that carries it needs a CHANGELOG entry; `sync-secrets` and `generate-env` then need reinstalling on both PCs, and S545 stays open for them until then.
- Before that release, list gaps outside the app list (for the Infra Expertenchat): `webapp-management` (`cockpit/api-keys-cockpit`), `routine-relay` (`webapp-management/ci-tokens`), `django-core-micha` (`Projekt Webapp-Management/CI-Tokens`) would be refused by `sync-secrets`.
- Environment: the repo's `.venv-test` held `django-allauth` 65.18.0, too old for `main` (collection failed); upgraded to 65.23.4.
- Rejected findings: 11a59d60 (no test runs the real `sources` command: tests must not depend on a sibling checkout, covered by the real query check above); 8a9327e2 (a failed query is remembered for the life of one short command-line run, which stops on the first refusal anyway).


<!-- acceptance:begin -->
Acceptance (tests, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| DCM-SEC-17-T1 | T | pass | 2026-12-31 13:04 | .claude/scratch/acceptance-DCM-SEC-17 @cd51c06+6ac34287; scope backend, 126 tests, batched x2; shared batch wall 33.29s; reported test time 27.52s; files/classes: tests.test_generate_env 0.25s, tests.test_sync_secrets 19.00s, tests.test_sync_secrets_ops_delivery 8.27s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-SEC-17-T2 | T | pass | 2026-12-31 13:04 | .claude/scratch/acceptance-DCM-SEC-17 @cd51c06+6ac34287; scope backend, 4 tests, batched x2; shared batch wall 33.29s; reported test time 27.52s; files/classes: tests.test_generate_env 0.25s, tests.test_sync_secrets 19.00s, tests.test_sync_secrets_ops_delivery 8.27s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
<!-- acceptance:end -->

<!-- closeout:begin -->
Close-out (generated by closeout_render.py from records; edit only outside these markers)

- Tier: 3
- Tests: gate backend: affected set GREEN listed 130 green 130 red 0 flaky-known 0 (source: .claude/scratch/test-gate/django-core-micha/DCM-SEC-17/backend.json)
- Acceptance: 2 pass, 0 fail, 0 unclear (source: django-core-micha/work-orders/DCM-SEC-17.md, acceptance block)
- Review: claude/haiku, claude/sonnet · lenses: requirements, engineering, tests, sec_review · 6 raised · 4 accepted · worst accepted: defect (source: .claude/scratch/review-quality/ledger.jsonl, .claude/scratch/review-DCM-SEC-17-r1/collected.json)
- Findings not accepted: 11a59d60 none-for-rejected out_of_scope; 8a9327e2 none-for-rejected by_design [reasons above]
- Carried: opened none; resolved none (source: django-core-micha/work-orders/carried.md)
- Runtime/model: claude/haiku, claude/sonnet
- Part B: accurate
- Lessons learned: "an own vault needs no list entry" does not cover every `secrets.yaml`; non-app repositories also name foreign items and were not in the first list.
<!-- closeout:end -->