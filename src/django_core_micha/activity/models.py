from django.conf import settings
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.db import models

# Fixed platform-wide storage width (operator decision, ACT-1) — not configurable
# per app. A coarser store cannot be decomposed into hours after the fact, and the
# finest view wanted (a single day on an hourly grid) requires this floor.
BUCKET_WIDTH_MINUTES = 60


def floor_to_bucket_start(moment):
    """Floor a tz-aware datetime to the top of its hour.

    Flooring to a 1-hour boundary is timezone-representation-independent (the top
    of an hour is the same instant regardless of which tz the datetime is
    displayed in), unlike jg's original 4-hour flooring which needed a local-day
    anchor. No timezone conversion is needed here.
    """
    return moment.replace(minute=0, second=0, microsecond=0)


class ActivityBucket(models.Model):
    """One user's accumulated presence within one hour, scoped to a consumer-owned object.

    The scope is a plain (content_type, object_id) pair, exactly mirroring
    MessagingScope's generic-FK shape (django_core_micha.messaging.models:46-68) —
    dcm never learns what the scope object *is*. `app_key` additionally
    disambiguates the same (content_type, object_id) pair reused by two different
    consuming apps (unlikely in practice since content types are Python-class-scoped
    per install, but cheap to guard and mirrors MessagingScope's own uniqueness
    shape, which includes its app FK).
    """

    app_key = models.CharField(max_length=64)
    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.CharField(max_length=64)
    scope_object = GenericForeignKey("content_type", "object_id")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    bucket_start = models.DateTimeField()
    active_seconds = models.PositiveIntegerField(default=0)
    last_ping_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["app_key", "content_type", "object_id", "user", "bucket_start"],
                name="activity_bucket_scope_user_bucket_uniq",
            ),
        ]
        indexes = [
            # The read pattern is always scope + bucket range (the query endpoint's
            # aggregation groups over exactly these fields).
            models.Index(
                fields=["app_key", "content_type", "object_id", "bucket_start"],
                name="activity_bucket_scope_range_ix",
            ),
        ]


# ---------------------------------------------------------------------------
# DCM-ACT-2: counting people per area. None of the tables below knows what a
# scope or an area is; the app declares both through its ActivityPolicy.
# ---------------------------------------------------------------------------

SUM_KIND_DAY = "day"
SUM_KIND_MONTH = "month"
# The area value of a sum that counts the people of a whole scope (all areas).
SUM_ALL_AREAS = ""


class ActivityVisit(models.Model):
    """One signed-in person opened one area of one scope on one day.

    The only rows that carry a person besides `ActivityOpening`. Not the time of
    day, no duration, no address. Deleted after the retention window by
    `forget_activity_visits`, once their sums are stored. The unique constraint
    makes a repeated call a no-op and doubles as the scope + day range index of
    the readers.
    """

    app_key = models.CharField(max_length=64)
    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.CharField(max_length=64)
    area = models.CharField(max_length=64)
    day = models.DateField()
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["app_key", "content_type", "object_id", "day", "area", "user"],
                name="activity_visit_scope_day_uniq",
            ),
        ]
        indexes = [
            models.Index(fields=["app_key", "day"], name="activity_visit_app_day_ix"),
        ]


class ActivityOpening(models.Model):
    """Whether a person has ever opened a scope, kept until the scope has ended.

    When the app says the object has ended, `ActivityObjectFinal` takes the
    two numbers and these rows are deleted.
    """

    app_key = models.CharField(max_length=64)
    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.CharField(max_length=64)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    first_day = models.DateField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["app_key", "content_type", "object_id", "user"],
                name="activity_opening_user_uniq",
            ),
        ]


class ActivityVisitSum(models.Model):
    """People per day or per month for a scope, stored without any person.

    `area` is `SUM_ALL_AREAS` ("") for the people of the whole scope and the
    area key for one area; the two are separate numbers because one person can
    open several areas. `period` is the day, or the first day of the month.
    """

    app_key = models.CharField(max_length=64)
    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.CharField(max_length=64)
    area = models.CharField(max_length=64, blank=True, default=SUM_ALL_AREAS)
    kind = models.CharField(max_length=5)
    period = models.DateField()
    people = models.PositiveIntegerField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["app_key", "content_type", "object_id", "kind", "period", "area"],
                name="activity_sum_period_uniq",
            ),
        ]
        indexes = [
            models.Index(fields=["app_key", "kind", "period"], name="activity_sum_app_period_ix"),
        ]


class ActivityObjectFinal(models.Model):
    """The two fixed numbers of an object that has ended."""

    app_key = models.CharField(max_length=64)
    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.CharField(max_length=64)
    opened_people = models.PositiveIntegerField()
    never_opened_people = models.PositiveIntegerField(null=True, blank=True)
    fixed_on = models.DateField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["app_key", "content_type", "object_id"],
                name="activity_final_scope_uniq",
            ),
        ]
