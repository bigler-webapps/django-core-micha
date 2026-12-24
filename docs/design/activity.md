# Activity: counting people per area

`django_core_micha.activity` answers how many people opened an area of an app, per day and month, compared between objects, and
how many of the expected people never did. It never answers who. After three months only sums are left. Added in 5.6.0
(DCM-ACT-2). The view is UCM-CHART-20, the first app is jg-ferien (JG-UX-88).

The core knows no scope, area or word of an app. The app declares everything through its `ActivityPolicy` (see below).

## Guarantees

The security-relevant criteria of DCM-ACT-2; a change that breaks one is a defect.

- **F02 Only known areas.** The app declares its areas; anything else is refused and not stored. The name shown for an area is the
  app's, never text that came with a call.
- **F03 Scopes come from the server.** The app says for which scopes a visit counts; the browser cannot name further ones.
- **F08 Comparison.** The list of objects is what the app lets this reader see; the number of queries does not grow with it.
- **F10 Never who.** No answer, error, log line or export for readers contains a person, an id of one or a list from which one
  could be read.
- **F11 Forgetting.** Rows with a person are deleted after three months at the latest, after their sums are stored without a
  person. The opening of an object is kept until the app says it has ended.
- **F15 Who reads.** Only whom the policy allows for that scope, by a right of its own that is off if the app does not declare it.
  A refusal looks like something that does not exist.

## Outgoing: the former activity

The tables, addresses and answers of the former activity stay in 5.6.0 and are **outgoing**; they go with the next major version:

- table `ActivityBucket` (person, hour, seconds), the command `cleanup_activity_buckets`, the setting `ACTIVITY_RETENTION_DAYS`,
  `ACTIVITY_HEARTBEAT_MAX_CREDIT_SECONDS`
- `POST activity/ping/` and `GET activity/query/` with their answers (`distinct_users`, `presence_hours`)
- the policy methods `can_record_activity` and `can_read_activity`

An app that uses them needs no change. New code uses `activity/visits/` and the methods below. A policy can implement both sets.

## What is kept

| Table | Holds | A person? | Kept |
| --- | --- | --- | --- |
| `ActivityVisit` | person, day, scope, area (once per day) | yes | at most three months |
| `ActivityOpening` | person, scope, first day: has this person ever opened it | yes | until the app says the object has ended |
| `ActivityVisitSum` | people per day and per month, per scope and per area | no | for good |
| `ActivityObjectFinal` | the two fixed numbers of an ended object | no | for good |

Not stored: time of day, duration, address, title, path through the app, device. A deleted account takes its `ActivityVisit` and
`ActivityOpening` rows along (foreign key cascade); sums and fixed numbers stay.

## Time

Days, weeks and months follow `settings.TIME_ZONE` of the app, never the zone of a request and never UTC. The counting works on
calendar dates, so the change of the clock and midnight cannot split or merge a day. Months are calendar months.

## The policy

Register one policy per app as before (`register_activity_policy(app_key, policy)`). Every method below is optional. A policy
without one keeps working for `ping/` and `query/`; the feature that needs the missing method is refused (404 for the browser,
`ActivityPermissionDenied` for server code). All are keyword-only. `content_type` is a `ContentType` instance, `object_id` a string.

| Method | Needed for | Meaning |
| --- | --- | --- |
| `visit_areas(*, app_key) -> Mapping[str, str]` | recording | The app's areas: key (at most 64 characters) to the name shown. Anything else is refused. Readers of a policy without it see no areas. |
| `can_record_visit(*, actor, app_key, content_type, object_id) -> bool` | recording | May this person be present in this scope? Asked for the scope the browser names and for each added scope. |
| `visit_scopes(*, actor, app_key, content_type, object_id, area) -> Iterable[tuple[ContentType or "app_label.model", str]]` | optional, recording | All the scopes the visit counts for, for example the event, its department and the organisation. Include the named scope. Without it the visit counts for the named scope only. An added scope for which `can_record_visit` is false is skipped. |
| `is_impersonating(*, request) -> bool` | optional, recording | True while the person looks at the app as another person; nothing is recorded (the call still answers 204). |
| `can_read_visits(*, actor, app_key, content_type, object_id) -> bool` | `numbers/`, `areas/`, `object/` | The right to read the numbers of that scope. Off if not declared. |
| `readable_visit_objects(*, actor, app_key, content_type) -> Iterable[str]` | `compare/` | The ids of the objects this reader may see. This is also the right for the comparison. Ask the database once, not per object. |
| `expected_people(*, app_key, content_type, object_ids) -> Mapping[str, Iterable[user_pk]]` | optional, `compare/`, `object/`, command | Per object the people who are expected: `compare/` makes one call for all the objects it shows, the nightly command one call per object it fixes. Without it `never_opened_people` is `null`. The ids are compared inside the core and never returned. |
| `visit_retention_days(*, app_key) -> int` | optional, command | Days to keep rows with a person. Less than three months is honoured, more is cut to three months (see "Forgetting"). |
| `ended_objects(*, app_key, content_type, object_ids) -> Iterable[str]` | optional, command | Which of these objects have ended. Called with the objects that have an opening row and no fixed numbers yet. An id that no longer exists (the object was deleted) counts as ended: return it, or its opening rows stay for ever. Answer only for the model you mean (check `content_type`); return nothing for any other. |

