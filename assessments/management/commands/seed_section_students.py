from django.core.management.base import BaseCommand

from assessments.management.commands.seed_portal_data import (
    ACADEMIC_GRADES,
    ACADEMIC_SECTIONS,
)
from assessments.models import MAX_STUDENTS_PER_SECTION, Student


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
    help = "Seed realistic Venezuelan students for every academic section."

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

    def handle(self, *args, **options):
        per_section = min(MAX_STUDENTS_PER_SECTION, max(1, options["per_section"]))
        created = 0
        skipped_sections = 0
        sequence = 0
        used_ids = set(
            Student.objects.exclude(id_number__isnull=True).values_list("id_number", flat=True)
        )

        for _level, grades in ACADEMIC_GRADES:
            for grade in grades:
                for section in ACADEMIC_SECTIONS:
                    existing_count = Student.objects.filter(grade=grade, section=section).count()
                    needed = max(0, per_section - existing_count)
                    if needed == 0:
                        skipped_sections += 1
                        sequence += per_section
                        continue

                    for index in range(needed):
                        first_name = FIRST_NAMES[(sequence + index) % len(FIRST_NAMES)]
                        last_name = LAST_NAMES[(sequence + index * 7) % len(LAST_NAMES)]
                        second_last = LAST_NAMES[(sequence + index * 11 + 3) % len(LAST_NAMES)]

                        # Deterministic non-sequential 7- or 8-digit Venezuelan cédula
                        slot = sequence + index
                        if slot % 7 == 0:
                            # 7-digit range: 8,100,000 - 9,899,999
                            candidate = 8100000 + ((slot * 48611 + 13729) % 1799999)
                        else:
                            # 8-digit range: 28,000,000 - 33,999,999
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
                        )
                        created += 1
                    sequence += per_section

        self.stdout.write(
            self.style.SUCCESS(
                f"Seeded {created} students ({skipped_sections} sections already at >= {per_section})."
            )
        )
