import logging
import threading

from django.core.management import call_command
from django.db import connection
from django.utils import timezone

logger = logging.getLogger(__name__)

_SCHEMA_LOCK = threading.Lock()
_SCHEMA_VERIFIED = False

_SOFT_ARCHIVE_TABLES = (
    "assessments_student",
    "assessments_subject",
    "assessments_user",
)


def reset_schema_guard_cache():
    global _SCHEMA_VERIFIED
    with _SCHEMA_LOCK:
        _SCHEMA_VERIFIED = False


def ensure_runtime_schema(*, force=False):
    """Idempotently ensure required columns/migrations exist on serverless/pooler startups."""
    global _SCHEMA_VERIFIED
    if _SCHEMA_VERIFIED and not force:
        return True

    with _SCHEMA_LOCK:
        if _SCHEMA_VERIFIED and not force:
            return True
        try:
            with connection.cursor() as cursor:
                existing_tables = set(connection.introspection.table_names(cursor))

            if "assessments_user" not in existing_tables:
                call_command("migrate", interactive=False, verbosity=0)
                _SCHEMA_VERIFIED = True
                return True

            added_any_column = False
            with connection.cursor() as cursor:
                for table in _SOFT_ARCHIVE_TABLES:
                    if table not in existing_tables:
                        continue
                    columns = {
                        col.name
                        for col in connection.introspection.get_table_description(
                            cursor, table
                        )
                    }
                    if "is_archived" not in columns:
                        if connection.vendor == "postgresql":
                            cursor.execute(
                                f'ALTER TABLE "{table}" '
                                'ADD COLUMN IF NOT EXISTS "is_archived" '
                                "boolean NOT NULL DEFAULT false"
                            )
                        else:
                            cursor.execute(
                                f'ALTER TABLE "{table}" '
                                'ADD COLUMN "is_archived" '
                                "bool NOT NULL DEFAULT 0"
                            )
                        added_any_column = True

                needs_assessments_migrate = "assessments_examauditlog" not in existing_tables
                if not needs_assessments_migrate and "assessments_exam" in existing_tables:
                    exam_cols = {
                        col.name
                        for col in connection.introspection.get_table_description(
                            cursor, "assessments_exam"
                        )
                    }
                    if "max_score" not in exam_cols or "draft_token" not in exam_cols:
                        needs_assessments_migrate = True
                if not needs_assessments_migrate and "assessments_submission" in existing_tables:
                    sub_cols = {
                        col.name
                        for col in connection.introspection.get_table_description(
                            cursor, "assessments_submission"
                        )
                    }
                    if (
                        "raw_earned_points" not in sub_cols
                        or "target_max_score" not in sub_cols
                        or "is_test" not in sub_cols
                        or "tested_by_id" not in sub_cols
                    ):
                        needs_assessments_migrate = True
                if "django_migrations" in existing_tables:
                    cursor.execute(
                        "SELECT 1 FROM django_migrations "
                        "WHERE app = %s AND name = %s LIMIT 1",
                        ["assessments", "0012_soft_archive_flags"],
                    )
                    has_0012 = cursor.fetchone() is not None
                    if not has_0012:
                        cursor.execute(
                            "SELECT 1 FROM django_migrations "
                            "WHERE app = %s AND name = %s LIMIT 1",
                            ["assessments", "0011_user_academic_groups"],
                        )
                        if cursor.fetchone() is not None:
                            cursor.execute(
                                "INSERT INTO django_migrations (app, name, applied) "
                                "VALUES (%s, %s, %s)",
                                [
                                    "assessments",
                                    "0012_soft_archive_flags",
                                    timezone.now(),
                                ],
                            )

                if not needs_assessments_migrate and "django_migrations" in existing_tables:
                    for required_migration in (
                        "0018_exam_fixed_max_score_thresholds",
                        "0019_exam_draft_token",
                        "0020_seed_two_new_test_exams",
                        "0021_seed_120min_multimedia_test_exam",
                    ):
                        cursor.execute(
                            "SELECT 1 FROM django_migrations "
                            "WHERE app = %s AND name = %s LIMIT 1",
                            ["assessments", required_migration],
                        )
                        if cursor.fetchone() is None:
                            needs_assessments_migrate = True
                            break

                if needs_assessments_migrate:
                    call_command("migrate", "assessments", interactive=False, verbosity=0)

            if added_any_column:
                logger.info(
                    "Applied idempotent soft-archive column sync for runtime database."
                )

            _SCHEMA_VERIFIED = True
            return True
        except Exception:
            logger.warning(
                "Runtime schema check deferred due to transient database error.",
                exc_info=True,
            )
            return False


class RuntimeSchemaMiddleware:
    """Ensure runtime schema is verified before session/auth middleware queries run."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        ensure_runtime_schema()
        return self.get_response(request)
