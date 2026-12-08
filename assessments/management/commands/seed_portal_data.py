from datetime import datetime, timedelta
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.utils import timezone

from assessments.domain.question_payloads import build_choice_payload
from assessments.domain.subjects import CORE_SUBJECTS
from assessments.models import (
    AcademicGroup,
    Exam,
    ExamList,
    ExamSection,
    ExamState,
    Question,
    QuestionType,
    Student,
    StudentAnswer,
    Subject,
    Submission,
    SubmissionStatus,
    User,
    UserRole,
)


ACADEMIC_GRADES = [
    (
        "Educación Inicial",
        ("Maternal", "Kinder 1", "Kinder 2", "Preescolar"),
    ),
    (
        "Educación Primaria",
        (
            "1er Grado",
            "2do Grado",
            "3er Grado",
            "4to Grado",
            "5to Grado",
            "6to Grado",
        ),
    ),
    (
        "Educación Secundaria",
        ("1er Año", "2do Año", "3er Año", "4to Año", "5to Año"),
    ),
]
ACADEMIC_SECTIONS = ("A", "B", "C")


SUBJECT_CATALOG = ", ".join(subject["name"] for subject in CORE_SUBJECTS)


def _build_academic_groups():
    groups = []
    order_index = 1
    for level, grades in ACADEMIC_GRADES:
        subjects = SUBJECT_CATALOG
        for grade in grades:
            for section in ACADEMIC_SECTIONS:
                groups.append(
                    (level, grade, section, subjects, order_index)
                )
                order_index += 1
    return groups


ACADEMIC_GROUPS = _build_academic_groups()

PORTAL_STUDENTS = [
    ("10004001", "Ana", "Torres", "4to Año", "A"),
    ("10004002", "Luis", "Mendoza", "4to Año", "A"),
    ("10004003", "Camila", "Rojas", "4to Año", "C"),
    ("10004004", "Diego", "Santos", "4to Año", "C"),
    ("10004005", "Valentina", "Cruz", "5to Año", "A"),
    ("10004006", "Javier", "Peña", "5to Año", "B"),
    ("10004007", "Sofía", "Díaz", "5to Año", "C"),
    ("10004008", "Mateo", "Rivero", "5to Año", "C"),
]

PORTAL_EXAMS = [
    ("Diagnóstico de ITP", "ITP", "4to Año", "A,B,C", 8, 9, 0, 40),
    ("Examen de Matemáticas", "Matemáticas", "4to Año", "A,C", 6, 8, 0, 50),
    ("Quiz de Física", "Física", "4to Año", "C", 7, 9, 15, 30),
    ("Evaluación de Química", "Química", "5to Año", "B,C", 10, 10, 0, 45),
    ("Prueba de Programación", "Programación", "4to Año", "A", 12, 10, 8, 45),
    ("Examen de Historia", "Historia", "5to Año", "A,B,C", 13, 11, 0, 40),
    ("Examen de Geopolítica", "Geopolítica", "5to Año", "A,B,C", 14, 8, 30, 40),
    ("Evaluación de Pertenencia Ciudadana", "Pertenencia Ciudadana", "4to Año", "A,B,C", 16, 9, 0, 35),
    ("Evaluación de Lingüística", "Lingüística", "6to Grado", "A,B,C", 17, 10, 30, 40),
    ("Examen de Inglés", "Inglés", "5to Año", "A,B,C", 19, 11, 0, 40),
    ("Evaluación de Biología", "Biología", "5to Año", "A,B,C", 20, 8, 0, 45),
    ("Prueba de Deportes", "Deportes", "4to Año", "A,B,C", 23, 7, 30, 30),
    ("Evaluación de Música", "Música", "3er Año", "A,B,C", 25, 10, 0, 30),
    ("Evaluación de Arte", "Arte", "3er Año", "A,B,C", 27, 9, 30, 30),
]


