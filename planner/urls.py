"""URLs of the planner API, mounted under ``api/v1/``."""

from django.urls import path

from planner.views import TripCreateView, TripDetailView

urlpatterns = [
    path("trips", TripCreateView.as_view(), name="trip-create"),
    path("trips/<int:pk>", TripDetailView.as_view(), name="trip-detail"),
]
