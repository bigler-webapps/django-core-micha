# DCM-RCPT-6 — Read receipts with Claude again, and keep the consent per provider

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Ziel: receipt reading works with the released Claude models, and a receipt goes only to a provider the person has agreed to.
- Expected outcome, part 1 (reading with Claude):
  - **An empty `thinking` is left out.** The Anthropic extraction driver sends the field `thinking` only when the request carries a non-empty value; an empty one is not sent at all, and the model then follows its own default. A non-empty value is passed on unchanged, as today. This helps every caller that passes an empty value, not only the receipt reader. `None` stays refused by `ExtractionRequest`.
  - **More room for the answer.** The default of `DCM_RECEIPTS_MAX_OUTPUT_TOKENS` rises from 4000 to 8000, because thinking counts against the limit. An app that sets the value keeps its own.
  - A reading with OpenAI sends the same request as before, except for the higher limit.
- Expected outcome, part 2 (consent per provider):
  - **What is stored.** A consent records the providers it was given for: the ones the app discloses at that moment (`DCM_RECEIPTS_DISCLOSED_PROVIDERS`; unset means the single `DCM_RECEIPTS_PROVIDER`, as the reader already resolves it). The server decides this; a request cannot name providers.
  - **When it counts.** `has_consent`, the state of the consent route and the check in the reader say yes only if the consent is active and covers every provider the app discloses now. If the app later discloses one more provider, the person is asked again; if it discloses fewer, the consent stays valid. An invalid provider list counts as no consent.
  - **Consents of today.** They carry no provider, so they cover none: everyone is asked once more, in every app. The row with its times stays; nothing is filled in by guess and nothing is deleted.
  - **What the person sees.** The consent switch is off again and a reading answers `consent_required` (403) before the file is read; turning the switch on stores the consent with the providers. Routes, codes and the fields `granted`, `granted_at`, `revoked_at` stay, so ui-core-micha needs no change.
  - `import_consents` accepts the providers the imported consents were given for; without them an imported consent covers none. Its other rules stay (idempotent, never against a later revocation, never lowers a grant).
  - The change of a consent is audited as today, including the providers.
- Existing capabilities: `django_core_micha.receipts` (consent, reader, routes, audit), `django_core_micha.extraction` with both provider drivers, the consent switch of ui-core-micha, which takes its state from the server and shows the provider names the app passes in.

## Scope + non-goals
- In scope: the Anthropic extraction driver, the receipt reader and consent of the core, one additive migration, `docs/design/receipts.md`, the changelog with a note for the apps, the tests named below.
- Decided (operator, 2026-12-25): both parts in one release; the limit of 8000; all existing consents are renewed once.
- **Migration:** additive and nullable, no data change. Older code runs on the new schema; it then ignores the providers.
- The changelog tells the apps: everyone is asked once more for the consent; background reading that depends on it (the mail intake of bigler-consult) pauses until the person agrees again; an app that replaces or seeds consents in tests or imports passes the providers.
- Explicit non-goals / do-not-touch: the assistant and its drivers; the OpenAI driver; the model choice and the price table; the separate consents of bigler-consult for its mailbox and statements; ui-core-micha; the pin bumps of the apps, which follow as their own small steps (spesix, reimbursements) and with BCO-AI-22 (bigler-consult).
- Left out on purpose: the open findings of DCM-BILL-32 on the same reader (legacy branch without a stored state, effort of the default model, the old refusal code in the frontend texts); they are independent of this fault.
- Carried: none

