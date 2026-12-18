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


def seed_120min_multimedia_test_exam(apps, schema_editor):
    """Idempotently load the 120-minute multimedia all-question-types test exam."""
    if _is_test_database(schema_editor):
        return
    try:
        with transaction.atomic():
            call_command("restore_working_exams", verbosity=0)
    except (OperationalError, ProgrammingError):
        logger.warning(
            "Deferred 120-minute multimedia test exam auto-restore because schema does not match 0021.",
            exc_info=True,
        )


def noop(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("assessments", "0020_seed_two_new_test_exams"),
    ]

    operations = [
        migrations.RunPython(seed_120min_multimedia_test_exam, noop),
    ]
