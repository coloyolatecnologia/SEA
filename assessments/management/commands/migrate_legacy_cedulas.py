from django.core.management.base import BaseCommand
from django.db import transaction

from assessments.domain.student_ids import normalize_id_number
from assessments.models import ExamList, Student


LEGACY_BASE = 10_000_000


class Command(BaseCommand):
    help = (
        "Migrate legacy short student IDs to unique 8-digit cedulas. "
        "Use --apply to persist the changes."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--apply",
            action="store_true",
            help="Persist the migration. Without this flag, only print the plan.",
        )

    def handle(self, *args, **options):
        students = Student.objects.order_by("pk")
        reserved = set(
            Student.objects.exclude(id_number__isnull=True)
            .exclude(id_number="")
            .values_list("id_number", flat=True)
        )
        planned = []

        for student in students:
            normalized = normalize_id_number(student.id_number)
            if not normalized or not normalized.isdigit():
                continue
            if len(normalized) in (7, 8):
                continue

            number = LEGACY_BASE + int(normalized)
            candidate = str(number)
            while candidate in reserved:
                number += 1
                candidate = str(number)

            reserved.add(candidate)
            planned.append((student, normalized, candidate))

        if not planned:
            self.stdout.write(self.style.SUCCESS("No legacy cedulas to migrate."))
            return

        for student, old_value, new_value in planned:
            self.stdout.write(
                f"{student.pk}: {old_value} -> {new_value} "
                f"({student.first_name} {student.last_name})"
            )

        if not options["apply"]:
            self.stdout.write(
                self.style.WARNING(
                    f"Dry run: {len(planned)} students would be updated. "
                    "Re-run with --apply to persist."
                )
            )
            return

        with transaction.atomic():
            for student, old_value, new_value in planned:
                student.id_number = new_value
                student.save(update_fields=["id_number"])
                ExamList.objects.filter(cedula_id=old_value).update(
                    cedula_id=new_value
                )

        self.stdout.write(
            self.style.SUCCESS(f"Migrated {len(planned)} legacy cedulas.")
        )
