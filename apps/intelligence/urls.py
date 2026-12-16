from django.urls import path

from . import views

urlpatterns = [
    path("media/", views.MediaView.as_view(), name="news_list"),
    path("ai-analyst/", views.AssistantView.as_view(), name="assistant"),
    path("risk/", views.RiskListView.as_view(), name="risk_list"),
    path("risk/alerts/", views.AlertListView.as_view(), name="alert_list"),
    path("risk/<int:pk>/", views.RiskDetailView.as_view(), name="risk_detail"),
]
