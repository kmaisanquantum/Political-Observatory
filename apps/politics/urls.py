from django.urls import path
from . import views

urlpatterns = [
    path("parties/", views.PartyListView.as_view(), name="party_list"),
    path("politicians/", views.PoliticianListView.as_view(), name="politician_list"),
    path("politicians/<int:pk>/", views.PoliticianDetailView.as_view(), name="politician_detail"),
]
