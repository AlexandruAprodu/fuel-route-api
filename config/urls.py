"""Root URL configuration.

- ``admin/``: Django admin, read-only inspection of the data.
- ``api/schema/``: the OpenAPI schema; ``api/docs/``: Swagger UI.
- ``api/v1/``: the planner API. A new app adds one ``include`` here.
"""

from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path(
        "api/docs/",
        SpectacularSwaggerView.as_view(url_name="schema"),
        name="docs",
    ),
    path("api/v1/", include("planner.urls")),
]
