# DCM-PRIV-16 — A text is searched for personal data once, and simultaneous questions wait instead of failing

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Goal: masking no longer makes a chat slow or lets it fail when several people ask at once, with the same protection as today.
- Measured on staging 2026-12-23: the detector needs 0.5 s for 5 characters, 0.65 s for 100 and 2.1 s for 1000, one text at a time. Every new chat searches the same event details again, because the result is kept in the memory of one process under the id of the chat. The detector holds one running and one waiting request and answers every further one with 429 at once; the core turns that into a failed answer.
- Expected outcome:
  - **Searched once**: a text that was searched is not sent to the detector again, for all people, chats and server processes of the app, until the text or the searched types change. The same holds for a part of a longer text that did not change.
  - **What is kept**: a keyed fingerprint of the text and types, and the positions and types found. Never the text, a name or a part of them, also not in a log. Entries expire after 7 days. A new detector model or a new core rule can declare all entries void.
  - **Protection unchanged**: which fields are masked, the replacement of a name per chat and the permission check of every answer stay as they are. A kept result never grants access to anything.
  - **Busy detector**: when the detector answers that it is busy, the core waits and tries again within the existing total limit of 30 seconds. Only then does the answer fail as today. Other refusals still fail at once.
  - **Without the shared cache** (not reachable, broken or altered entry) the text is searched normally; the answer never goes out unsearched.
  - **Landing** without a new version, with a changelog entry under "Unreleased"; the shared version follows with DCM-BILL-42. No migration, no new setting an app has to make.
- Existing capabilities: Django's shared cache on Redis (`CACHES` of the core's base settings), the in-memory cache of `DisclosureSession`, the bounded detector call.

## Scope + non-goals
- In scope: the outcomes above in `django-core-micha`, their tests, the changelog entry.
- Explicit non-goals / do-not-touch: the version in `pyproject.toml`; `maana`; the detector service and its size (Infra; WM-INF-252 covers its limits); the rules of the apps on what is masked; the pin of jg-ferien (its own chat raises it); any promotion.
- Row e61657f5 (DCM-PRIV-10, size limit of a batched text) stays open.
- Carried: none

## Tier · precondition / gate
- Tier: 3 (handling of personal data).
- Effort: 5/10.
- Precondition: DCM-CHAT-49 has landed (same package).

## Risks
- **A wrong hit would let personal data through.** A kept result may only be used for exactly the same text and types. The fingerprint is keyed with a secret of the app, because a short text could otherwise be guessed from it.
- **Stale results after a new detector model.** The entries expire after 7 days, and the core can void them.
- **Longer waiting under load.** Waiting replaces a failure; the total limit stays.

## Required evidence
- DCM-PRIV-16-T1: the same text in another chat, by another person and in another process causes no detector call and the same masking; a changed text, changed types and a changed part cause one; replacement names stay different per chat.
- DCM-PRIV-16-T2: the stored entry holds neither text nor name; an unreachable cache, an altered entry and an entry with positions outside the text lead to a new search.
- DCM-PRIV-16-T3: a busy answer is repeated and then succeeds; a lasting busy answer ends within the total limit as `protected_content_unavailable`; an unavailable detector fails at once. The existing masking tests stay green.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map

- Search in parts and total limit: `src/django_core_micha/assistant/masking.py:16`-`:17` (bounds), `:68` (`_validate_spans`), `:87` (`_detect_spans`)
- Client of the detector: `src/django_core_micha/assistant/masking_detector.py:23`; every failure becomes the same `MaskingError` today, the 429 too
- Joining of the fields into one text: `src/django_core_micha/assistant/masking_selected.py:138`-`:157`
- In-memory cache per chat: `src/django_core_micha/assistant/disclosure.py:88`-`:90`, `:220`-`:243`
- Shared cache: `src/django_core_micha/settings/settings_base.py:200` (Redis, timeouts of 2 s); tests run on `LocMemCache`
- Detector (read only): `webapp-management/ansible/roles/pii_detector/files/detector_process.py:95` (`infer`, one waiter, 4 s), `detector_http.py:192` (429 `busy`, 504 `timeout`, 503 otherwise)
- Callers and tests: `src/django_core_micha/assistant/tests/masking_support.py`, `test_chat_masking_modes.py`, `test_mcp_disclosure.py`, `test_mcp_masking_modes.py`, `test_protected_provider_disclosure.py`; new test `test_masking_reuse.py` in the same folder
- Changelog: `CHANGELOG.md`

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Use the configured `implementation` entry and the dispatch procedure in `orchestrate-codex/references/phase-dispatch.md`; fallback follows its "Implementation fallback" section. Dispatch only through `run-worker.py --wo DCM-PRIV-16 --repo django-core-micha`.

Launch evidence: <fill per the shared adapter>.

## Review routing

Tier 3: general lenses and `sec_review`, concurrently. No frontend in the diff.

## Verification

`tests.py --wo DCM-PRIV-16 --select` once after the last fix; the shared core allows `--full shared-core`. Acceptance through `acceptance.py`.

## Register + commit

- Register through `wo.py`, status `in-review` until the shared release. `pyproject.toml` keeps its version: `publish.yml` uploads only a version higher than the one on PyPI. Push code, tests and changelog, only own files (`work-orders/flakes.jsonl` is foreign), and confirm in the run of `publish.yml` that the upload was skipped.
- No step in `maana`; it follows with DCM-BILL-42.
- The time of a first and a second search of the same synthetic text on staging is read with DCM-BILL-42.

## Gate record

Gate #1 approved by the operator 2026-12-23 (coordination chat "Koordination Umsetzung Aufträge": the operator pasted the table of DCM-CHAT-49, UCM-CHAT-38, UCM-BILL-20 and DCM-PRIV-16 with their start order and asked to coordinate the implementation)

2026-12-23 · Operator · decision "releases erst nach Ende der Reihe" (chat "Core Expert"): code, tests and changelog land on `main` without a new version; one shared version, the pin in `maana` and the staging checks of DCM-CHAT-49, DCM-PRIV-16, DCM-BILL-41 and DCM-BILL-42 follow with DCM-BILL-42. Parts A to C were adapted to this by the coordinating chat before the start.

## Completion
