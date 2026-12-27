# django-core-micha — Memory

Durable notes that should outlive single sessions. Append only on real discoveries — not session summaries.

## Follow-ups (when triggered)

### Centralize programmatic login (auth/session helper)
Currently `register_confirm` in `auth/views.py` is the only place that does programmatic `auth_login(request, user)` for a freshly created user. Logic is inline:

```python
backends = get_backends()
if backends:
    first = backends[0]
    user_obj.backend = f"{first.__class__.__module__}.{first.__class__.__name__}"
auth_login(request, user_obj)
```

When a second call-site emerges (e.g. MFA recovery completion that creates/promotes a user, or a future signup mode), refactor into a single helper, e.g. `django_core_micha.auth.session.login_user_with_session(request, user)`.

Robustness improvement to ship with the helper: prefer `ModelBackend` (or any subclass like allauth's `AuthenticationBackend`) via `isinstance` instead of blind first-index pick, then fall back to `backends[0]`. This survives apps that re-order `AUTHENTICATION_BACKENDS` for unusual reasons.

**Do not ship as a standalone release.** Bundle with the next auth-touching change to avoid release churn (8 consumer apps would have to bump for an internal refactor without user-visible benefit).

**Origin:** 2.9.2 introduced the dynamic backend lookup as a hotfix to the hardcoded `ModelBackend` from 2.9.1. Both work in practice because all apps inherit the lib's default `AUTHENTICATION_BACKENDS = [ModelBackend, AuthenticationBackend]`. The helper is a future-proofing measure, not a fix.

## Release discipline

Patch-bumps (`X.Y.Z` → `X.Y.Z+1`) are the default for any change. Only minor-bump (`X.Y+1.0`) when there is a genuinely new public-API surface that consumer apps need to adopt. The 2.9.0 incident (broken release auto-propagated via `>=2.9.0` to all apps) led to switching all consumer apps to exact pins (`==X.Y.Z`); rollouts now require an explicit per-app bump PR.

## Isolated-instance relay (DCM-DX-18)

Code that runs inside an isolated app container runs with the dcm version the APP pins, not the host checkout: a new container-side CLI mode breaks every consumer on an older pin. Ship new loops from the host (`python -c`) on top of the container's stable functions (`relay()`), and test them against a stub module that only has the old surface. Run the dcm `backend` scope with `.venv-test/Scripts` first on PATH, otherwise the installed global dcm shadows the checkout. The relay runs with the interpreter of the global `run-dev`, so both global installs (Python313 and Python314) need the new version.

## Deleting an account (DCM-AUTH-19)

Receivers on delete signals also run for cascaded rows. The automatic audit writes an entry whose actor is the person being deleted, and the deletion then fails at commit: keep the deleted account out of the audit context while its rows go (`auditlog/audit_context.py`). Files in storage do not follow a cascade either; queue their removal with `transaction.on_commit`.

## Removing a password (DCM-AUTH-21)

Saving an account with an empty or unusable password removes the password; no receiver restores it (5.12.2). A test that claims a provider sign-in keeps a password must drive the whole callback: `force_auto_connect_on_email_match` called alone never reaches allauth's `wipe_credentials_if_unverified`.

## Dictation and ffmpeg (DCM-CHAT-50)

The dictation code measures recordings with `ffmpeg`/`ffprobe`. Put both on PATH for local test runs; without them the audio tests skip, and GitHub's Ubuntu runner has none, so the release run does not cover them. A recording's length must come from the decoded samples, not from container timestamps (`asetpts=N/SR/TB`, `-flags2 +skip_manual`, `-ignore_editlist 1` for MP4): gaps, edit lists and joined files otherwise shorten the measurement.

## Route tests against the core URLs (DCM-AUTH-25)

`tests/settings.py` sets no `ROOT_URLCONF`, so `pytest.mark.urls` fails at setup; set `settings.ROOT_URLCONF = "tests.urls_social"` in a fixture. There the recovery routes are `/api/support/recovery-requests/`, not `/api/recovery-requests/`.
