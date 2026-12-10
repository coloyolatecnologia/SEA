from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import Exists, OuterRef

from assessments.management.commands.seed_portal_data import (
    ACADEMIC_GRADES,
    ACADEMIC_GROUPS,
    ACADEMIC_SECTIONS,
    PORTAL_STUDENTS,
)
from assessments.models import (
    AcademicGroup,
    ExamList,
    MAX_STUDENTS_PER_SECTION,
    Student,
    Submission,
)


ADMIN_PADRON_REGISTERED_STUDENTS = [
    {"id_number": "30184232", "first_name": "Frank", "last_name": "Chacón", "grade": "5to Año", "section": "A"},
    {"id_number": None, "first_name": "Tyron", "last_name": "Rojas", "grade": "5to Año", "section": "A"},
    {"id_number": None, "first_name": "Miguel", "last_name": "Nuñez", "grade": "5to Año", "section": "B"},
    {"id_number": None, "first_name": "Miguel", "last_name": "Gonzalez", "grade": "5to Año", "section": "C"},
    {"id_number": "28456901", "first_name": "Valeria", "last_name": "Castillo", "grade": "4to Año", "section": "A"},
    {"id_number": "29102774", "first_name": "Sebastián", "last_name": "Díaz", "grade": "4to Año", "section": "C"},
    {"id_number": "31220458", "first_name": "Camila", "last_name": "Rodríguez", "grade": "6to Grado", "section": "B"},
    {"id_number": "27998120", "first_name": "Andrés", "last_name": "Morales", "grade": "5to Grado", "section": "A"},
    {"id_number": "30771665", "first_name": "Lucía", "last_name": "Pérez", "grade": "Preescolar", "section": "A"},
    {"id_number": "26540883", "first_name": "Jorge", "last_name": "Rondón", "grade": "3er Año", "section": "B"},
]

FIRST_NAMES = [
    "María", "José", "Valentina", "Santiago", "Camila",
    "Sebastián", "Isabella", "Alejandro", "Daniela", "Diego",
    "Gabriela", "Andrés", "Mariana", "Luis", "Sofía",
    "Carlos", "Victoria", "Javier", "Paula", "Mateo",
    "Andrea", "Fernando", "Lucía", "Ricardo", "Natalia",
    "Miguel", "Elena", "Jesús", "Carolina", "Emilio",
]

LAST_NAMES = [
    "González", "Rodríguez", "Pérez", "Hernández", "García",
    "Martínez", "López", "Díaz", "Sánchez", "Ramírez",
    "Torres", "Flores", "Rivero", "Mendoza", "Castillo",
    "Rojas", "Vargas", "Morales", "Gutiérrez", "Ortiz",
    "Silva", "Ramos", "Cruz", "Blanco", "Navarro",
    "Peña", "Contreras", "Salazar", "Medina", "Aguilar",
]


