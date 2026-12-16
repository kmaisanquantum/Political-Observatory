from django.urls import path
from .views import DashboardView, SectionPlaceholderView

urlpatterns = [
    path("", DashboardView.as_view(), name="dashboard"),
    path("section/<slug:slug>/", SectionPlaceholderView.as_view(), name="section"),
]
