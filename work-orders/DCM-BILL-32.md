# DCM-BILL-32 — Built-in masking profiles; app workloads on the central release and `ai_guard`

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Ziel: model calls outside the assistant chat follow the same rules as the chat. These are document extraction, receipt reading and the calls apps make through the workload resolver. Models come only from the central release in the configuration state (DCM-BILL-27), and every call pays through `ai_policy.ai_guard`. The two masking profiles no longer arrive from BCO. They are built into the core, unchanged (operator decision 2026-12-21: masking is declared in app code, mode Standard).
- Expected outcome: on dcm `main`, part of the joint major (no version bump of its own).
  - **Built-in masking profiles:**
    - `baseline` and `context` are constants in the core, identical to the production publication today:
      - `baseline` masks `birth_date`, `iban`, `bank_account_number` and `card_number`, none restorable, name restoration `none`;
      - `context` includes `baseline` and also masks `person_name` (restorable), `address`, `phone` and `email`, name restoration `authorised_names`.
    - Here "`context`" always means the masking profile with the id `context`, which stays. The masking mode named `context` of the assistant is a different thing and goes with DCM-CHAT-47.
    - `get_masking_profile(profile_id)` keeps its signature and `MaskingProfile` its fields. It returns these profiles whether or not a policy is configured, and `None` for any other id.
    - Both built-in profiles carry `revision` 1 and `version` 1, which satisfy the positive-integer check of `assistant/disclosure.py:94`.
    - **Name restoration of existing chats.** Stored turns carry the `profile_revision` and `profile_version` of the BCO publication they were made under; production's values are not known here and may be above 1. `assistant/protected_delivery.py:118` therefore compares only the profile id and the profile's restorable `person_name`, no longer revision and version, so names in existing chats are still restored. All other conditions of that line (category, release, source version) stay.
    - Removed: receiving, validating and storing a masking publication (`apply_masking`, `validate_masking`, the model `AIMaskingPolicy` and its table, forward-only), the masking part of the policy application and of the enrollment transport (`masking_revision`).
  - **Workload resolution:**
    - `resolve_workload` chooses among the released models of the stored state, the same for every app and group. The provider account comes from the state's `providers` for the model's family; the credential comes from `source_config` and `credential_setting` (unchanged).
    - A requested model or effort that is not released is refused before any provider call. Without a request the state's `default_model` is used with its `default_effort`; a requested effort is used only if released for that model.
    - The `rows` parameter and every app or core catalogue setting feeding it are removed, among them `DCM_RECEIPTS_AI_POLICY_CATALOGUE`. A removed setting still set produces a system-check error naming it.
    - `DCM_RECEIPTS_DISCLOSED_PROVIDERS` stays. It limits receipt reading to the named provider families, and a released model of another family is not used for receipts.
  - **Every model call of a workload** goes through `ai_guard`. This covers `extraction/service.py`, `receipts/reader.py` and every other caller of `resolve_workload` outside the assistant.
    - `reserve` before the provider call, with one reference per call (for example `extraction:<id>:<n>`) and the workload as `purpose`.
    - Then `settle` with known or estimated usage (`usage_estimated=True`), or `release` only when nothing reached the provider.
    - A denial reaches the caller as its existing error type, carrying the code, without a provider call.
    - `record_ai_call` stays as the cost record.
- Existing capabilities:
  - `ai_policy.ai_guard`, `ai_policy.groups.group_for` and the stored configuration state (DCM-BILL-27);
  - `ai_policy.resolver.source_config` and `credential_setting`;
  - `assistant/masking_selected.py` and the detector, which consume the profiles;
  - creating a removed-settings check (DCM-BILL-27 owns it).

## Scope + non-goals
- In scope:
  - `ai_policy/masking.py`, `ai_policy/models.py`, `ai_policy/policy.py` and `ai_policy/transport.py`, for the masking part only;
  - `ai_policy/resolver.py`, `extraction/service.py`, `receipts/reader.py`;
  - in `assistant/protected_delivery.py`, only the profile comparison of the name restoration;
  - the forward-only migration dropping the masking table;
  - adding its removed settings to the central removed-settings check that DCM-BILL-27 creates in `ai_policy`;
  - the tests of these modules;
  - the design docs that describe a BCO-delivered masking publication.
- Decided:
  - **Rollback stance:** forward-only (recover with compatible code); operator decision 2026-12-21 for the joint major.
  - **Masking content:** the built-in profiles are exactly the production publication of 2026-12-21. Changing what is masked is not part of this WO.
  - **No new public helper.** Apps use `resolve_workload` and `ai_guard` as the core's own workloads do.
- Explicit non-goals / do-not-touch:
  - the assistant (`assistant/`), including `completion.py`, `disclosure.py` and the rest of `protected_delivery.py`. These are DCM-BILL-31 and DCM-CHAT-47. Both keep calling `get_masking_profile`, and DCM-BILL-31 adapts `completion.py` to the resolver without `rows`;
  - the configuration sync and `ai_guard` themselves (DCM-BILL-27);
  - the consuming apps, which adapt in their own adoption WOs;
  - the BCO side (BCO-AI-21 removes the masking stream);
  - any version bump.