Example:

```python
class EventActivityPolicy:
    def visit_areas(self, *, app_key):
        return {"program": _("Programme"), "participants": _("Participants")}

    def can_record_visit(self, *, actor, app_key, content_type, object_id):
        return is_member(actor, content_type, object_id)

    def visit_scopes(self, *, actor, app_key, content_type, object_id, area):
        event = Event.objects.get(pk=object_id)
        return [(content_type, object_id), ("orgs.department", str(event.department_id)), ("orgs.organisation", "1")]

    def is_impersonating(self, *, request):
        return bool(getattr(request, "impersonator", None))

    def can_read_visits(self, *, actor, app_key, content_type, object_id):
        return is_team_lead(actor, content_type, object_id)

    def readable_visit_objects(self, *, actor, app_key, content_type):
        return [str(pk) for pk in events_visible_to(actor).values_list("pk", flat=True)]

    def expected_people(self, *, app_key, content_type, object_ids):
        grouped = defaultdict(list)
        for event_id, user_id in Registration.objects.filter(event_id__in=object_ids).values_list("event_id", "user_id"):
            grouped[str(event_id)].append(user_id)
        return grouped

    def ended_objects(self, *, app_key, content_type, object_ids):
        if content_type.model_class() is not Event:
            return []  # not a model this policy means
        live = {
            str(pk): ends_on
            for pk, ends_on in Event.objects.filter(pk__in=object_ids).values_list("pk", "ends_on")
        }
        # An id that no longer exists counts as ended.
        return [oid for oid in object_ids if oid not in live or live[oid] < timezone.localdate()]
```

## Settings

