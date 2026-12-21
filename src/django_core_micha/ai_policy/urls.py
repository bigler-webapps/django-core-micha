from django.urls import path

from . import views

urlpatterns = [
    path("groups/", views.GroupListView.as_view(), name="ai-policy-groups"),
    path("groups/<int:user_id>/", views.GroupDetailView.as_view(), name="ai-policy-group"),
]