class Command(BaseCommand):
    help = "Seed DB-backed academic directory, exams, and portal demo activity."

    def handle(self, *args, **options):
        educator = self._ensure_educator()
        subjects = self._ensure_subjects()
        educator.subjects.set(subjects)
        groups = self._ensure_groups()
        students = self._ensure_students()
        exams = self._ensure_exams(educator)
        self._ensure_roster(exams, students)
        self._ensure_submissions(exams, students)

        self.stdout.write(
            self.style.SUCCESS(
                f"Portal data ready: {len(subjects)} subjects, {len(groups)} groups, "
                f"{len(students)} students, {len(exams)} exams."
            )
        )

    def _ensure_subjects(self):
        subjects = []
        for index, subject_data in enumerate(CORE_SUBJECTS, start=1):
            subject, _ = Subject.objects.update_or_create(
                name=subject_data["name"],
                defaults={
                    "slug": subject_data["slug"],
                    "english_name": subject_data["english_name"],
                    "level": subject_data["level"],
                    "order_index": index,
                },
            )
            subjects.append(subject)
        return subjects

    def _ensure_educator(self):
        educator = User.objects.filter(email__iexact="educator@example.com").first()
        password = "beta2026-docente"
        if educator is None:
            educator = User(
                email="educator@example.com",
                first_name="Elena",
                last_name="Educator",
                role=UserRole.EDUCATOR,
            )
            educator.set_password(password)
            educator.save()
        elif educator.check_password("beta2026"):
            educator.set_password(password)
            educator.save(update_fields=["password"])
        return educator

    def _ensure_groups(self):
        groups = []
        for level, grade, section, subjects, order_index in ACADEMIC_GROUPS:
            group, _ = AcademicGroup.objects.update_or_create(
                level=level,
                grade=grade,
                section=section,
                defaults={
                    "subjects": subjects,
                    "order_index": order_index,
                },
            )
            groups.append(group)
        return groups

    def _ensure_students(self):
        students = []
        for id_number, first_name, last_name, grade, section in PORTAL_STUDENTS:
            student, _ = Student.objects.update_or_create(
                id_number=id_number,
                defaults={
                    "first_name": first_name,
                    "last_name": last_name,
                    "grade": grade,
                    "section": section,
                },
            )
            students.append(student)
        return students

    def _ensure_exams(self, educator):
        exams = []
        for title, subject, grade, section, day, hour, minute, duration in PORTAL_EXAMS:
            exam_date = timezone.localdate() + timedelta(days=day)
            start_window = timezone.make_aware(
                datetime(exam_date.year, exam_date.month, exam_date.day, hour, minute),
                timezone.get_current_timezone(),
            )
            exam, _ = Exam.objects.update_or_create(
                title=title,
                subject=subject,
                grade=grade,
                section=section,
                defaults={
                    "creator": educator,
                    "start_window": start_window,
                    "end_window": start_window + timedelta(hours=2),
                    "duration_minutes": duration,
                    "is_manually_locked": False,
                    "state": ExamState.DEPLOYED,
                    "deployed_at": timezone.now(),
                },
            )
            self._ensure_exam_content(exam)
            exams.append(exam)
        return exams

    def _ensure_exam_content(self, exam):
        section, _ = ExamSection.objects.get_or_create(
            exam=exam,
            order_index=1,
            defaults={
                "title": "General",
                "description": "Preguntas de la evaluación.",
            },
        )
        prompts = [
            f"{exam.subject}: explica un concepto clave de la unidad.",
            f"{exam.subject}: selecciona la afirmación correcta.",
        ]
        for index, prompt in enumerate(prompts, start=1):
            question, created = Question.objects.get_or_create(
                exam=exam,
                order_index=index,
                defaults={
                    "section": section,
                    "question_type": QuestionType.MULTIPLE_CHOICE
                    if index == 2
                    else QuestionType.SHORT_ANSWER,
                    "prompt_content": prompt,
                    "max_points": Decimal("5.00"),
                    "correct_answer_payload": build_choice_payload(
                        ["Opción A", "Opción B", "Opción C"],
                        "B",
                    )
                    if index == 2
                    else {"answer": "Respuesta esperada"},
                },
            )
            if not created:
                question.section = section
                question.save(update_fields=["section"])

    def _ensure_roster(self, exams, students):
        for exam in exams:
            sections = exam.section.split(",")
            for student in students:
                if student.section in sections:
                    ExamList.objects.get_or_create(exam=exam, cedula=student)

    def _ensure_submissions(self, exams, students):
        graded_exam = exams[0]
        submitted_exam = exams[1]
        for index, student in enumerate(students[:4]):
            exam = graded_exam if index % 2 == 0 else submitted_exam
            status = SubmissionStatus.GRADED if index < 2 else SubmissionStatus.SUBMITTED
            submitted_at = timezone.now() - timedelta(days=2, minutes=index * 5)
            started_at = submitted_at - timedelta(minutes=30 + index * 3)
            submission, _ = Submission.objects.update_or_create(
                exam=exam,
                student=student,
                defaults={
                    "status": status,
                    "submitted_at": submitted_at,
                    "last_activity_at": submitted_at,
                    "final_score": Decimal("8.50") if index == 0 else Decimal("7.75")
                    if status == SubmissionStatus.GRADED
                    else None,
                },
            )
            Submission.objects.filter(pk=submission.pk).update(
                started_at=started_at,
                submitted_at=submitted_at,
                last_activity_at=submitted_at,
            )
            submission.refresh_from_db()
            for question in exam.questions.all():
                StudentAnswer.objects.update_or_create(
                    submission=submission,
                    question=question,
                    defaults={
                        "student_response_payload": {
                            "value": "Respuesta del estudiante"
                        }
                    },
                )
