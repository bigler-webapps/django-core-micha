# DCM-SEC-15 — Upload extension from the detected type, soft-deleted attachments gone, generated .env private (S302, S282, S435)

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Goal: close the dcm file and data findings.
- Expected outcome:
  - **S302 (P3).** `SafeFileField`/`SafeImageField` store a file with the extension of its detected type, never the client's extension when the two disagree. A file whose detected type is not allowed is still refused. Today a polyglot keeps a client extension such as `.html`, protected only by the Traefik download headers.
  - **S282 (P4).** Soft-deleting a message removes its attachment rows and blobs, including thumbnails, in the same transaction. The serializer and the download view also refuse attachments of a deleted message.
  - **S435 (Hardening, dcm part).** `scripts/generate_env.py` creates the file with mode 0600, using `os.open` with explicit mode, and writes it atomically. The server-side permissions belong to WM-SEC-66.
- Existing capabilities:
  - `detect_mime` and `validate_upload`;
  - the messaging soft-delete service;
  - the storage backend's delete.

## Background
- Findings S302, S282 and S435 in `webapp-management/SECURITY_FINDINGS.md`, verified on `main` 78c98bb.

## Scope
1. S302: map the detected MIME type to a canonical extension in `pre_save`; tests with a polyglot (PNG bytes named `.html`) and a correct file.
2. S282: delete attachments and blobs on soft delete; refuse attachments of a deleted message in serializer and download; tests.
3. S435: create with mode 0600 and replace atomically; a test on POSIX that the mode is 0600.
4. A patch release with a changelog entry.

## Non-goals / do-not-touch
- Existing stored files are not renamed (forward only).
- No change to the Traefik headers.
- `/srv/apps` permissions and the deploy action (WM-SEC-66).
- No new dependency.

## Tier · precondition / gate
- Tier 3: data exposure (files, deleted messages, secrets on disk).
- Effort: 3/10.
- No precondition.
- Gate #1 approved (Gate record).

## Risks
- **A consumer depends on the original extension:** for example a download name shown to the user. The stored name changes only its extension. The display name stays if the model keeps one; check the consumers' upload fields.
- **Soft delete is used as an undo:** blobs are gone afterwards. Check that no consumer offers a restore.

## Required evidence
- Tests as in Scope items 1 to 3.
- Affected set: `validators`, `fields`, `messaging`, `scripts`.

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

## B. Implementation map
- S302:
  - `src/django_core_micha/validators/upload.py:52-109` (`validate_upload` `:87-109`, `detect_mime` check `:100-109`);
  - `src/django_core_micha/fields/safe_file.py:85-94` (`pre_save`, filename only).
- S282:
  - `src/django_core_micha/messaging/services.py:202-213` (`soft_delete_message`);
  - `messaging/serializers.py:109`;
  - `messaging/views.py:264-276` (`AttachmentDownloadView.get`).
- S435: `src/django_core_micha/scripts/generate_env.py:29-33` (`open(path, "w")` at `:31`).
- Tests under `tests/`; `CHANGELOG.md`, `pyproject.toml`.
- Environment: tests through the Orchestrator's run. Do not open any `.env`.

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Use the configured `implementation` entry and the dispatch procedure in `orchestrate-codex/references/phase-dispatch.md`, through `run-worker.py --wo DCM-SEC-15 --repo django-core-micha`.

Launch evidence: unverified until dispatch.

## Review routing

Tier 3: `reviewer` (requirements, engineering, tests lenses) and `sec_reviewer`, on the corrected diff, once.

## Verification

Scoped tests through `tests.py --wo DCM-SEC-15 --select`, then `acceptance.py`. Before release, check the consumers for a restore of soft-deleted messages and for code that reads the original extension.

## Register + commit

Register through `wo.py` only. Commit on `main`. After the release, the Security chat sets the covered findings to `[p]` (S435 only for its dcm part).

## Gate record


Gate #1 approved by the operator 2026-12-17 (BCO Expertenchat on biglmi, release of security wave 2: "Ich gebe sie frei, du koordinierst DCM"). DCM slot coordinated by the BCO Expertenchat after DCM-BILL-24.
- Operator decision 2026-12-17 in the Security chat: creating the WOs, "Ja, anlegen".
- Rules set by the Security chat without a further operator decision, named for Gate #1:
  - forward only for stored files;
  - soft delete removes blobs.

## Completion