- `REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]["activity_visit"]`: calls per signed-in person to `POST activity/visits/`. Default
  `600/hour` (set in the core's base settings; the same value applies when an app replaces the rates). Over the limit: 429.
- `TIME_ZONE`: the time zone of the days (the core's base settings use `Europe/Zurich`).
- `SCHEDULED_COMMANDS`: add `forget_activity_visits` (daily, see "Command").
- The retention is chosen in the policy (`visit_retention_days`), not in a setting.

## Endpoints

All are mounted below `activity/` of the API router, need a signed-in person, and answer JSON. A refusal of any kind (no policy,
a policy without the method, no right, unknown content type) answers **404** `{"detail": "Not found."}`, so it looks like
something that does not exist. A missing or malformed parameter answers 400 `{"detail": "..."}`. No answer, error or log line names
a person or an id of one.

### Record: `POST activity/visits/`

Body (JSON): `app_key`, `content_type` (`app_label.model`), `object_id`, `area` (all required).

- `204` the visit is recorded, was already recorded today, or is deliberately not recorded (the person looks at the app as another
  person). Repeating the call is no error. A scope whose two numbers are fixed still takes its visit row; only no new opening
  row is written for it.
- `400` `{"detail": "Unknown area."}` the area is not declared by the app; nothing is stored. `400` for a missing field, a
  boolean where a text or number is expected, or an `object_id` of more than 64 characters. The length of `object_id` is checked
  first (also by the readers), before anything that can answer 404, so a caller without a right cannot learn which app keys or
  content types exist.
- `404` no policy, no `can_record_visit`/`visit_areas`, unknown scope, or the policy refuses the person in that scope.
- `429` too many calls by this person.

The browser names one scope and one area. The scopes the visit counts for come from `visit_scopes` on the server; a person
counts once per day, scope and area. The write is one short insert that ignores duplicates; a database error is logged without a
person and never fails the call.

### Numbers for a scope: `GET activity/visits/numbers/`

Query: `app_key`, `content_type`, `object_id`, `days` (`7` or `30`). Needs `can_read_visits`.

```json
{
  "days": 7,
  "timezone": "Europe/Zurich",
  "today": "2026-12-24",
  "first_day": "2026-12-20",
  "current": {
    "from": "2026-12-18",
    "to": "2026-12-24",
    "people": 9,
    "per_day": [
      {"day": "2026-12-18", "people": null},
      {"day": "2026-12-19", "people": null},
      {"day": "2026-12-20", "people": 4},
      {"day": "2026-12-21", "people": 0},
      {"day": "2026-12-22", "people": 5},
      {"day": "2026-12-23", "people": 3},
      {"day": "2026-12-24", "people": 2}
    ]
  },
  "previous": null,
  "months": [
    {"month": "2026-01-01", "people": null, "partial": false},
    {"month": "2026-12-01", "people": 9, "partial": true}
  ],
  "month_average": 9.0
}
```

(`months` always has twelve entries, oldest first; shortened here.)

- `current` is the last `days` days including today (`today` is still running). `people` is the number of different people in
  the whole span; `per_day[].people` the people of that day.
- A day before `first_day` is `null` (missing, not counted). From `first_day` on, a day without anybody is `0`.
- `first_day` is the first day the **app** (`app_key`) recorded any visit, in rows or in day sums; it is the same for every scope of
  the app. A scope nobody has opened yet shows `0` from that day on (per day, months, `previous`, spans, and in `areas/`). It is
  `null` only when the app never counted anything. Then everything is missing:

```json
{"days": 7, "timezone": "Europe/Zurich", "today": "2026-12-24", "first_day": null,
 "current": {"from": "2026-12-18", "to": "2026-12-24", "people": null, "per_day": [{"day": "2026-12-18", "people": null}]},
 "previous": null,
 "months": [{"month": "2026-12-01", "people": null, "partial": true}], "month_average": null}
```

- `previous` is the span of the same length right before `current` (same shape), **only** if it was counted completely, that is
  `first_day` (of the app) is not later than its first day. Otherwise `null` (as above, `first_day` 2026-12-20 is inside the span before).
- `people` of a span is `null` when a day of the span has its sums stored while its rows with a person are gone (people over
  many days cannot be rebuilt from sums); `per_day` stays. This is decided from the stored data, not from the current retention
  of the policy: rows are deleted whole days, oldest first, and a day sum is stored before. So a day sum of the app inside the
  span that is dated before the app's oldest remaining visit row marks missing rows (with no row left, any day sum in the span
  does). A span that began counting inside its month with a short retention is therefore counted, and an app that raises its
  retention after rows were deleted gets `null` instead of a low number.
- `months`: the twelve calendar months ending with the running one (`partial: true`). A month before the month of `first_day` is
  `null`; later months without anybody are `0`. `month_average` is the mean over the months that are not `null`, including the
  running month; `null` when there are none.

### Areas of a scope: `GET activity/visits/areas/`

Query as for `numbers/`. Needs `can_read_visits`.

```json
{
  "days": 30,
  "from": "2026-11-25",
  "to": "2026-12-24",
  "first_day": "2026-10-02",
  "areas": [
    {"area": "program", "name": "Programme", "people": 41, "year_average_per_month": 28.5},
    {"area": "participants", "name": "Participants", "people": 12, "year_average_per_month": 9.0},
    {"area": "documents", "name": "Documents", "people": 0, "year_average_per_month": 0.0}
  ]
}
```

Every area the app declares is listed, also one nobody opened (`0`); the most used first (people of the span, then the average,
then the key). `name` is the name of the app, never text from the call. `people` is `null` when the span is not fully held (as
above); `year_average_per_month` is the mean over the counted months of the twelve (months from `first_day`'s month on, zeros
included), `null` when the app never counted anything (`first_day` is `null`). The queries for `first_day` and for the
completeness of the span are bounded (one minimum over rows, one over day sums, one existence check over day sums, per app) and
do not depend on the number of scopes.

### Comparison: `GET activity/visits/compare/`

Query: `app_key`, `content_type`. Needs `readable_visit_objects`.

```json
{
  "objects": [
    {"object_id": "12", "opened_people": 18, "never_opened_people": 2, "final": false},
    {"object_id": "9", "opened_people": 25, "never_opened_people": 0, "final": true}
  ]
}
```

The objects are what the app lists for this reader, in the app's order; an empty list answers `{"objects": []}`.
`never_opened_people` is how many of `expected_people` have no opening (`null` if the app does not say who is expected). A `final`
object shows its fixed numbers. The number of queries does not depend on the number of objects (the policy is called twice).

### One object: `GET activity/visits/object/`

Query: `app_key`, `content_type`, `object_id`. Needs `can_read_visits`.

```json
{
  "final": false,
  "opened_people": 18,
  "never_opened_people": 2,
  "first_opened_on": "2026-11-03",
  "areas": [
    {"area": "program", "name": "Programme", "people": 17},
    {"area": "documents", "name": "Documents", "people": 0}
  ],
  "areas_known_since": "2026-09-30"
}
```

`areas` counts the different people per area over the time for which people are still known (`areas_known_since` is the first day
with rows, `null` when none are left; at most three months). For a fixed object `first_opened_on` is `null` and the two numbers are
the fixed ones. Empty case: `{"final": false, "opened_people": 0, "never_opened_people": 0, "first_opened_on": null,
"areas": [{"area": "program", "name": "Programme", "people": 0}], "areas_known_since": null}`.

## Forgetting

Command: `python manage.py forget_activity_visits`, once a night. Add it to `SCHEDULED_COMMANDS` (a bare name runs at 04:00 UTC).
It does, in this order, for every app that has rows:

1. **Ended objects.** For objects with an opening row and no fixed numbers it asks `ended_objects`. For an ended object it stores
   `opened_people` and `never_opened_people` (from `expected_people`, else `null`) in `ActivityObjectFinal` and deletes its
   opening rows, in one transaction. From then on the numbers do not change: visits to that scope are still recorded (the counting
   over time goes on) but no new opening row is written, so no person is kept for it beyond the visit rows that age out normally.
   An end that moves back does not undo it. An object that nobody opened has no opening row and is not fixed. Opening rows of
   every object that already has fixed numbers are deleted as well, without asking the app: a recording or a taking over that
   ran at the very moment of the fixing can leave one behind.
2. **Sums of closed days and months** whose rows are still held (a day is closed when the app's calendar has left it).
3. **Forgetting.** Rows with a person of days before the cutoff are deleted. For each such day, in one transaction: the day sum
   and the sum of its month are stored if they are missing, then the rows are deleted. A failure rolls both back.

The cutoff is three months back (the same day of the month three months ago). `visit_retention_days` can make it earlier, never
later (a very large value is clamped, so the three-month ceiling applies). The cutoff never goes past the first day of the running month, because the sum of a month needs all its rows: with a short
retention the rows of the running month stay until the month is over.

Running it twice changes nothing; a missed night is made up by the next run (every step handles all days that are due). A stored
sum is never replaced and never added to, so a repeated or interrupted run cannot count twice or lose a sum. A failure for one
app is logged (class of the error only) and the others still run; the command then exits with an error. A failure in step 1 (for
example `ended_objects` or `expected_people` of the app raising) does not stop steps 2 and 3 of that app: its sums and the
deletion of due rows still run. The app is still reported in `failed` and the command still exits with an error.

The former `cleanup_activity_buckets` stays for the former rows.

## Taking over

`django_core_micha.activity.takeover`, for the app's own migration or command. Both can be called again with the same input and
then change nothing. Neither writes a visit row or a sum, so the counting over time does not start earlier.

```python
from django_core_micha.activity.takeover import take_over_final_numbers, take_over_openings

take_over_openings(
    app_key="jg-ferien", content_type_label="events.event", object_id="12",
    openings=[(user_pk, date(2026, 10, 3)), ...],   # (user primary key, first day opened)
)  # -> {"created": n, "earlier": n, "skipped": n}

take_over_final_numbers(
    app_key="jg-ferien", content_type_label="events.event", object_id="7",
    opened_people=25, never_opened_people=0,         # never_opened_people may be None
)  # -> True if stored, False if numbers were already fixed
```

The date is a `date` or an aware `datetime` (taken as the day in the app's time zone); a naive `datetime` raises
`ActivityValidationError`. A person who is already known for the object keeps the earlier of the two dates. Users that do not exist are skipped. Openings for
an object whose numbers are fixed are skipped; handing over fixed numbers deletes the opening rows of that object.

## Small numbers

The core does not hide small numbers. With one expected person, `never_opened_people` of 1 names that person for anybody who
knows the participants, and a day with one visit is that person's. The readers know their participants anyway; the app decides who
may read (`can_read_visits`, `readable_visit_objects`) and should give the right only to people for whom this is acceptable.

## Server-side interface

For code of the app: `visit_recording.record_visit`, `visit_numbers.scope_numbers` / `area_numbers`,
`visit_objects.compare_objects` / `object_numbers` (same parameters as the endpoints, they raise `ActivityPermissionDenied` or
`ActivityValidationError`), `visit_forgetting.forget_visits`. They return the same numbers as the endpoints, never a person.
