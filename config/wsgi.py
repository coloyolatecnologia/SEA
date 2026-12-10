import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

application = get_wsgi_application()

from assessments.schema_guard import ensure_runtime_schema  # noqa: E402

ensure_runtime_schema()
