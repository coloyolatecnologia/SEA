from django.core.management.base import BaseCommand, CommandError

from assessments.domain.student_ids import format_id_number, normalize_id_number
from assessments.models import Exam, ExamList, Student


BETA_STUDENTS = [
    {
        "first_name": "Frank",
        "last_name": "Chacón",
        "id_number": "30.184.232",
        "grade": "5to Año",
        "section": "A",
    },
    {
        "first_name": "Miguel",
        "last_name": "Nuñez",
        "id_number": None,
        "grade": "5to Año",
        "section": "B",
    },
    {
        "first_name": "Miguel",
        "last_name": "Gonzalez",
        "id_number": None,
        "grade": "5to Año",
        "section": "C",
    },
    {
        "first_name": "Tyron",
        "last_name": "Rojas",
        "id_number": None,
        "grade": "5to Año",
        "section": "A",
    },
]


class Command(BaseCommand):
    help = "Seed the four beta students in 5to Año without overwriting cédulas already assigned."

    def add_arguments(self, parser):
        parser.add_argument(
            "--exam-id",
            type=int,
            help="Optional exam ID: authorize Frank Chacón on its roster.",
        )

    def handle(self, *args, **options):
        created_count = 0
        present_count = 0
        updated_count = 0
        frank = None

        for entry in BETA_STUDENTS:
            student = (
                Student.objects.filter(
                    first_name__iexact=entry["first_name"],
                    last_name__iexact=entry["last_name"],
                )
                .order_by("pk")
                .first()
            )
            wanted_id = normalize_id_number(entry["id_number"])

            if student is None:
                student = Student.objects.create(
                    id_number=wanted_id,
                    first_name=entry["first_name"],
                    last_name=entry["last_name"],
                    grade=entry["grade"],
                    section=entry["section"],
                )
                created_count += 1
                self.stdout.write(
                    self.style.SUCCESS(
                        f"Creado: {student.full_name} "
                        f"(cédula {student.id_number_display or 'sin asignar'})."
                    )
                )
            else:
                present_count += 1
                action = "Ya existía"
                updated_fields = []
                if wanted_id and not student.id_number:
                    student.id_number = wanted_id
                    updated_fields.append("id_number")
                if student.grade != entry["grade"]:
                    student.grade = entry["grade"]
                    updated_fields.append("grade")
                if student.section != entry["section"]:
                    student.section = entry["section"]
                    updated_fields.append("section")
                if updated_fields:
                    student.save(update_fields=updated_fields)
                    updated_count += 1
                    action = "Actualizado"
                self.stdout.write(
                    f"{action}: {student.full_name} "
                    f"(cédula {student.id_number_display or 'sin asignar'})."
                )

            if entry["first_name"] == "Frank":
                frank = student

        if options.get("exam_id") is not None:
            exam = Exam.objects.filter(pk=options["exam_id"]).first()
            if exam is None:
                raise CommandError(f"Exam {options['exam_id']} was not found.")
            if frank is None or not frank.id_number:
                raise CommandError("Frank Chacón no tiene una cédula asignada.")
            _, was_created = ExamList.objects.get_or_create(
                exam=exam,
                cedula=frank,
            )
            if was_created:
                self.stdout.write(
                    self.style.SUCCESS(
                        f"Frank autorizado en la evaluación '{exam.title}'."
                    )
                )
            else:
                self.stdout.write(
                    f"Frank ya estaba autorizado en la evaluación '{exam.title}'."
                )

        self.stdout.write(
            self.style.SUCCESS(
                f"Beta roster listo: {created_count} creados, "
                f"{present_count} ya presentes, {updated_count} actualizados."
            )
        )
        if frank is not None:
            self.stdout.write(
                f"Cédula de Frank para el examen: {format_id_number(frank.id_number)} "
                f"(o {frank.id_number})."
            )
