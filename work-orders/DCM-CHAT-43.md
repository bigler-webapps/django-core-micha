# DCM-CHAT-43 — Shared API default for managed document extraction

## A. Envelope

### Goal and expected outcome

Restore receipt and bank statement extraction for a consumer that receives an Access v1 or v2 policy and has no project-based assistant or billing installation. DCM 3.72.0 refuses every legacy resolver candidate when access is present. BCO-AI-13 reproduced this after a real policy round trip. The only acceptable extraction route is the API default explicitly shared by User, Privileged and Operator.

## Scope + non-goals

- Target django-core-micha on main. A trusted server setting opts the consumer into this narrowly scoped extraction contract. It defaults off. No decision comes from a client, role claim, request parameter or model. Legacy policies without access keep their existing behaviour.
- For an opted-in extraction workload require the same source and model as the explicit standard in all three groups and in the top-level policy, with matching provider, family, driver, supported effort and extraction capability. Every group and the app must allow it. An identical model on a different source is different. A computed intersection alone cannot select the default. Only the existing OpenAI or Anthropic API drivers qualify. An explicit selector can only narrow this choice.
- Reject disagreement, unsupported or malformed access, an unavailable or undisclosed route, a stale or conflicting route at final selection and any selection outside the common default before provider dispatch. Never use a subscription, switch funding, try another API, widen a group or expose private route details. Preserve current eligibility, consent, disclosure, release checks, cost controls and credential isolation. No document or credential in diagnostics.
- The same rule governs direct extraction and the shared receipt reader. Enforce it against the current policy at dispatch. No new extraction masking, assistant readiness, exemption, permission grant or change to chat, completion, MCP, execution, billing, schema, dependencies or the policy wire format. No consumer edits, provider calls, production access or UI work.
- Release one compatible minor, 3.73.0, for the new opt-in if the base remains 3.72.0. Include changelog and documented scope. No major or intermediate package. Hold release on a changed baseline for coordination.
- Carried: none

## Tier and prerequisites

Tier 3 · Effort 6/10 · Shared core and provider access. Requires the published DCM 3.72.0 Access contract from DCM-CHAT-38 and DCM-CHAT-39. BCO-AI-13 owns consumer adoption after exact package verification.

**Existing capabilities.** The shared capability register lists managed policy, extraction and receipt reading. DCM owns authenticated policy validation and provider selection. UCM only captures receipt input. BCO supplies the legacy intersection and explicit group defaults.

## Risks

A permissive fallback could send private documents to another source. Matching only model names, or using an arbitrary common route when defaults differ, violates the operator decision. Preserve the existing refusal for unconfigured consumers and other workloads. Existing consumers can retain 3.72.0.

## Required evidence

- DCM-CHAT-43-T1 (backend) — Extend synthetic resolver and managed receipt tests using real validated v1 and v2 policy input. Cover identical defaults for both allowed drivers, an explicit matching selection and a receipt dispatch with a fake provider. Refuse a different group default even with a common intersection, identical model on another source, missing group permission, mismatched family, absent extraction capability, unsupported effort, stale selection, absent credential, unavailable or undisclosed provider and CLI. Prove zero provider calls on refusals. Include disabled opt-in, unchanged legacy policy, existing managed chat and completion denial on the unbound path, and no need for assistant or billing installation. Verify the existing receipt consent and cost boundaries. Use no real data.
- Release evidence in Completion — verify the version, published wheel and source archive, and clean installation from PyPI. Report the exact version to BCO-AI-13 before its pin changes.

## B. Implementation map

- Managed access and family validation in `src/django_core_micha/ai_policy/access.py` and `src/django_core_micha/ai_policy/policy.py`.
- Direct and group selection in `src/django_core_micha/ai_policy/resolver.py` and `src/django_core_micha/ai_policy/group_selection.py`.
- Shared reading in `src/django_core_micha/receipts/reader.py`. Existing contract in `docs/design/assistant-chat.md`.
- Tests in `tests/test_ai_policy.py`, `src/django_core_micha/receipts/tests/test_managed_receipts.py` and `src/django_core_micha/assistant/tests/test_managed_policy.py`.
- Backend scope with synthetic providers. Release metadata in `pyproject.toml` and `CHANGELOG.md`.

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

Follow orchestrate-codex for a Tier 3 shared-core change including security review. The Orchestrator owns the contract documentation, release metadata, version check, full shared-core gate, publication and verification. Check the complete outgoing release diff. Keep BCO changes separate.

## Gate record

Gate #1 approved by the operator 2026-12-14 (BCO coordination chat 01a27611-4c49-7390-baa4-22ba243ca1c5, reply to call_70ceb00087b4458292964366e71872a3). Scope 0afd0f7 including the trusted opt-in and verified 3.73.0 release. Use a fresh Codex Orchestrator on GPT-6.3 Astra low.

2026-12-14 — BCO coordination chat 01a27611-4c49-7390-baa4-22ba243ca1c5, reply to call_36d8bd22d1624b1b8c8c09b4cdc86161. The operator selected one shared API default with refusal on conflict and authorized preparation of this correction and the BCO-AI-13 amendment. Gate #1 pending.

