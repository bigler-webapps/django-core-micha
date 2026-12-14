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

Pending.
