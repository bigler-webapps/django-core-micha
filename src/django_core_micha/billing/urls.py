from django.urls import path
from . import views
from . import operator
from . import seat_invitations
urlpatterns=[path("me/",views.me,name="billing-me"),path("team/seats/",views.team_seats,name="billing-team-seats"),path("team/invitations/",seat_invitations.invitations,name="billing-team-invitations"),path("team/invitations/<int:invitation_id>/accept/",seat_invitations.accept,name="billing-team-invitation-accept"),path("team/invitations/<int:invitation_id>/decline/",seat_invitations.decline,name="billing-team-invitation-decline"),path("cost-report/",views.cost_report,name="billing-cost-report"),path("checkout/",views.checkout,name="billing-checkout"),path("checkout/attempts/<str:reference>/",views.checkout_attempt,name="billing-checkout-attempt"),path("webhook/",views.webhook,name="billing-webhook")]
urlpatterns += [path("trial/",views.trial,name="billing-trial"),path("purchases/<str:purchase_id>/cancel/",views.purchase_cancel,name="billing-purchase-cancel"),path("purchases/<str:purchase_id>/resume/",views.purchase_resume,name="billing-purchase-resume")]
urlpatterns += [path("public/declarations/csrf/",views.public_declarations_csrf,name="billing-public-declarations-csrf"),path("public/declarations/",views.public_declarations,name="billing-public-declarations"),path("public/declarations/confirm/",views.public_declarations_confirm,name="billing-public-declarations-confirm")]
urlpatterns += [path("operator/overview/",operator.overview,name="billing-operator-overview"),path("operator/accounts/",operator.accounts,name="billing-operator-accounts"),path("operator/accounts/<int:user_id>/free-access/",operator.free_access,name="billing-operator-free-access")]
urlpatterns += [path("operator/declarations/",operator.declarations,name="billing-operator-declarations")]
