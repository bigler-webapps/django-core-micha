# DCM-CHAT-27 — Apply and acknowledge versioned operator chat routes

## A. Envelope

Tier 3. Target: django-core-micha on main. Shared consumer-side slice of BCO-UI-26, linked to MAANA-AI-3.

A consumer can validate, durably apply and read an optional operator chat route for the enrolled app and environment. Existing v1 policies and clients retain their ordinary policy behaviour. Bigler Consult must be able to distinguish support for the new contract from confirmation that a specific revision was applied.

- Define the additive versioned contract for an optional route identifying an eligible policy source and public model family. Bind processing to the existing enrolled app and environment and the exact transport revision. Keep the ordinary policy separately available. Reject invalid, stale, conflicting or unsupported input without partially replacing the prior effective policy. Support explicit policy updates that remove the route.
- Publish consumer capabilities through the existing authenticated enrollment transport. For a revision carrying the new contract, confirm the exact transport revision and supported contract version only after the full state has been committed and can be read for routing. Preserve legacy transport for ordinary revisions. A retry must not acknowledge a different or partially applied revision. Keep policy values and credentials out of logs.
- Expose a narrow server-side read contract so Maana can make its project-aware decision. DCM owns neither the Operator eligibility decision nor the selection of an app's default. A capability from one process establishes only that process's compatibility; it does not establish that all replicas in an environment can use an enabled override.
- Use a backward-compatible schema change if needed. The release may precede activation. Once an override is active, recover with compatible consumers, or disable the route and verify that the disabled revision is applied across the environment before reintroducing older consumers. The BCO publisher, Maana dispatch, hosted Claude authentication, new credentials and production activation are outside this slice.

Existing capabilities: DCM already validates and persists revisioned managed policy and acknowledges it via the enrolled transport. Reuse the provider/source/family resolver and the existing enrollment context. The shared frontend chat surface retains its existing public model identifiers.

Required tests: round-trip old and new policy including disable and app/environment binding; missing/invalid capabilities and legacy responses; source/family validation and ordinary default isolation; stale/conflicting/composite transport revisions; transactional rollback without acknowledgement, after-commit acknowledgement of the exact revision/version, retry/idempotency and no credential or policy payload in failure logs. Include compatibility assertions with an old consumer or server and the affected policy/authorization tests.

### Shared Assistant dispatch extension (2026-11-30)

Provide an optional server-side route contract for the calling app to supply the route authorized for the current authenticated user and chat context. The actual chat creation/selection and turn path must agree on the authorized route, and the final pre-provider check must independently revalidate eligibility and the current applied policy revision. A route that was required and is missing, stale, invalid, revoked, exhausted or unavailable must fail closed with a stable unavailable result. It must never silently resolve to a paid provider. An absent or inapplicable override retains the existing ordinary-policy behaviour. The app decides Maana-specific roles and project scope. Do not accept route authority from request fields or client selections or alter the existing permission, disclosure, project context, metering or API-only workload boundaries.

Required extension tests: actual shared Assistant creation/turn/provider path with an opt-in fake app; valid authorized route and ordinary opt-out; revoked identity, stale revision, forged selection, unavailable/exhausted override and no paid fallback; final recheck before invocation; regression for chat without the hook and non-chat completions, including summaries where applicable. No hosted account or pilot activation.

### Operator route contract v2 (2026-12-05)

Contract v1 requires the route's source to be the ordinary family row for its provider and family, so it cannot name a separate operator source for a public provider/family that the ordinary policy already serves through another source. Add contract version 2, additive and next to v1: `operator_route` carries `contract_version: 2` and `route` as null or `{source_id, model_id, provider, family}`. The source need not be the ordinary row of that provider/family. It must be a configured, enabled and eligible policy source whose driver matches the provider, and the model must be allowed for that source. The ordinary policy, its default and its family rows stay untouched and separately resolvable. A v1 revision keeps its exact validation and behaviour; the accepted contract set is versioned and an unknown version is rejected as unsupported. The capability header advertises every supported version, a v2 revision is acknowledged only with the v2 version after commit, and `operator_chat_route()` returns the model for v2. Disabling the route by an update with `route: null` works in both versions. The shared Assistant dispatch extension above uses this route. Retain the recovery rule: disable and verify the disabled revision environment-wide before reintroducing consumers that only know v1.

Required additional tests: v2 round trip incl. separate source for an ordinary provider/family, invalid source/model/driver/disabled/ineligible, unknown version, v1 unchanged, header with both versions, acknowledgement of the exact version, ordinary default isolation.

## B. Implementation map

