from django.urls import path

from .views.saved_filters import SavedFilterDetailView, SavedFiltersListView

urlpatterns = [
    path("", SavedFiltersListView.as_view(), name="list-saved-filters"),
    path("<str:scope>/", SavedFilterDetailView.as_view(), name="saved-filter-detail"),
]
