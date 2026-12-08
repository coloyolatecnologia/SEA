import csv
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from assessments.models import Exam, ExamList, Student


def clean_value(value):
    return value.strip() if isinstance(value, str) else ""


class Command(BaseCommand):
    help = "Authorize students for an exam by cédula."

    def add_arguments(self, parser):
        parser.add_argument(
            "exam_id",
            type=int,
            help="Primary key of the exam to update.",
        )
        source = parser.add_mutually_exclusive_group(required=True)
        source.add_argument(
            "--cedulas",
            help="Comma-separated student cédulas.",
        )
        source.add_argument(
            "--file",
            help="Path to a CSV file with a cedula column.",
        )

    def handle(self, *args, **options):
        exam = Exam.objects.filter(pk=options["exam_id"]).first()
        if exam is None:
            raise CommandError(f"Exam {options['exam_id']} was not found.")

        cedulas = self._read_cedulas(options)
        if not cedulas:
            raise CommandError("No cédulas were provided.")

        students = {
            student.id_number: student
            for student in Student.objects.filter(id_number__in=cedulas)
        }
        missing = [
            cedula
            for cedula in cedulas
            if cedula not in students
        ]
        if missing:
            raise CommandError(
                "Students not found: " + ", ".join(missing)
            )

        created = 0
        existing = 0
        with transaction.atomic():
            for cedula in cedulas:
                _, was_created = ExamList.objects.get_or_create(
                    exam=exam,
                    cedula=students[cedula],
                )
                if was_created:
                    created += 1
                else:
                    existing += 1

        self.stdout.write(
            self.style.SUCCESS(
                f"Roster updated for {exam.title}: "
                f"{created} added, {existing} already present."
            )
        )

    def _read_cedulas(self, options):
        if options["cedulas"] is not None:
            raw_values = options["cedulas"].split(",")
        else:
            path = Path(options["file"])
            if not path.is_file():
                raise CommandError(f"CSV file not found: {path}")

            raw_values = []
            with path.open("r", encoding="utf-8-sig", newline="") as handle:
                reader = csv.DictReader(handle)
                headers = {
                    header.strip()
                    for header in (reader.fieldnames or [])
                    if header
                }
                if "cedula" not in headers:
                    raise CommandError(
                        "The CSV file must include a cedula column."
                    )

                for row in reader:
                    normalized = {
                        (key or "").strip(): clean_value(value)
                        for key, value in row.items()
                    }
                    raw_values.append(normalized.get("cedula", ""))

        seen = set()
        cedulas = []
        for raw_value in raw_values:
            cedula = (raw_value or "").strip()
            if not cedula or cedula in seen:
                continue
            seen.add(cedula)
            cedulas.append(cedula)
        return cedulas
