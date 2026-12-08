import secrets
from datetime import timedelta
from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError
from django.urls import reverse
from django.utils import timezone

from assessments.domain.question_payloads import build_choice_payload
from assessments.models import (
    Exam,
    ExamList,
    ExamState,
    Question,
    QuestionType,
    Student,
    User,
    UserRole,
)


class Command(BaseCommand):
    help = "Create demo staff accounts, students, and an active exam."

    def add_arguments(self, parser):
        parser.add_argument(
            "--password",
            help="Password to set on the demo administrator account.",
        )
        parser.add_argument(
            "--educator-password",
            help="Password to set on the demo educator account.",
        )

    def handle(self, *args, **options):
        admin_password = options.get("password")
        if admin_password is None:
            admin_password = secrets.token_urlsafe(12)

        educator_password = options.get("educator_password")
        if educator_password is None:
            educator_password = (
                admin_password + "-docente"
                if options.get("password")
                else secrets.token_urlsafe(12)
            )
        if educator_password == admin_password:
            raise CommandError(
                "La contraseña del docente debe ser diferente a la del administrador."
            )

        admin, admin_created = self._ensure_user(
            email="admin@example.com",
            first_name="Alex",
            last_name="Admin",
            role=UserRole.ADMIN,
            password=admin_password,
            is_superuser=True,
        )
        educator, educator_created = self._ensure_user(
            email="educator@example.com",
            first_name="Elena",
            last_name="Educator",
            role=UserRole.EDUCATOR,
            password=educator_password,
        )

        if options.get("password"):
            admin.set_password(admin_password)
            admin.save(update_fields=["password"])
            if options.get("educator_password") is None:
                educator.set_password(educator_password)
                educator.save(update_fields=["password"])
        if options.get("educator_password"):
            educator.set_password(educator_password)
            educator.save(update_fields=["password"])

        students = []
        student_defaults = [
            ("10001001", "Ana", "Torres", "4to Año", "A"),
            ("10001002", "Luis", "Mendoza", "4to Año", "A"),
            ("10001003", "Camila", "Rojas", "4to Año", "B"),
            ("10001004", "Diego", "Santos", "4to Año", "B"),
            ("10001005", "Valentina", "Cruz", "4to Año", "C"),
        ]
        for id_number, first_name, last_name, grade, section in student_defaults:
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

        now = timezone.now()
        exam = (
            Exam.objects.filter(
                creator=educator,
                title="Networking Foundations Checkpoint",
            )
            .order_by("pk")
            .first()
        )
        if exam is None:
            exam = Exam.objects.create(
                creator=educator,
                title="Networking Foundations Checkpoint",
                subject="Programación",
                grade="4to Año",
                section="A",
                start_window=now - timedelta(minutes=5),
                end_window=now + timedelta(hours=4),
                duration_minutes=45,
                state=ExamState.DEPLOYED,
                deployed_at=now,
            )
        else:
            exam.subject = "Programación"
            exam.grade = "4to Año"
            exam.section = "A"
            exam.start_window = now - timedelta(minutes=5)
            exam.end_window = now + timedelta(hours=4)
            exam.duration_minutes = 45
            exam.is_manually_locked = False
            exam.state = ExamState.DEPLOYED
            exam.deployed_at = exam.deployed_at or now
            exam.save(
                update_fields=[
                    "subject",
                    "grade",
                    "section",
                    "start_window",
                    "end_window",
                    "duration_minutes",
                    "is_manually_locked",
                    "state",
                    "deployed_at",
                ]
            )

        if not exam.questions.exists():
            Question.objects.bulk_create(
                [
                    Question(
                        exam=exam,
                        question_type=QuestionType.MULTIPLE_CHOICE,
                        prompt_content=(
                            "Which OSI model layer is responsible for "
                            "reliable delivery between directly connected "
                            "nodes?"
                        ),
                        max_points=Decimal("2.00"),
                        correct_answer_payload=build_choice_payload(
                            [
                                "Physical layer",
                                "Data link layer",
                                "Network layer",
                                "Transport layer",
                            ],
                            "B",
                        ),
                        order_index=1,
                    ),
                    Question(
                        exam=exam,
                        question_type=QuestionType.TRUE_FALSE,
                        prompt_content=(
                            "A MAC address is assigned by the network "
                            "layer."
                        ),
                        max_points=Decimal("1.00"),
                        correct_answer_payload={"answer": "false"},
                        order_index=2,
                    ),
                    Question(
                        exam=exam,
                        question_type=QuestionType.SHORT_ANSWER,
                        prompt_content=(
                            "Name the protocol that maps IP addresses to "
                            "MAC addresses on a local network."
                        ),
                        max_points=Decimal("2.00"),
                        correct_answer_payload={"answer": "ARP"},
                        order_index=3,
                    ),
                    Question(
                        exam=exam,
                        question_type=QuestionType.ESSAY,
                        prompt_content=(
                            "Explain how a switch builds its forwarding "
                            "table. Use a short example in your answer."
                        ),
                        max_points=Decimal("5.00"),
                        correct_answer_payload={},
                        order_index=4,
                    ),
                ]
            )

        for student in students:
            ExamList.objects.get_or_create(
                exam=exam,
                cedula=student,
            )

        exam_url = reverse(
            "assessments:student_entry",
            args=[exam.link_token],
        )
        self.stdout.write(self.style.SUCCESS("Demo data is ready."))
        self.stdout.write(f"Admin: {admin.email}")
        self.stdout.write(f"Educator: {educator.email}")
        if options.get("password") or options.get("educator_password"):
            self.stdout.write(
                "Role-specific passwords set; admin and educator passwords differ."
            )
        elif admin_created or educator_created:
            self.stdout.write(f"Generated admin password: {admin_password}")
            self.stdout.write(f"Generated educator password: {educator_password}")
        else:
            self.stdout.write("Existing staff passwords were left unchanged.")
        self.stdout.write(f"Exam ID: {exam.pk}")
        self.stdout.write(f"Student exam path: {exam_url}")
        self.stdout.write("Demo cédulas: 10001001, 10001002, 10001003, 10001004, 10001005")

    def _ensure_user(
        self,
        *,
        email,
        first_name,
        last_name,
        role,
        password,
        is_superuser=False,
    ):
        user = User.objects.filter(email__iexact=email).first()
        if user is None:
            user = User(
                email=email,
                first_name=first_name,
                last_name=last_name,
                role=role,
                is_superuser=is_superuser,
            )
            user.set_password(password)
            user.save()
            return user, True

        changed_fields = []
        for field, value in (
            ("first_name", first_name),
            ("last_name", last_name),
            ("role", role),
            ("is_superuser", is_superuser),
        ):
            if getattr(user, field) != value:
                setattr(user, field, value)
                changed_fields.append(field)
        if changed_fields:
            user.save(update_fields=changed_fields)
        return user, False