- `src/django_core_micha/ai_policy/policy.py` and `models.py`: validation, persisted policy and revision state.
- `src/django_core_micha/ai_policy/transport.py`: authenticated fetch and acknowledgement.
- `src/django_core_micha/ai_policy/resolver.py`: existing server-side source and family resolution.
- `src/django_core_micha/assistant/turns.py`, `views.py`, and existing Assistant app hooks: chat selection, turn validation and final provider dispatch.
- `src/django_core_micha/assistant/tests/`: existing Assistant routing and access-recheck tests.
- `src/django_core_micha/ai_policy/migrations/`, `tests/test_ai_policy.py`, `tests/test_ai_policy_transport.py`: storage compatibility and existing policy/transport test surfaces.
- `bigler-consult/work-orders/BCO-UI-26.md`, `maana/work-orders/MAANA-AI-3.md`: linked scope and rollout evidence, read-only.
- Environment: DCM backend test scope; BCO and Maana consumer repositories outside writable scope.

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
> change uncommitted in the working tree for the orchestrator's independent review. WRITE the tests
> the `Required tests` section calls for AND **RUN the tests you just wrote** to confirm they execute
> and pass — that is the ONLY test run you do (NOT the app's affected/full suite, NOT any review).
> The orchestrator re-runs the authoritative set + does the independent review after you finish —
> those are the gate; your own run does not count as the gate.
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

## C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

Use the configured Tier 3 implementation and independent reviews and run the affected backend and security checks through the workspace runner. Record the release version, supported capability and acknowledgement contract for both linked Orchestrators. No enabled policy publication in this slice. The MAANA-AI-3 handoff requires this compatible release and its evidence. Retain the existing release and version gates.

## Gate record

Gate #1 approved by the operator 2026-11-30 ("DCM und Maana freigeben" for the linked Tier 3 BCO-UI-26 slices and their rollout order).

Gate #1 extension approved by the operator 2026-11-30 ("Gezielte DCM-Erweiterung freigeben" for the shared Assistant route/dispatch boundary). The previous 3.51.0 release evidence covers the policy contract only. MAANA-AI-3 requires compatible release evidence for this extension.

Operator 2026-12-05: "Ja, freigeben" in this session for the contract change (operator route contract v2, added to Part A) together with the shared Assistant dispatch extension, in response to the finding that contract v1 cannot select separate ordinary and operator sources (BCO-CI-10 UI-26). Release is a new version above current main; the earlier 3.51.0 evidence covers v1 only.

## Completion

- Part B: accurate. The operator clarified that the transport revision is opaque to DCM and the separate masking acknowledgement retains its existing contract.
- Independent OpenAI review rounds 1 and 2 used envelope, regression, duplication, tests and security lenses. The operator explicitly released round 3 on 2026-11-30 after the post-closing delta was refused because round 2 used a full diff rather than an explicit patch. Round 3 used codex/gpt-6.1-terra (envelope, regression, tests, security) and codex/gpt-6-luna (duplication). Findings were sent to the configured fix worker; the remaining old-consumer fixture gap is recorded in `work-orders/carried.md`.
- Backend scope: 2319 passed and 3 skipped on a tree that changed during the run; preliminary only. After the final fixes, `tests.py --repo django-core-micha --scope backend --wo DCM-CHAT-27 --select '-k ai_policy or operator_policy or independent_masking or enrollment or masking'` passed 44 tests. The scope ledger combines results from multiple trees.
- Candidate release: 3.51.0. Wire contract: GET header `X-DCM-Operator-Route-Versions: 1`; versioned policy field `operator_route` contains `contract_version: 1` and `route` as null or `{source_id, provider, family}`. A versioned applied POST carries the exact opaque `revision` and `operator_contract_version: 1`, optionally `masking_revision`. `operator_chat_route()` returns the route, revision and contract version. Publication remains unverified until the release workflow succeeds.

### Extension and contract v2 (2026-12-05)

- Part B: accurate. Contract v2 and the shared Assistant dispatch were implemented fresh from this Envelope; the 2026-11-30 dispatch attempt (rounds 4 to 8, parked under .claude/scratch/DCM-CHAT-27-wip-2026-12-05) is abandoned and not counted.
- Implementation: codex/gpt-6.1-terra (two chunks plus two fix dispatches). Release 3.57.0: v2 route {source_id, model_id, provider, family}, header X-DCM-Operator-Route-Versions: 1,2, v2 acknowledged with operator_contract_version 2 after commit, operator_chat_route() adds model_id; hook DCM_ASSISTANT_OPERATOR_ROUTE(chat, user) -> None or OperatorRouteGrant(revision, required=True); stable result operator_route_unavailable; summaries of a routed chat run on the same route; migration 0018_operator_route_grant (one boolean).
- Orchestrator pass: found and fixed before review that a routed chat's summary used the ordinary source (paid fallback).
- Independent review round 9 (envelope, regression, tests, sec_review on codex/gpt-6.1-terra; duplication on gpt-6-luna): 8 raised after deduplication, 7 accepted and fixed in one fix dispatch (v1 route without model_id, UnboundLocalError in _create_turn with policy disabled, removed an unrequested v2 to v1 replacement block, and four test gaps: unavailable and exhausted without paid fallback, optional grant fallback, credential refresh between rounds, v2 route shape). Rejected: requiring the route's provider and family to exist in the ordinary families, which matches the BCO-CI-10 case of a separate source for an ordinary family. The fix dispatch received no further review (round limit); it is covered by the gate run below. sec_review: no findings.
- Tests: tests.py --repo django-core-micha --scope backend --wo DCM-CHAT-27 --select '-k assistant or turn or completion or summary or migration or policy or operator or masking or enrollment' passed 745 tests, 1 skipped; gate green, 2564 listed. No full suite.
- Compatibility: v1 policies, clients and acknowledgement unchanged; apps without the hook unchanged. Recovery for an active override: publish route null, verify the disabled revision in every replica, then reintroduce v1-only consumers. No hosted account, BCO publisher or activation. Landed as 4bfd847 and ecb165f on main; publish run 47527570502 succeeded and 3.57.0 (wheel and sdist) is listed in the PyPI simple index. MAANA-AI-3 and BCO-UI-26 can rely on 3.57.0 for the route contract and the dispatch hook; consumers still need a pin bump, and activation stays outside this WO. Not covered: end-to-end acknowledgement against a real publisher and environment-wide replica verification.
