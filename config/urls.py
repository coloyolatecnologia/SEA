from django.contrib import admin
from django.templatetags.static import static
from django.urls import include, path, re_path
from django.views.generic.base import RedirectView

from assessments import views as assessment_views

urlpatterns = [
    path("admin/", admin.site.urls),
    path(
        "favicon.ico",
        RedirectView.as_view(url=static("img/logo-loyola.png"), permanent=False),
        name="favicon",
    ),
    re_path(r"^media/(?P<path>.+)$", assessment_views.serve_media_file, name="serve_media"),
    path("", include("assessments.urls")),
]
