from django.urls import path

from applications.views import CommuteConfirmationView, JobApplicationsView

from .views import (
    ActiveJobBrowseView,
    RoadBrowseView,
    JobCandidatesView,
    JobPostDetailView,
    JobPostListCreateView,
)

app_name = "jobs"

urlpatterns = [
    path("", JobPostListCreateView.as_view(), name="list_create"),
    path("browse/", ActiveJobBrowseView.as_view(), name="browse"),
    path("browse/road/", RoadBrowseView.as_view(), name="browse_road"),
    path("<int:pk>/", JobPostDetailView.as_view(), name="detail"),
    path("<int:pk>/candidates/", JobCandidatesView.as_view(), name="candidates"),
    path("<int:job_id>/applications/", JobApplicationsView.as_view(), name="job_applications"),
    path(
        "<int:job_id>/commute-confirmation/",
        CommuteConfirmationView.as_view(),
        name="commute_confirmation",
    ),
]
