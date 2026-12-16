from django.urls import path

from . import views

urlpatterns = [
    path("accountability/", views.AccountabilityListView.as_view(), name="accountability_list"),
    path("accountability/investigations/", views.InvestigationListView.as_view(), name="investigation_list"),
    path("accountability/court-cases/", views.CourtCaseListView.as_view(), name="courtcase_list"),
    path("accountability/audits/", views.AuditReportListView.as_view(), name="audit_list"),
    path("accountability/<int:pk>/", views.AccountabilityDetailView.as_view(), name="accountability_detail"),
    path("public-money/", views.MoneyOverviewView.as_view(), name="public_money"),
    path("public-money/departments/", views.DepartmentListView.as_view(), name="department_list"),
    path("public-money/departments/<int:pk>/", views.DepartmentDetailView.as_view(), name="department_detail"),
    path("public-money/projects/<int:pk>/", views.ProjectDetailView.as_view(), name="project_detail"),
    path("performance/", views.CommitmentListView.as_view(), name="performance_list"),
    path("performance/<int:pk>/", views.CommitmentDetailView.as_view(), name="commitment_detail"),
]