## Tier · precondition / gate
- Tier: 3 (decides whether a person's document may go to a provider).
- Effort: 3/10.
- Precondition: DCM-AUTH-19 and DCM-CHAT-50 are published and the checkout is free.
- Follow-up: the staging check with a real receipt belongs to SPX-AI-5 and RMB-AI-10 (their criterion O1), after both apps took the new version. BCO-AI-22 pins the new version directly.

## Risks
- **The cause is read from the code, not seen live.** The empty value is what the reader sends today; that Claude refuses it follows from the interface description. Leaving the field out is a documented form, so the change is right in either case, but only the staging check proves the reading.
- **Consent too wide.** A consent that counts for a provider the person never agreed to sends a document there. The check is made on the server and fails closed.
- **Migrations of the apps.** `spesix` migration `users.0013` calls `import_consents` with the present code while it depends only on `dcm_receipts.0001`. With nobody to import it must not touch the new column; the core must keep an empty import free of database access.
- **Higher reservation.** The larger limit reserves more of the monthly cap per reading until the call is settled. It is about 0.08 USD at the present price of the default model and is given back when the call is settled.

## Required evidence
- `src/django_core_micha/receipts/tests/test_receipt_claude_request.py` (new): the receipt reader, run through the real Anthropic driver with a fake client, sends no `thinking` for an image and for a PDF upload, `max_tokens` 8000 by default and the app's value when set. The test looks at the fields that reach the client; no existing test does this for the reader.
- `tests/test_extraction.py` (extended): the driver leaves out an empty `thinking` and passes a non-empty one on unchanged; the OpenAI request is unchanged.
- `src/django_core_micha/receipts/tests/test_receipt_consent_providers.py` (new):
  - a consent given while one provider is disclosed does not count once a second is disclosed, and no file is read and no provider called; agreeing again makes it count;
  - fewer disclosed providers keep the consent valid; an invalid list counts as no consent;
  - a row without providers counts as no consent, on the route, in `has_consent` and in the reader;
  - a request body that names providers changes nothing;
  - an import without providers covers none, with providers it covers those, and an empty import makes no database query;
  - the audit record carries the providers.
- The migration applies to a table with rows and leaves them as they are (same new file).
- Existing suites that stay green: `src/django_core_micha/receipts/tests/test_receipts.py`, `test_managed_receipts.py`, `test_receipts_context_currency.py`, `test_receipts_guard.py`, `src/django_core_micha/privacy/tests/test_retention_and_isolation.py`. A test that grants under one provider list and reads under another follows the new rule; none is deleted.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- Anthropic driver: `src/django_core_micha/extraction/drivers/anthropic_driver.py:101`; request type `src/django_core_micha/extraction/types.py:28`
- Reader: `src/django_core_micha/receipts/reader.py:21`-`:38` (disclosed providers), `:41`, `:72` (consent checks), `:91` (request and limit)
- Consent: `src/django_core_micha/receipts/consent.py`, `models.py`, `views.py:25`-`:29`, `audit_config.py`; newest migration `migrations/0001_initial.py`, app label `dcm_receipts`
- Tests: `src/django_core_micha/receipts/tests/`, `tests/test_extraction.py:490` (driver fields with a fake client)
- Docs: `docs/design/receipts.md` (sections App seams, Consent), `CHANGELOG.md`, version in `pyproject.toml`
- Existing capability: the audit log of the core registers the consent model (`django_core_micha.auditlog`)
- Environment: the receipts module is optional; without it there is no table and no route

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Follow `orchestrate-codex` and its `references/phase-dispatch.md`.

## Review routing

Tier 3: requirements, engineering, tests, `sec_review`. No frontend. The security lens gets the risks of Part A.

## Verification

The tests named in Part A, then the whole suite once after the last fix (`tests.py --full shared-core`): the publishing run executes the whole suite. Acceptance protocol `work-orders/DCM-RCPT-6.acceptance.json`.

## Register + commit

Row DCM-RCPT-6. The push to `main` publishes the next minor version (normal flow). Confirm the release on PyPI and name the version in the completion report; the coordinator passes it on to the apps.

## Gate record

Gate #1 approved by the operator 2026-12-25 (coordinator chat local_600ff385-f380-4b2a-bc8d-e8d9e6b98a4e, answer "Ja, freigeben" to the question whether DCM-RCPT-6 may be entered in the core repo, implemented and published as a new minor version once the core is free after DCM-CHAT-50)

## Completion


<!-- acceptance:begin -->
Acceptance (tests, ; derived cause: none)

| ID | Type | Status | Run time | Evidence | Reason |
|---|---|---|---|---|---|
| DCM-RCPT-6-T1 | T | pass | 2026-12-25 14:03 | .claude/scratch/acceptance-DCM-RCPT-6 @8d9e213+33773d1d; scope backend, 4 tests, batched x3; shared batch wall 29.06s; reported test time 23.10s; files/classes: src.django_core_micha.privacy.tests.test_retention_and_isolation 0.20s, src.django_core_micha.receipts.tests.test_managed_receipts 0.99s, src.django_core_micha.receipts.tests.test_receipt_claude_request 16.52s, src.django_core_micha.receipts.tests.test_receipt_consent_providers 2.55s, src.django_core_micha.receipts.tests.test_receipts 1.56s, src.django_core_micha.receipts.tests.test_receipts_context_currency 0.45s, src.django_core_micha.receipts.tests.test_receipts_guard 0.50s, tests.test_extraction 0.33s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-RCPT-6-T2 | T | pass | 2026-12-25 14:03 | .claude/scratch/acceptance-DCM-RCPT-6 @8d9e213+33773d1d; scope backend, 32 tests, batched x3; shared batch wall 29.06s; reported test time 23.10s; files/classes: src.django_core_micha.privacy.tests.test_retention_and_isolation 0.20s, src.django_core_micha.receipts.tests.test_managed_receipts 0.99s, src.django_core_micha.receipts.tests.test_receipt_claude_request 16.52s, src.django_core_micha.receipts.tests.test_receipt_consent_providers 2.55s, src.django_core_micha.receipts.tests.test_receipts 1.56s, src.django_core_micha.receipts.tests.test_receipts_context_currency 0.45s, src.django_core_micha.receipts.tests.test_receipts_guard 0.50s, tests.test_extraction 0.33s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
| DCM-RCPT-6-T3 | T | pass | 2026-12-25 14:03 | .claude/scratch/acceptance-DCM-RCPT-6 @8d9e213+33773d1d; scope backend, 197 tests, batched x3; shared batch wall 29.06s; reported test time 23.10s; files/classes: src.django_core_micha.privacy.tests.test_retention_and_isolation 0.20s, src.django_core_micha.receipts.tests.test_managed_receipts 0.99s, src.django_core_micha.receipts.tests.test_receipt_claude_request 16.52s, src.django_core_micha.receipts.tests.test_receipt_consent_providers 2.55s, src.django_core_micha.receipts.tests.test_receipts 1.56s, src.django_core_micha.receipts.tests.test_receipts_context_currency 0.45s, src.django_core_micha.receipts.tests.test_receipts_guard 0.50s, tests.test_extraction 0.33s; startup is included in wall time and cannot be isolated; test times may overlap or exclude setup |  |
<!-- acceptance:end -->

<!-- closeout:begin -->
Close-out (generated by closeout_render.py from records; edit only outside these markers)

- Tier: 3
- Tests: gate backend: GREEN listed 4644 green 4637 red 0 flaky-known 0 (source: .claude/scratch/test-gate/django-core-micha/DCM-RCPT-6/backend.json)
- Acceptance: 3 pass, 0 fail, 0 unclear (source: django-core-micha/work-orders/DCM-RCPT-6.md, acceptance block)
- Review: agy/gemini-helium-medium, agy/gemini-helium-high, claude/haiku · lenses: requirements, engineering, tests, sec_review · 27 raised · 23 accepted · worst accepted: defect (source: .claude/scratch/review-quality/ledger.jsonl, .claude/scratch/review-DCM-RCPT-6-r1/collected.json, .claude/scratch/review-DCM-RCPT-6-r1-patch-delta/collected.json)
- Findings not accepted: d5ff788b none-for-rejected incorrect; dde152cd none-for-rejected by_design; ad173bec none-for-rejected other; ba168c9f none-for-rejected other. d5ff788b: the driver imports the SDK inside `extract`, so the fake module of the test takes effect. dde152cd: pinning the files beta is what shows the upload path. ad173bec: splitting a parametrized test is cosmetic. ba168c9f: the OpenAI request shape is pinned by the existing field-mapping test. A further requirements note (no test run attached to the review input) is answered by the runs above. Deduplicated across lenses: 20 raised, 15 accepted, 7 of them defects, all fixed; the generated counts include duplicate reports. Second review of the fixes: no findings.
- Carried: opened none; resolved none (source: django-core-micha/work-orders/carried.md)
- Runtime/model: agy/gemini-helium-medium, agy/gemini-helium-high, claude/haiku
- Part B: accurate
- Beyond Part A, from the review: granting while the disclosed list is invalid stores nothing; a reader without policy refuses a provider that is not disclosed; `import_consents` raises `ValueError` for anything but known provider names.
- Lessons learned: a setting that starts to decide consent has to be checked on every dispatch path, including the one without policy. For the app pins: `spesix` `users.0013` calls `import_consents` while depending only on `dcm_receipts.0001`; it is on `spesix` `main`, but a database where it is still unapplied and that has consenting profiles would need `dcm_receipts.0002` first.
<!-- closeout:end -->