## Completion


<!-- acceptance:begin -->
Acceptance (local-stack, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| DCM-CHAT-43-T1 | T | pass | 2026-12-14 21:49 | .claude/scratch/acceptance-DCM-CHAT-43 @c398570+581b19dc; scope backend, 90 tests; wall 10.32s; reported test time 7.92s; files/classes: tests.test_ai_policy 7.92s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup; wall 19.80s; reported test time 7.17s; files/classes: src.django_core_micha.receipts.tests.test_managed_receipts 7.17s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup; wall 32.71s; reported test time 10.17s; files/classes: src.django_core_micha.assistant.tests.test_managed_policy 10.17s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
<!-- acceptance:end -->
Part B: errors: the implementer identified the direct dispatch boundary in `src/django_core_micha/extraction/service.py`, omitted from the map. Part A already requires this check. Existing assistant tests cover the unchanged project path.

Confirmed main 53deeb6 and PyPI 3.72.0. Only WO records changed since 516c67f. The trusted Django option is `DCM_AI_POLICY_SHARED_EXTRACTION_DEFAULT = True`. Off by default. No consumer changes.

Implementation via run-worker.py on Codex/gpt-6.1-terra. The first medium brief omitted Part A. The corrected medium dispatch identified the missing map entry. Neither wrote source. High effort with the corrected map produced the implementation and partial tests. The initial receipt fixture needed the accounting adapter. The first targeted tests.py run passed 42 cases. One high fix_blocker dispatch per round completed the tests and dispatch checks. Claude writing routes skipped for unverified hooks. No runtime fallback. The closing worker's test setup collided with the active PostgreSQL suite and could not drop its database. Only sequential Orchestrator evidence counts.

Independent Codex reviews via review-lenses.py rounds 1 and 2. Envelope, regression, tests and sec_review used gpt-6.1-terra, duplication used gpt-6-luna. Round 1 raised six findings, five accepted including overlapping group-test coverage. Added refusal, selector, stale selection and budget assertions. The cited stable-family regression fixture has no Access. Refusing an unbound Access route without opt-in is required. Self-check identified a policy change between reads. Check the candidate snapshot and revalidate after reservation, releasing on refusal.

Round 2 raised four findings. Fixed both blockers (missing policy with empty or unknown source, Access appearing during admission) and the group effort test gap. The masking suggestion is outside Part A. Assistant masking does not govern receipt or statement processing. No extraction masking was added. No open accepted findings. Round 2 patch delta 702d0c7d, regression and sec_review on Codex/gpt-6.1-terra, both clear. Checked the final selection for eligibility, consent, disclosure, source and credential binding, budget release and safe failure. No provider fallback, policy format, dependency, schema or app change.

The corrected source exposed five cache pricing cases enabling policy without providing one. Codex/gpt-6.1-terra high supplied a synthetic legacy policy in tests/test_extraction_cache_safety.py without changing costs or assertions. Restored the original missing-policy node with all three sources in a loop. Delta attempt 2 (9f858073) covered the corrected tests and both blocker fixes. Regression and security independently clear, verified against the working tree. Main advanced to c398570 with unrelated WO records only. Rechecked PyPI and HEAD at 3.72.0.

With the DCM test venv first on PATH and --repo django-core-micha --wo DCM-CHAT-43, tests.py --scope backend --full shared-core then tests.py --scope backend --select tests/test_extraction_cache_safety.py --select tests/test_ai_policy.py gave a GREEN gate after the two-file rerun. 3626 historical units including three skips, 3546 from 53deeb6+98c5a205 and 80 from c398570+581b19dc, zero red or missing. acceptance.py --ids DCM-CHAT-43-T1 passed 90 tests on the latter tree. Synthetic provider boundaries only.

### Release verification

Published django-core-micha 3.73.0 from d70d30011df1ad6150a503ee08e94e61d117d3f8 on main, register head 2eb8f782f7f526e6b8e5bede140c4db796acf50f. [Publish workflow 49389536032](https://github.com/bigler-webapps/django-core-micha/actions/runs/49389536032) passed. The existing publishing configuration skipped attestations. Verified both non-yanked PyPI distributions, package metadata, SHA-256 and all 658 tracked Python files against the release commit in each archive.

- django_core_micha-3.73.0-py3-none-any.whl 55df31f29fe227189dc3c26ff68ba995788a802e4a04b93fc06eea1840474416
- django_core_micha-3.73.0.tar.gz 9a11edde20c704723bfeeb6fc6998ad23b2a5a451195d1a894927158779deb28

After initial PyPI index propagation, verified a fresh Python 3.14.4 venv with python -I -m pip --isolated install -q --disable-pip-version-check --no-cache-dir --index-url https://pypi.org/simple --report report.json django-core-micha==3.73.0. The report matched the published wheel hash. Installed metadata reported 3.73.0 and python -I -m pip --isolated check reported no broken requirements.

Self-check limited to release evidence and the register after the reviewed release. BCO-AI-13 owns the consumer pin and trusted setting. No activation or promotion.