- Carried: none

## Tier · precondition / gate
- Tier: 3 (data exposure: the source of the masking profiles changes and the name restoration check is narrowed to the profile id; AI billing of every app's workloads).
- Sensitive surface approved with Gate #1: name restoration in existing chats no longer depends on the stored profile revision and version.
- Effort: 6/10.
- Precondition: DCM-BILL-27 has landed on `main`. DCM-BILL-31 lands after this WO and adapts `completion.py`.

## Risks
- **Unmasked text.** A path that read `None` from `get_masking_profile` because no policy was configured now receives a profile. A caller that treated `None` as "no masking needed" must keep masking; a caller that cannot mask must refuse, never send unmasked text.
- **Receipt reading on a different family.** A receipt read through a family outside `DCM_RECEIPTS_DISCLOSED_PROVIDERS` would disclose a document to a provider the app does not allow.
- **Double billing or lost billing.** A retry that reuses no reference, or a failure path that releases after the provider answered, misstates usage.

## Required evidence
- `get_masking_profile("baseline")` and `("context")` return the listed types, restorable flags and detector requirement, both with no policy configured and with one; any other id returns `None`. The existing masking and disclosure suites stay green.
- The migration applies on a database holding an `AIMaskingPolicy` row, and no code reads the table afterwards.
- Name restoration: a turn stored under a publication with `profile_revision` 3 and `profile_version` 2 still shows the authorised name; a turn whose receipt names another profile id, or whose release is withdrawn, still shows the placeholder.
- `resolve_workload`, one test per case:
  - a released model and effort are chosen;
  - an unreleased model or effort is refused before any provider call;
  - without a request the default model and default effort are used;
  - the provider account comes from `providers`.
- Receipt reading uses only families in `DCM_RECEIPTS_DISCLOSED_PROVIDERS`; one test with a released model of another family.
- Extraction and receipt reading, one test each:
  - a successful call shows one `reserve` and one `settle` per call reference;
  - a denial makes no provider call and returns the code;
  - a failure before the provider call releases the reservation;
  - a failure after it settles with estimated usage.
- A still-set `DCM_RECEIPTS_AI_POLICY_CATALOGUE` produces the system-check error.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- Masking publication to replace: `src/django_core_micha/ai_policy/masking.py:15` (`MaskingProfile`), `:23` (`validate_masking`), `:55` (`apply_masking`), `:79` (`get_masking_profile`)
- Masking table: `src/django_core_micha/ai_policy/models.py:29` (`AIMaskingPolicy`); policy application `src/django_core_micha/ai_policy/policy.py:337`-`:358`; transport `src/django_core_micha/ai_policy/transport.py:82`-`:88`
- Production profile content (source of the constants): `bigler-consult/backend/ai_providers/catalogues/production.json`, key `masking`
- Profile consumers: `src/django_core_micha/assistant/disclosure.py:90` (unchanged), `src/django_core_micha/assistant/protected_delivery.py:118` (profile comparison only)
- Resolver: `src/django_core_micha/ai_policy/resolver.py:186` (`local_rows`), `:264` (`resolve_workload`), `:46` (`source_config`), `:53` (`credential_setting`)
- Extraction: `src/django_core_micha/extraction/service.py:31`-`:35` (`record_ai_call`), `:70`-`:95` (workload selection)
- Receipts: `src/django_core_micha/receipts/reader.py:20`-`:37` (`_managed_workload`, `DCM_RECEIPTS_DISCLOSED_PROVIDERS`, `DCM_RECEIPTS_AI_POLICY_CATALOGUE`)
- Guard and state: `src/django_core_micha/billing/` (`ai_guard`, groups) and the stored state from DCM-BILL-27
- Environment: PostgreSQL; consuming apps pin dcm and adopt the major in their own WOs.

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Use the configured `implementation` entry and the dispatch procedure in `orchestrate-codex/references/phase-dispatch.md`; fallback follows its "Implementation fallback" section. Dispatch only through `run-worker.py --wo DCM-BILL-32 --repo django-core-micha`. Check the precondition (DCM-BILL-27 on `main`) first.

Launch evidence: <fill per the shared adapter>.

## Review routing

Tier 3: general lenses and `sec_review`, concurrently. `sec_review` checks the masking risk above in every caller of `get_masking_profile`.

## Verification

Run `tests.py --wo DCM-BILL-32 --select` once after the last fix; shared core: `--full shared-core` before landing.

## Register + commit

Register through `wo.py`; commit and push to `main` without a version bump.

## Gate record

Gate #1 approved by the operator 2026-12-21 (BCO Expertenchat, answer "Gate #1 freigeben" for the whole billing package; removals, schema drops, the masking id check and the write gate as named in the Envelope)

## Completion
