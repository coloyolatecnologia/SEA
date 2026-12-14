from django.contrib import admin
from django.urls import include, path, re_path

from assessments import views as assessment_views

urlpatterns = [
    path("admin/", admin.site.urls),
    re_path(r"^media/(?P<path>.+)$", assessment_views.serve_media_file, name="serve_media"),
    path("", include("assessments.urls")),
]
