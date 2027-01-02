from django.urls import path

from .views import (
    ApplicationListCreateView,
    ApplicationRatingView,
    ApplicationStatusUpdateView,
    CommuteConfirmationListView,
    MyRatingSummaryView,
)

app_name = "applications"

urlpatterns = [
    path("", ApplicationListCreateView.as_view(), name="list_create"),
    path("<int:pk>/status/", ApplicationStatusUpdateView.as_view(), name="status_update"),
    path("<int:pk>/rating/", ApplicationRatingView.as_view(), name="rating"),
    path("commute-confirmations/", CommuteConfirmationListView.as_view(), name="commute_confirmations"),
    path("ratings/summary/", MyRatingSummaryView.as_view(), name="rating_summary"),
]
