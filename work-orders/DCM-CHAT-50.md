# DCM-CHAT-50 — Dictation in the shared chat: turn a short recording into text

WO-Format: 2

# A. Envelope — authored by the Expertenchat

## Goal & expected outcome
- Ziel: an app with the shared chat can offer dictation: the person speaks, the server returns the text, and the person decides what to send.
- Expected outcome:
  1. **Off by default.** An app switches dictation on with one setting that names the provider and the setting holding its key. Without it nothing changes, in answers or behaviour. A wrong or incomplete setting fails a system check at the start.
  2. **The app learns whether dictation is on offer.** `GET /assistant/status/` carries `dictation: {"available": bool, "provider": "elevenlabs", "max_seconds": 60}` when the app has switched it on, otherwise the key is absent. `available` is true only when the central configuration is served and prices the speech route, the key is present and the server can measure recordings.
  3. **One call per recording.** `POST /assistant/chats/{chat_id}/dictation/`, multipart with the one field `audio`, answers `200 {"text": "..."}`. It is allowed for exactly the people who may send a message in this chat: signed in, owner, access to the scope, chat not archived. Everybody else gets what the other chat routes answer (404, or 409 `archived`).
  4. **Limits hold on the server.** At most 60 seconds (2 seconds of tolerance for the recorder) and 4 MiB. The server measures the length from the recording itself, never from what the client or the file header claims. Recordings of current Chrome, Edge, Firefox and Safari, on desktop and phone, are accepted; anything else is refused before the provider is called.
  5. **ElevenLabs gets the recording and nothing else.** No chat, project, name or user identifier goes along. The language is detected by the provider. The answer is plain text without speaker labels, times or descriptions of sounds.
  6. **It is billed like every AI call.** `ai_guard` reserves the measured length on the route `elevenlabs` with the purpose `dictation` and the project of the chat as payer, before the call. After the call it is settled once, or released when nothing reached the provider. Paying people pay tokens, others count against their monthly limit.
  7. **One recording, one provider call.** No automatic retry, also not after a timeout. A timeout after sending is settled with the measured length as an estimate.
  8. **Nothing stays.** The recording and the text are in no table, log, trace, error report or audit entry, and no temporary file survives success, failure or an aborted request. Dictation creates no turn and does not change the chat.
  9. **Clear refusals**, as `{"code", "error"}` like the other routes: `dictation_unavailable`, `unsupported_audio`, `audio_too_long`, `audio_too_large`, `no_speech`, `dictation_failed`, `dictation_timeout`, a throttled request (429), and the codes of the guard unchanged (`monthly_cap_reached`, `insufficient_tokens`, `not_served`, `unpriced_route`, `project_owner_unavailable`, `accounting_unavailable`). No provider text reaches the client.

## Scope + non-goals
- In scope: the setting with its checks, the status field, the route, the ElevenLabs call, measuring, billing, throttling, tests, `docs/design/assistant-chat.md`, `CHANGELOG.md`, version bump (minor).
- Existing capabilities: chat access, scope rules and payer of a chat; `ai_guard` with prices per audio second. No speech code exists in either core. maana has an ElevenLabs call for interviews (Swahili preset, speakers, word times); it stays where it is and serves as reference for error handling.
- Decided by the operator on 25 December 2026: ElevenLabs for all apps, with the central key of `webapp-management/ai-keys`; who speaks is responsible for what is sent, so dictation is also allowed in apps that mask typed chat messages, and the recording is not masked; dictation costs tokens like any other AI call.
- Decided: the provider's model is a setting with `scribe_v2` as default. The throttle is 120 recordings per hour and person, adjustable by the app through the existing rates.
- Carried: none
- Non-goals: reading answers aloud, live transcription while speaking, a second provider, a record on the server that the notice was confirmed (the notice is part of UCM-CHAT-39), changes to maana's interview transcription, changes to `ai_guard` or to prices, any migration, any new Python dependency.

## Tier · precondition / gate
- Tier: 3 (sends voice recordings to an external provider, new endpoint with permission decision, money). Effort: 5/10.
- Precondition: DCM-AUTH-19 (5.10.0) has landed. No other order blocks it. UCM-CHAT-39 and MAANA-CHAT-23 build on this contract.

## Risks
- Main risk: a recording that is longer than it claims. Browser recordings (WebM) usually carry no length in the header, so reading the header alone lets long recordings through and bills them wrongly. Outcome 4 and T2 cover this.
- A recording or its text ends up in a log, an error report or a leftover file. Outcome 8 and T3.
- Double billing or an unbilled call when the provider answers late, the client disconnects or the provider answers without text. Outcomes 6 and 7, T3.
- The call holds a web worker for some seconds. The timeouts for connecting and answering are bounded so that a hanging provider blocks nobody for longer than 30 seconds.
- Measuring needs ffmpeg in the app's image (maana has it). Without it dictation is reported as unavailable and the system check says why; the app keeps running.
- Rollback: the previous pin, or the setting removed.

