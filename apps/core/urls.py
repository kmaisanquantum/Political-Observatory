from django.urls import path

from . import views

urlpatterns = [
    path("", views.DashboardView.as_view(), name="dashboard"),
    path("healthz/", views.healthz, name="healthz"),
    path("media/<path:path>", views.public_media, name="public_media"),
    path("section/<slug:slug>/", views.SectionPlaceholderView.as_view(), name="section"),
    path("methodology/", views.MethodologyView.as_view(), name="methodology"),
    path("search/", views.SearchView.as_view(), name="search"),
    path("sources/", views.SourceListView.as_view(), name="source_list"),
    path("sources/new/", views.SourceCreateView.as_view(), name="source_create"),
    path("documents/", views.DocumentReviewQueueView.as_view(), name="document_review_queue"),
    path("documents/upload/", views.DocumentUploadView.as_view(), name="document_upload"),
    path("documents/search/", views.DocumentSearchView.as_view(), name="document_search"),
    path("documents/<int:pk>/", views.DocumentDetailView.as_view(), name="document_detail"),
    path("documents/<int:pk>/download/", views.DocumentDownloadView.as_view(), name="document_download"),
    path("documents/<int:pk>/review/", views.DocumentReviewActionView.as_view(), name="document_review"),
    path("corrections/new/", views.CorrectionCreateView.as_view(), name="correction_new"),
    path("right-of-reply/new/", views.RightOfReplyCreateView.as_view(), name="right_of_reply_new"),
]
