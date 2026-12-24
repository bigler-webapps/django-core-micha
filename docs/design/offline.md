# Offline support: the server side (DCM-PWA-1)

`django_core_micha.offline` (since 5.7.0) is the contract that an app and the device side (UCM-PWA-1) build on. It has two parts: it delivers the service worker so that offline saving can be switched on and off from the server, and it applies an action that came from a device exactly once and in the right order. The core contains no word, area or rule of a particular app. Off by default: an app that does not change anything delivers the worker it has today.

## Adopting it

1. Add `django_core_micha.offline` to `INSTALLED_APPS` (it is in `CORE_APPS` of `settings_base`) and run the migration (`django_core_micha_offline.0001`, two new tables; older code runs on the new schema and then does not use them).
2. Include the worker route in the root URLconf **before** the app's catch-all: `path("", include("django_core_micha.offline.urls"))`. Nothing in front of Django may answer `/sw.js`: a `sw.js` in `WHITENOISE_ROOT` or a static rule of a reverse proxy for that path is served first and bypasses the route, its `Cache-Control` and the switch-off.
3. For the actions, call `run_action` from the app's own DRF view (below) and add `cleanup_device_actions` to `SCHEDULED_COMMANDS`.

## The worker

`GET /sw.js` (also `HEAD`) is answered by the core:

| Header | Value |
| --- | --- |
| `Content-Type` | `text/javascript` |
| `Cache-Control` | `no-cache, no-store, must-revalidate` (neither the browser nor Cloudflare keeps a copy) |
| `Service-Worker-Allowed` | `/` |

No sign-in is needed and no cookie is set. The file is read on every request from `STATIC_ROOT` (in local development, when `WHITENOISE_USE_FINDERS` is on, also through the staticfiles finders, which win there). The app's front-end build puts three files into its static root:

| Setting `DCM_OFFLINE_SAVING` | File delivered | Meaning |
| --- | --- | --- |
| not set (`None`, the default) | `sw.js` | The worker the app has today. Nothing else changes. |
| `True` | `sw-offline.js` | Offline saving is on. |
| `False` | `sw-offline-off.js` | Switched off again: this worker removes everything that was saved and keeps push messages. |

If the chosen file is missing the answer is `404` with the plain-text body `Not found` (and the same `Cache-Control`), never the page of the app.

### Switching off

To switch off for all devices, set `DCM_OFFLINE_SAVING = False` and deploy. **Never remove the setting and never set it back to `None`**: an app without the setting delivers the plain `sw.js`, which does not remove what a device saved, so those devices would keep the saved app. Keep `False` for as long as a device may still carry the saved app.

Switching off does not depend on the saved app. The browser fetches `/sw.js` itself (at most every 24 hours, and on a navigation), sees the changed file, installs `sw-offline-off.js` and that worker removes the saved data. This works on a device whose saved app is broken, because no page of the app takes part. Neither the saved pages nor the page code ask the server for a setting.

Any other value than `None`, `True` or `False` (for example the string `"false"` read from the environment) is a configuration error reported by the system check `dcm_offline.E001`, and delivery behaves as if the setting were `False`: `sw-offline-off.js` is delivered. A mistyped switch-off therefore never leaves saving on. Only an unset setting and `None` deliver `sw.js`.

## Actions from a device

An app keeps its own endpoint and its own rights. The core only decides whether the action has been applied before, and whether something newer already changed the same thing.

```python
from django_core_micha.offline.actions import run_action, note_change

class TickView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, pack_id, item_id):
        return run_action(
            request,
            target=f"pack-tick:{pack_id}:{item_id}",
            check=lambda: get_item_or_404_if_not_allowed(request.user, pack_id, item_id),
            apply=lambda item: set_ticked(item, request.data["ticked"]),
        )
```

- `target`: the app's string (1 to 200 characters) naming what the call changes. Two actions on the same `target` are ordered; actions on different targets never affect each other. Anything else (empty, longer than 200 characters, not a string) raises `ValueError`. A `target` names things, never names, e-mail addresses or other personal data: `TargetChange` is not tied to an account and lives up to 30 days.
- `check()`: the app's lookup and permission check. It runs at the moment of sending, on every first call that is not older than 30 days, before the core tells anything about the target; an action older than 30 days is `refused` without running `check`. The core never skips or replaces it. It does not run for a repeated call.
- `apply(checked)`: the change; it receives what `check()` returned. Its return value is discarded for a device action.
- `note_change(target)`: for a change made elsewhere, where no request is at hand (a job, a consumer, an admin action). It notes the target as changed now.

### Request

A call is a device action when it carries `X-Action-Id` (a UUID the device made once for the action and reuses for every retry). It then also needs:

- `X-Action-Time`: when the person acted, by the device clock.
- `X-Device-Time`: the device clock at the moment of sending.

