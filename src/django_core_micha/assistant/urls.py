from django.urls import path
from .views import CatalogueView,AvailabilityView,ChatListCreateView,ChatDetailView,TurnsView
from .group_grant_views import ChatGroupGrantsView
from .dictation_views import DictationView
urlpatterns=[path("assistant/catalogue/",CatalogueView.as_view(),name="assistant-catalogue"),path("assistant/status/",AvailabilityView.as_view(),name="assistant-status"),path("assistant/chats/",ChatListCreateView.as_view(),name="assistant-chats"),path("assistant/chats/<uuid:chat_id>/",ChatDetailView.as_view(),name="assistant-chat"),path("assistant/chats/<uuid:chat_id>/turns/",TurnsView.as_view(),name="assistant-turns")]
urlpatterns += [path("assistant/chats/<uuid:chat_id>/group-grants/", ChatGroupGrantsView.as_view(), name="assistant-chat-group-grants")]
urlpatterns += [path("assistant/chats/<uuid:chat_id>/dictation/", DictationView.as_view(), name="assistant-chat-dictation")]
