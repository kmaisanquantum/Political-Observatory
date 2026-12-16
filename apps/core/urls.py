from django.urls import path

from . import views

urlpatterns = [
    path("", views.DashboardView.as_view(), name="dashboard"),
    path("healthz/", views.healthz, name="healthz"),
    path("media/<path:path>", views.public_media, name="public_media"),
    path("section/<slug:slug>/", views.SectionPlaceholderView.as_view(), name="section"),
    path("methodology/", views.MethodologyView.as_view(), name="methodology"),
    path("search/", views.SearchView.as_view(), name="search"),
    path("corrections/new/", views.CorrectionCreateView.as_view(), name="correction_new"),
    path("right-of-reply/new/", views.RightOfReplyCreateView.as_view(), name="right_of_reply_new"),
]