class Command(BaseCommand):
    help = "Consolidate registered admin Padrón students with educator section rosters at 36 students per section."

    def add_arguments(self, parser):
        parser.add_argument(
            "--per-section",
            type=int,
            default=MAX_STUDENTS_PER_SECTION,
            help=f"Target students per grade/section (default: {MAX_STUDENTS_PER_SECTION}, max: {MAX_STUDENTS_PER_SECTION}).",
        )
        parser.add_argument(
            "--start-id",
            type=int,
            default=25000000,
            help="First 8-digit cédula number to assign (default: 25000000).",
        )

    def _ensure_academic_groups(self):
        for level, grade, section, subjects, order_index in ACADEMIC_GROUPS:
            AcademicGroup.objects.get_or_create(
                level=level,
                grade=grade,
                section=section,
                defaults={
                    "subjects": subjects,
                    "order_index": order_index,
                },
            )

    def _preserve_admin_registered_students(self, per_section, used_ids):
        protected_ids = {row[0] for row in PORTAL_STUDENTS if row[0]}
        protected_names = {
            (entry["first_name"].lower(), entry["last_name"].lower())
            for entry in ADMIN_PADRON_REGISTERED_STUDENTS
        }
        incorporated = 0

        for entry in ADMIN_PADRON_REGISTERED_STUDENTS:
            wanted_id = entry["id_number"]
            existing = None
            if wanted_id:
                existing = Student.objects.filter(id_number=wanted_id).first()
            if existing is None:
                existing = (
                    Student.objects.filter(
                        first_name__iexact=entry["first_name"],
                        last_name__iexact=entry["last_name"],
                        grade__iexact=entry["grade"],
                        section__iexact=entry["section"],
                    )
                    .order_by("pk")
                    .first()
                )
            if existing is not None:
                changed = False
                if existing.is_archived:
                    existing.is_archived = False
                    changed = True
                if wanted_id and not existing.id_number:
                    existing.id_number = wanted_id
                    used_ids.add(wanted_id)
                    changed = True
                if changed:
                    existing.save()
                protected_ids.add(existing.id_number or "")
                continue

            active_section_qs = Student.objects.filter(
                grade=entry["grade"],
                section=entry["section"],
                is_archived=False,
            )
            if active_section_qs.count() >= per_section:
                candidates = (
                    active_section_qs.annotate(
                        has_sub=Exists(Submission.objects.filter(student=OuterRef("pk"))),
                        has_used_roster=Exists(ExamList.objects.filter(cedula_id=OuterRef("id_number"), is_used=True)),
                        has_roster=Exists(ExamList.objects.filter(cedula_id=OuterRef("id_number"))),
                    )
                    .filter(has_sub=False, has_used_roster=False)
                    .exclude(id_number__in=[pid for pid in protected_ids if pid])
                    .order_by("has_roster", "-pk")
                )
                placeholder = None
                for cand in candidates:
                    key = (cand.first_name.lower(), cand.last_name.lower())
                    if key not in protected_names:
                        placeholder = cand
                        break
                if placeholder is not None:
                    with transaction.atomic():
                        old_id = placeholder.id_number
                        enrolled_exam_ids = []
                        if old_id and old_id != wanted_id:
                            enrolled_exam_ids = list(
                                ExamList.objects.filter(cedula_id=old_id, is_used=False).values_list("exam_id", flat=True)
                            )
                            ExamList.objects.filter(cedula_id=old_id).delete()
                        if old_id:
                            used_ids.discard(old_id)
                        placeholder.id_number = wanted_id
                        placeholder.first_name = entry["first_name"]
                        placeholder.last_name = entry["last_name"]
                        placeholder.grade = entry["grade"]
                        placeholder.section = entry["section"]
                        placeholder.is_archived = False
                        placeholder.save()
                        if wanted_id and enrolled_exam_ids:
                            for exam_id in enrolled_exam_ids:
                                ExamList.objects.get_or_create(exam_id=exam_id, cedula=placeholder)
                    if wanted_id:
                        used_ids.add(wanted_id)
                        protected_ids.add(wanted_id)
                    incorporated += 1
                    continue

            Student.objects.create(
                id_number=wanted_id,
                first_name=entry["first_name"],
                last_name=entry["last_name"],
                grade=entry["grade"],
                section=entry["section"],
                is_archived=False,
            )
            if wanted_id:
                used_ids.add(wanted_id)
                protected_ids.add(wanted_id)
            incorporated += 1

        return incorporated

    def handle(self, *args, **options):
        per_section = min(MAX_STUDENTS_PER_SECTION, max(1, options["per_section"]))
        self._ensure_academic_groups()
        used_ids = set(
            Student.objects.exclude(id_number__isnull=True).values_list("id_number", flat=True)
        )
        for entry in ADMIN_PADRON_REGISTERED_STUDENTS:
            if entry["id_number"]:
                used_ids.add(entry["id_number"])

        created = self._preserve_admin_registered_students(per_section, used_ids)
        skipped_sections = 0
        sequence = 0

        for _level, grades in ACADEMIC_GRADES:
            for grade in grades:
                for section in ACADEMIC_SECTIONS:
                    existing_count = Student.objects.filter(
                        grade=grade,
                        section=section,
                        is_archived=False,
                    ).count()
                    needed = max(0, per_section - existing_count)
                    if needed == 0:
                        skipped_sections += 1
                        sequence += per_section
                        continue

                    for index in range(needed):
                        first_name = FIRST_NAMES[(sequence + index) % len(FIRST_NAMES)]
                        last_name = LAST_NAMES[(sequence + index * 7) % len(LAST_NAMES)]
                        second_last = LAST_NAMES[(sequence + index * 11 + 3) % len(LAST_NAMES)]

                        slot = sequence + index
                        if slot % 7 == 0:
                            candidate = 8100000 + ((slot * 48611 + 13729) % 1799999)
                        else:
                            candidate = 28000000 + ((slot * 104729 + 31337) % 5999999)
                        while str(candidate) in used_ids:
                            candidate += 17
                        id_number = str(candidate)
                        used_ids.add(id_number)

                        Student.objects.create(
                            id_number=id_number,
                            first_name=first_name,
                            last_name=f"{last_name} {second_last}",
                            grade=grade,
                            section=section,
                            is_archived=False,
                        )
                        created += 1
                    sequence += per_section

        self.stdout.write(
            self.style.SUCCESS(
                f"Seeded {created} students ({skipped_sections} sections already at >= {per_section})."
            )
        )
