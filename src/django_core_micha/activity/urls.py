from django.urls import path

from .views import ActivityPingView, ActivityQueryView
from .visit_views import (
    ActivityVisitAreasView,
    ActivityVisitCompareView,
    ActivityVisitNumbersView,
    ActivityVisitObjectView,
    ActivityVisitRecordView,
)

urlpatterns = [
    # Outgoing, removed with the next major version (use visits/ instead).
    path("ping/", ActivityPingView.as_view(), name="activity-ping"),
    path("query/", ActivityQueryView.as_view(), name="activity-query"),
    path("visits/", ActivityVisitRecordView.as_view(), name="activity-visit-record"),
    path("visits/numbers/", ActivityVisitNumbersView.as_view(), name="activity-visit-numbers"),
    path("visits/areas/", ActivityVisitAreasView.as_view(), name="activity-visit-areas"),
    path("visits/compare/", ActivityVisitCompareView.as_view(), name="activity-visit-compare"),
    path("visits/object/", ActivityVisitObjectView.as_view(), name="activity-visit-object"),
]
