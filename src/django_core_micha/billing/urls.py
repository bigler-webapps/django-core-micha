from django.urls import path, re_path
from . import views
from . import operator
from . import team_views
urlpatterns=[path("me/",views.me,name="billing-me"),path("cost-report/",views.cost_report,name="billing-cost-report"),path("checkout/",views.checkout,name="billing-checkout"),path("checkout/attempts/<str:reference>/",views.checkout_attempt,name="billing-checkout-attempt"),path("webhook/",views.webhook,name="billing-webhook")]
urlpatterns += [path("team/",team_views.overview,name="billing-team"),path("team/invitations/",team_views.invitations,name="billing-team-invitations"),path("team/invitations/<int:invitation_id>/",team_views.invitation,name="billing-team-invitation"),path("team/invitations/<int:invitation_id>/accept/",team_views.accept,name="billing-team-invitation-accept"),path("team/invitations/<int:invitation_id>/decline/",team_views.decline,name="billing-team-invitation-decline")]
# A project reference is opaque: it may contain slashes, and an empty one must reach the view to be refused.
urlpatterns += [path("team/members/<int:user_id>/",team_views.member,name="billing-team-member"),re_path(r"^team/bindings/(?P<project_ref>.*)/\Z",team_views.binding,name="billing-team-binding"),path("team/leave/",team_views.leave,name="billing-team-leave"),path("team/sources/",team_views.sources,name="billing-team-sources")]
urlpatterns += [path("trial/",views.trial,name="billing-trial"),path("purchases/<str:purchase_id>/cancel/",views.purchase_cancel,name="billing-purchase-cancel"),path("purchases/<str:purchase_id>/resume/",views.purchase_resume,name="billing-purchase-resume")]
urlpatterns += [path("public/declarations/csrf/",views.public_declarations_csrf,name="billing-public-declarations-csrf"),path("public/declarations/",views.public_declarations,name="billing-public-declarations"),path("public/declarations/confirm/",views.public_declarations_confirm,name="billing-public-declarations-confirm")]
urlpatterns += [path("operator/overview/",operator.overview,name="billing-operator-overview"),path("operator/accounts/",operator.accounts,name="billing-operator-accounts"),path("operator/accounts/<int:user_id>/free-access/",operator.free_access,name="billing-operator-free-access")]
urlpatterns += [path("operator/declarations/",operator.declarations,name="billing-operator-declarations")]
