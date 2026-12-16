import logging
import sys

from django.core.management import call_command
from django.db import migrations, transaction
from django.db.utils import OperationalError, ProgrammingError

logger = logging.getLogger(__name__)


def _is_test_database(schema_editor):
    if any(arg == "test" or arg.endswith("pytest") for arg in sys.argv):
        return True
    db_name = str(schema_editor.connection.settings_dict.get("NAME") or "")
    return db_name == ":memory:" or db_name.startswith("test_")


def restore_working_test_exams(apps, schema_editor):
    """Idempotently restore all bundled working test exams on deployment."""
    if _is_test_database(schema_editor):
        return
    try:
        with transaction.atomic():
            call_command("restore_working_exams", verbosity=0)
    except (OperationalError, ProgrammingError):
        logger.warning(
            "Deferred working test exams auto-restore because schema does not match 0016.",
            exc_info=True,
        )


def noop(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("assessments", "0015_submission_test_mode"),
    ]

    operations = [
        migrations.RunPython(restore_working_test_exams, noop),
    ]
