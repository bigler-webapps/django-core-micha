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

- Operator rule 2026-12-19 (precedes Part A item 4): no version bump, no release heading; the CHANGELOG entry sits under `## Unreleased`; the register goes to `in-review`. The patch release is collected into a later batch.
- Implemented: claude/sonnet (writer, L3) with a fix round (L2); the Orchestrator (claude/claude-sonnet-5-5) restored the old `sanitize_filename` ordering in `safe_file.py` and made two small post-review edits (see below).
- S302: `extension_for_detected_type` in `validators/upload.py` (canonical extension from `filetype`), applied in `SafeFileField.pre_save` before the file is committed to storage; forward only. The `sanitize_filename` step after `FileField.pre_save` is dead code (the file is committed by then); the worker briefly activated it, which would have changed every consumer's stored names, so it was kept as it was (carried row).
- S282: `delete_message_attachments` (rows in the transaction, blobs and thumbnails on commit, no storage name in logs); the serializer returns no attachments for a deleted message; the download view answers 404.
- S435 dcm part: `write_env_file` creates a temp file next to the target with `O_EXCL` and mode 0600 and swaps it in with `os.replace`.
- Review: round 1 raised 8, round 2 (closing) raised 6, no blocker; `requirements` raised the missing version bump twice (rejected: operator rule). Accepted fixes: logging of storage names, early return without attachments, tests for thumbnail-less attachments, a failing blob delete, mechanics of the 0600 creation, `SafeImageField`, undetectable content, committed files. Carried: 4 rows in `work-orders/carried.md` (orphaned blob after a failed storage delete is the only defect) plus one pre-existing note on the dead sanitize step.
- Self-check of the two edits after round 2 (logger.error with the exception class instead of logger.exception; FlakyStorage text embeds the name; new committed-file test): small, inside reviewed findings; affected set 203 green, 0 red.
- Tests: `tests.py --wo DCM-SEC-15 --select ...` with `PYTHONPATH=<webapps>/django-core-micha/src`: 203 listed, 203 green (the POSIX-only mode assertions skip on this Windows host; the mechanics are pinned platform-independently by spying `os.open`/`os.replace`).
- Consumer check (Part C): no consumer restores a soft-deleted message (no backend path sets `deleted_at` back to null; the `Chat.restore` string in `ui-core-micha` is an unused translation entry). Code reading the stored extension: hram `news` maps `.jpg/.jpeg/.png/.webp` to a content type (compatible with the canonical `.jpg`); hram `scenario` and `population_grid` accept `.tif/.tiff` (canonical `.tif`); maana `qda` reads the client name for transcription, not the stored name; jg-ferien `SafeImageField` uses go through Django URLs, no extension dependence found. Existing stored files are not renamed.
- Part B: accurate.
