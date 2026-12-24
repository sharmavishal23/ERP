from django.urls import path, re_path

from . import views

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("clients/", views.client_list, name="clients"),
    path("clients/new/", views.client_edit, name="client_new"),
    path("clients/<int:pk>/", views.client_detail, name="client"),
    path("clients/<int:pk>/edit/", views.client_edit, name="client_edit"),
    path("leads/", views.lead_list, name="leads"),
    path("leads/new/", views.lead_new, name="lead_new"),
    path("leads/<int:pk>/", views.lead_detail, name="lead"),
    path("leads/<int:pk>/lost/", views.lead_lost, name="lead_lost"),
    path("quotes/<int:pk>/issue/", views.quote_issue, name="quote_issue"),
    path("policies/", views.policy_list, name="policies"),
    path("policies/<int:pk>/", views.policy_detail, name="policy"),
    path("policies/<int:pk>/change/", views.endorse, name="endorse"),
    path("policies/<int:pk>/renew/", views.renewal_start, name="renewal_start"),
    path("policies/<int:pk>/whatsapp/", views.renewal_whatsapp, name="renewal_whatsapp"),
    path("policies/<int:pk>/claim/", views.claim_new, name="claim_new"),
    path("renewals/", views.renewal_list, name="renewals"),
    path("claims/", views.claim_list, name="claims"),
    path("claims/<int:pk>/", views.claim_detail, name="claim"),
    path("commission/", views.commission, name="commission"),
    path("commission/upload/", views.statement_new, name="statement_new"),
    path("commission/statements/<int:pk>/", views.statement_detail, name="statement"),
    path("posp/", views.seller_list, name="sellers"),
    path("posp/new/", views.seller_edit, name="seller_new"),
    path("posp/<int:pk>/", views.seller_edit, name="seller_edit"),
    re_path(r"^payouts/(?P<action>create|approve|reject|paid)/(?P<pk>\d+)/$",
            views.payout_action, name="payout_action"),
    path("history/", views.history, name="history"),
]