Both are ISO 8601 with `Z` or an offset; a time without either is a `400`. A missing or malformed header is a `400` (`ValidationError`), nothing is noted. The three headers are in the core's `CORS_ALLOW_HEADERS`; an app that replaces `CORS_ALLOW_HEADERS` must add `X-Action-Id`, `X-Action-Time` and `X-Device-Time` itself.

An id belongs to one action on one target. A repeated `(person, id)` whose stored `target` differs from the target of this call is not a repeat but a client error: `400` (`ValidationError` keyed `X-Action-Id`), neither `check` nor `apply` runs, nothing is noted and the first row stays. A changed value needs a new id: a device that merges two waiting actions makes a new id for the merged one. Anonymous callers get `NotAuthenticated`. Device actions are limited per person (throttle scope `device_action`, `600/hour`, also in force when an app's own `DEFAULT_THROTTLE_RATES` lacks the scope); over it the answer is `429` and nothing is noted. Ordinary calls are not limited by it.

A call **without** `X-Action-Id` is an ordinary change with a network: `check` and `apply` run in one transaction, their exceptions propagate as usual, the return value of `apply` is returned, and the target is noted as changed now. A response of status 400 or higher returned by `apply` rolls back what `check` and `apply` wrote, notes nothing (no `TargetChange` row remains for a new target) and is returned unchanged, as for a device action. A change made with a network therefore counts with its time too.

### Answer

A device action that the core has answered is always HTTP `200` with

```json
{"answer": "applied", "repeated": false}
```

| `answer` | Meaning |
| --- | --- |
| `applied` | `apply` ran and the change is kept. |
| `overtaken` | The target was changed strictly later than this action happened. `check` ran; `apply` did not, and nothing `check` wrote is kept. |
| `refused` | `check` or `apply` raised `PermissionDenied` (DRF or Django), or the action is older than 30 days (then `check` does not run). Nothing it wrote is kept. |
| `gone` | They raised `Http404`, DRF `NotFound` or `ObjectDoesNotExist`. Nothing it wrote is kept. |

Any `ObjectDoesNotExist` that leaves `check` or `apply` answers `gone`, also one from an unrelated lookup such as a missing settings row. An app catches those itself, because the device drops an action that is `gone`.

`repeated: true` means this person sent this id before: nothing ran and `answer` is the first answer. So a device tells applied, repeated, overtaken, refused and no longer there apart without reading a text. `refused`, `gone` and `overtaken` are final: the device drops the action and does not resend it.

### Exactly once

The id is claimed in the same transaction as the change: a row (person, id, target) is inserted first, then `check` and `apply` run, then the answer is stored. Both are kept or neither. Two calls with the same id at the same moment are applied once; the second waits for the first and answers `repeated`. An id belongs to one person: the same id sent by another person is a different action and sees nothing of the first.

Failure leaves nothing behind. Any other exception propagates (the usual error response), and a response of status 400 or higher returned by `apply` is handed back to the view unchanged. In both cases nothing is applied, nothing is noted and the same id can be sent again.

### In order, and the time

The time of an action is by the clock of the server: `happened_at = server now - (X-Device-Time - X-Action-Time)`, never later than the server's now. The device's clock offset cancels out, so a device with a wrong clock neither wins for ever (an action time far in the future is treated as happening now) nor loses for ever. An action is `overtaken` when its target was changed strictly later than `happened_at`; an equal time is applied. An applied action sets the change time of its target to its `happened_at`. An action whose `happened_at` is older than 30 days is `refused`.

Changes to one target are applied one after the other: the core locks the target's row for the length of the transaction.

### What the device does

Make one UUID per action and keep it for every retry; send the action time and the clock at the moment of each send; treat any `200` with an `answer` as final for that action; retry on network errors, `429` and `5xx` with the same id; do not retry a `400`, which names the header at fault.

## What is kept

Per device action: person, id, target, time (`happened_at`) and answer. Per target: the target and the time of its last change, without a person. No content of any action is stored and nothing about an action is written to a log (the core logs nothing here; an app's `check`/`apply` must not log it either). The command `cleanup_device_actions` deletes `DeviceAction` rows created, and `TargetChange` rows changed, more than 30 days ago; run it once a night by adding it to `SCHEDULED_COMMANDS` (a bare name runs at 04:00 UTC). Running it twice changes nothing. Deleting an account deletes its `DeviceAction` rows (cascade). After the retention an action resent with its own times is anyway older than 30 days and is refused. The times come from the device, so this covers late retries, not a signed-in person who changes them (and could as well send a new action). See `docs/design/privacy.md`.

## Rollback

Older code runs on the new schema; the two tables are then not used. A device action that arrives at an app without the feature is an ordinary call.
