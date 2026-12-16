from django.urls import path

from . import views

urlpatterns = [
    path("landscape/", views.LandscapeView.as_view(), name="landscape"),
    path("parties/", views.PartyListView.as_view(), name="party_list"),
    path("parties/<int:pk>/", views.PartyDetailView.as_view(), name="party_detail"),
    path("politicians/", views.PoliticianListView.as_view(), name="politician_list"),
    path("politicians/<int:pk>/", views.PoliticianDetailView.as_view(), name="politician_detail"),
    path("electorates/", views.ElectorateListView.as_view(), name="electorate_list"),
    path("electorates/<int:pk>/", views.ElectorateDetailView.as_view(), name="electorate_detail"),
    path("elections/", views.ElectionListView.as_view(), name="election_list"),
    path("elections/import/", views.ElectionImportView.as_view(), name="election_import"),
    path("elections/imports/<int:pk>/", views.ElectionImportBatchDetailView.as_view(),
         name="election_import_batch"),
    path("elections/<int:pk>/", views.ElectionDetailView.as_view(), name="election_detail"),
    path("coalitions/", views.CoalitionListView.as_view(), name="coalition_list"),
    path("coalitions/<int:pk>/", views.CoalitionDetailView.as_view(), name="coalition_detail"),
    path("power-brokers/relationships/", views.RelationshipListView.as_view(), name="relationship_list"),
]