## Required evidence
New files under `src/django_core_micha/assistant/tests/`; the provider is always simulated, no test sends anything.
- T1 `test_dictation_access.py`: not signed in, foreign chat, lost scope, archived chat, access withdrawn between check and call; switched off (no key in the status answer, route answers `dictation_unavailable`); each condition of `available`; the system checks; throttle.
- T2 `test_dictation_audio.py`: accepted recordings of the browsers named in outcome 4 (small synthetic files, WebM without length in the header included); too long although the header claims less; too large; no audio, disguised or broken file; no provider call for any refused recording.
- T3 `test_dictation_call.py`: exactly the recording and the recognition parameters go out; plain text comes back; no speech; provider error, timeout before and after sending; one call per request; reserve, settle and release for each case with the project as payer; each guard code; no recording, text or provider answer in logs, tables or leftover files; no turn is created.
- T4: the existing tests of chat access and guard stay green (files in the protocol).
- No V or F row: this order has no screen. The real call to ElevenLabs is evidence of MAANA-CHAT-23.

---

# B. Implementation map — written by the Expertenchat — ADDRESSED TO THE IMPLEMENTER

> Map only: it names where things are, not what to write. The Envelope (Part A) is the specification.

## B. Implementation map

- **Routes and access:** `src/django_core_micha/assistant/urls.py`, `views.py` (`_chat`, `_problem`, `AvailabilityView`, `ChatDetailView` for the archived answer), `access.py`, `hooks.py` (`can_access_scope`).
- **Payer of a chat:** `assistant/chat_billing.py` (`billing_project`), passed as `team`.
- **Guard:** `ai_policy/ai_guard.py` (`reserve` with `max_audio_seconds`, `settle` with `audio_seconds`, `release`, `audio_price_card`, `AIUsageDenied`), `ai_policy/guard_pricing.py`. Holds of speech routes are closed after 24 hours if left open.
- **App configuration:** `ai_policy/app_config.py` (`served`, `prices`); speech routes stand under `prices` only. The route id of ElevenLabs is `elevenlabs`.
- **Settings and checks:** `assistant/apps.py`, `assistant/limits.py`, `ai_policy/checks.py` as example, `settings/settings_base.py:340` (`DEFAULT_THROTTLE_RATES`), `auth/throttles.py`.
- **Logging rules of the chat:** `assistant/tests/test_driver_logging.py`.
- **Reference (read only):** `maana/backend/qda/transcription/providers/elevenlabs.py`, `providers/base.py`, `maana/backend/qda/transcription/service.py:35` and `:49` (ffprobe with restricted input protocols).
- **ElevenLabs API** (docs/api-reference/speech-to-text/convert, read 25 December 2026): `POST https://api.elevenlabs.io/v1/speech-to-text`, header `xi-api-key`, multipart `file` and `model_id`; `language_code` left out means automatic detection; answer fields `text`, `language_code`, `language_probability`, `audio_duration_secs`; `tag_audio_events` and `diarize` are optional; shortest recording 100 ms; `enable_logging=false` is open to enterprise accounts only.
- **Environment:** `requests` is not a dependency of the core; `httpx` comes with the extra `ai`. ffmpeg is not in every app image and may be missing on the CI runner.
- **Documentation:** `docs/design/assistant-chat.md` (App hooks and settings, REST, Usage accounting).

---

# C. Orchestrator only — NOT ADDRESSED TO THE IMPLEMENTER

> **If you are the implementer reading this work order as your own specification: STOP at this line.
> Everything below describes what the Orchestrator does AFTER you finish. You do none of it — no
> reviewers, no verification run, no register edit, no commit.** You ARE the implementation
> instance described below; do NOT launch or dispatch another implementer.

## Execution directive

Follow `orchestrate-codex` and its `references/phase-dispatch.md`.

## Review routing

Tier 3 without frontend: requirements, engineering, tests and `sec_review`, one round.

## Verification

Acceptance protocol `work-orders/DCM-CHAT-50.acceptance.json`. The whole backend suite runs before landing (the release runs it anyway). Test recordings are synthetic; no real voice enters the repository.

## Register + commit

Per `AGENTS.md` → Finalize. The completion report names the published version for UCM-CHAT-39 and MAANA-CHAT-23.

## Gate record

Gate #1 approved by the operator 2026-12-25 (message in the Expertenchat "Spracheingabe für AI-Chats": "Freigeben, bitte an Auth zur Koordination"; covers DCM-CHAT-50, UCM-CHAT-39 and MAANA-CHAT-23, in this order).

## Completion
