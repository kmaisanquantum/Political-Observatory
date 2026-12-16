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
    path("power-brokers/", views.GraphView.as_view(), name="graph"),
    path("power-brokers/relationships/", views.RelationshipListView.as_view(), name="relationship_list"),
    path("power-brokers/person/<int:pk>/", views.PersonGraphView.as_view(), name="person_graph"),
    path("power-brokers/influence/", views.InfluenceListView.as_view(), name="influence_list"),
    path("power-brokers/influence/<int:pk>/", views.InfluenceDetailView.as_view(), name="influence_detail"),
    path("power-brokers/influence/<int:pk>/review/", views.InfluenceReviewView.as_view(), name="influence_review"),
    path("government-formation/", views.ScenarioListView.as_view(), name="scenario_list"),
    path("government-formation/compare/", views.ScenarioCompareView.as_view(), name="scenario_compare"),
    path("government-formation/<int:pk>/", views.ScenarioDetailView.as_view(), name="scenario_detail"),
    path("government-formation/<int:pk>/edit/", views.ScenarioEditView.as_view(), name="scenario_edit"),
    path("api/graph/", views.GraphDataView.as_view(), name="graph_data"),
]
