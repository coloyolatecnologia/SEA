import csv
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from assessments.forms import (
    academic_grade_choices,
    academic_section_choices,
    choice_values,
)
from assessments.models import Student


REQUIRED_COLUMNS = (
    "id_number",
    "first_name",
    "last_name",
    "grade",
    "section",
)


def clean_value(value):
    return value.strip() if isinstance(value, str) else ""


class Command(BaseCommand):
    help = "Import or update students from a UTF-8 CSV file."

    def add_arguments(self, parser):
        parser.add_argument(
            "--file",
            required=True,
            help="Path to a CSV file with the required student columns.",
        )

    def handle(self, *args, **options):
        path = Path(options["file"])
        if not path.is_file():
            raise CommandError(f"CSV file not found: {path}")

        created = 0
        updated = 0
        seen_ids = set()

        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            headers = {
                header.strip()
                for header in (reader.fieldnames or [])
                if header
            }
            missing_columns = [
                column
                for column in REQUIRED_COLUMNS
                if column not in headers
            ]
            if missing_columns:
                raise CommandError(
                    "Missing required CSV columns: "
                    + ", ".join(missing_columns)
                )

            valid_grades = choice_values(academic_grade_choices())
            valid_sections = choice_values(academic_section_choices())

            with transaction.atomic():
                for row in reader:
                    if not any(
                        clean_value(value)
                        for value in row.values()
                    ):
                        continue

                    normalized = {
                        (key or "").strip(): clean_value(value)
                        for key, value in row.items()
                    }
                    missing_values = [
                        column
                        for column in REQUIRED_COLUMNS
                        if not normalized.get(column)
                    ]
                    if missing_values:
                        raise CommandError(
                            f"Row {reader.line_num}: missing values for "
                            + ", ".join(missing_values)
                        )

                    invalid_values = []
                    if normalized["grade"] not in valid_grades:
                        invalid_values.append(
                            f"grade {normalized['grade']!r}"
                        )
                    if normalized["section"] not in valid_sections:
                        invalid_values.append(
                            f"section {normalized['section']!r}"
                        )
                    if invalid_values:
                        raise CommandError(
                            f"Row {reader.line_num}: outside academic catalog: "
                            + ", ".join(invalid_values)
                        )

                    id_number = normalized["id_number"]
                    if id_number in seen_ids:
                        raise CommandError(
                            f"Row {reader.line_num}: duplicate id_number "
                            f"{id_number}"
                        )
                    seen_ids.add(id_number)

                    _, was_created = Student.objects.update_or_create(
                        id_number=id_number,
                        defaults={
                            "first_name": normalized["first_name"],
                            "last_name": normalized["last_name"],
                            "grade": normalized["grade"],
                            "section": normalized["section"],
                        },
                    )
                    if was_created:
                        created += 1
                    else:
                        updated += 1

        self.stdout.write(
            self.style.SUCCESS(
                f"Students imported: {created} created, {updated} updated."
            )
        )
